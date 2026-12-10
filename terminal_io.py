"""Coordinates, input decoding, and graphics for an xterm-compatible PTY."""

import base64
from dataclasses import dataclass
import fcntl
import io
import math
import os
import re
import select
import shutil
import struct
import subprocess
import termios
import time

from PIL import Image, ImageEnhance, ImageFilter

from lab import RATINGS

from wire import ALT, CTRL, HEIGHT, INPUT, KEY, MOVE, PRESS, RELEASE, SHIFT, WIDTH


ESC = b"\x1b"
CSI = ESC + b"["
ST = ESC + b"\\"
KITTY_DELETE = ESC + b"_Ga=d,d=I,i=1,q=2" + ST
MOUSE = re.compile(rb"\x1b\[<(\d{1,4});(\d{1,5});(\d{1,5})([Mm])")
CSI_EVENT = re.compile(rb"\x1b\[[0-?]*[ -/]*[@-~]")
DEVICE_ATTRIBUTES = re.compile(rb"\x1b\[\?([\d;]+)c")
SIXEL_GEOMETRY = re.compile(rb"\x1b\[\?2;0;(\d{1,5});(\d{1,5})S")
CELL_SIZE = re.compile(rb"\x1b\[6;(\d{1,4});(\d{1,4})t")
FUNCTION_KEYS = {ord("Q"): 0xffbf, ord("R"): 0xffc0, ord("S"): 0xffc1}
CURSOR_KEYS = dict(zip(b"ABCDHF", (0xff52, 0xff54, 0xff53, 0xff51, 0xff50, 0xff57)))
TILDE_KEYS = {1: 0xff50, 2: 0xff63, 3: 0xffff, 4: 0xff57,
              5: 0xff55, 6: 0xff56, 7: 0xff50, 8: 0xff57,
              12: 0xffbf, 13: 0xffc0, 14: 0xffc1,
              15: 0xffc2, 17: 0xffc3, 18: 0xffc4, 19: 0xffc5}
SIMPLE_KEYS = {8: 0xff08, 9: 0xff09, 10: 0xff0d, 13: 0xff0d, 127: 0xff08}
PAGE_UP, PAGE_DOWN = 0xff55, 0xff56


def capabilities(fd, requested):
    query = CSI + b"16t"
    if requested in ("auto", "sixel"):
        query += CSI + b"?2;4;0S"
        query = CSI + b"c" + query
    if requested in ("auto", "kitty"):
        # The graphics acknowledgement travels back over the same SSH PTY.
        query = ESC + b"_Gi=31,s=1,v=1,a=q,t=d,f=24;AAAA" + ST + query
    os.write(fd, query)
    deadline = time.monotonic() + 0.5
    response = b""
    while len(response) < 4096:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            break
        data = os.read(fd, 4096)
        if not data:
            break
        response += data
    kitty = bool(re.search(rb"\x1b_G[^;]*i=31[^;]*;OK\x1b\\", response))
    sixel = any(b"4" in match.split(b";") for match in DEVICE_ATTRIBUTES.findall(response))
    geometry = SIXEL_GEOMETRY.search(response)
    sixel = sixel or geometry is not None
    limit = (1000, 1000)
    if geometry:
        reported = tuple(int(value) for value in geometry.groups())
        if all(reported):
            limit = reported
    if requested == "auto":
        requested = "kitty" if kitty else "sixel" if sixel and shutil.which("img2sixel") else "quadrant"
    cell = CELL_SIZE.search(response)
    if cell:
        height, width = (int(value) for value in cell.groups())
        if 1 <= width <= 256 and 1 <= height <= 256:
            return requested, (width, height), kitty, sixel, limit
    return requested, (8, 16), kitty, sixel, limit


@dataclass(frozen=True)
class Layout:
    left: int
    top: int
    cols: int
    rows: int
    pixel_width: int
    pixel_height: int
    screen_cols: int
    screen_rows: int
    frame_width: int = WIDTH
    frame_height: int = HEIGHT

    @classmethod
    def fit(cls, cols, rows, cell_width, cell_height, size=(WIDTH, HEIGHT), limit=None, header_rows=2):
        if cols < 16 or rows < header_rows + 7:
            return None
        available_rows = rows - header_rows - 1
        width, height = size
        factor = min(cols * cell_width / width, available_rows * cell_height / height, 4)
        if limit:
            factor = min(factor, limit[0] / width, limit[1] / height)
        image_cols = max(1, min(cols, math.floor(factor * width / cell_width + 1e-6)))
        image_rows = max(1, min(available_rows, math.floor(factor * height / cell_height + 1e-6)))
        return cls((cols - image_cols) // 2, header_rows + (available_rows - image_rows) // 2,
                   image_cols, image_rows, math.floor(image_cols * cell_width),
                   math.floor(image_rows * cell_height), cols, rows, width, height)

    @classmethod
    def for_terminal(cls, fd, cell, size=(WIDTH, HEIGHT), limit=None, header_rows=2):
        rows, cols, xpixels, ypixels = struct.unpack("HHHH", fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8))
        if cols and rows and xpixels >= cols and ypixels >= rows:
            cell = xpixels / cols, ypixels / rows
        return cls.fit(cols, rows, *cell, size, limit, header_rows)

    def point(self, col, row, clamp=False):
        # SGR mouse coordinates start at 1. Use the center of each cell.
        x, y = col - 1 - self.left, row - 1 - self.top
        if not clamp and not (0 <= x < self.cols and 0 <= y < self.rows):
            return None
        px = math.floor((x + 0.5) * self.frame_width / self.cols)
        py = math.floor((y + 0.5) * self.frame_height / self.rows)
        return (max(0, min(self.frame_width - 1, px)), max(0, min(self.frame_height - 1, py)))


@dataclass(frozen=True)
class TextTargets:
    points: dict

    def point(self, col, row, clamp=False):
        return next((point for left, right, point in self.points.get(row, ()) if left <= col <= right), None)


class Input:
    def __init__(self, lab_mode=False, readout_scroll=False):
        self.buffer = bytearray()
        self.buttons = set()
        self.mouse_point = None
        self.pending_since = None
        self.done = False
        self.actions = []
        self.hotkeys = set(RATINGS if lab_mode else FUNCTION_KEYS.values())
        if readout_scroll:
            self.hotkeys.update((PAGE_UP, PAGE_DOWN))

    def feed(self, data, layout, now):
        self.buffer.extend(data)
        output = bytearray()
        while self.buffer and not self.done:
            token = self.next_token(now)
            if token is None:
                break
            del self.buffer[:len(token)]
            self.pending_since = None
            if token in (b"\x11", b"\x03"):
                self.done = True
                break
            mouse = MOUSE.fullmatch(token)
            if mouse:
                if layout:
                    output.extend(self.mouse(mouse, layout))
            else:
                key = key_event(token)
                if key and key[1] == 0 and key[0] in self.hotkeys:
                    self.actions.append(key[0])
                elif key:
                    output.extend(INPUT.pack(KEY, key[1], 0, key[0]))
        return output

    def next_token(self, now):
        first = self.buffer[0]
        if first == 27:
            if len(self.buffer) > 1:
                second = self.buffer[1]
                if second == ord("["):
                    match = CSI_EVENT.match(self.buffer)
                    if match:
                        return match[0]
                elif second == ord("O"):
                    if len(self.buffer) >= 3:
                        return bytes(self.buffer[:3])
                elif second in (ord("_"), ord("P"), ord("]")):
                    end = self.buffer.find(ST, 2)
                    bell = self.buffer.find(b"\x07", 2) if second == ord("]") else -1
                    if bell >= 0 and (end < 0 or bell < end):
                        return bytes(self.buffer[:bell + 1])
                    if end >= 0:
                        return bytes(self.buffer[:end + 2])
                elif 32 <= second < 127:
                    return bytes(self.buffer[:2])
                else:
                    return ESC
            if self.pending_since is None:
                self.pending_since = now
            if now - self.pending_since >= 0.15 or len(self.buffer) > 4096:
                # Discard an incomplete control sequence as a unit.
                return bytes(self.buffer)
            return None
        size = 4 if 0xf0 <= first <= 0xf4 else 3 if 0xe0 <= first <= 0xef else 2 if 0xc2 <= first <= 0xdf else 1
        if len(self.buffer) < size:
            if self.pending_since is None:
                self.pending_since = now
            if now - self.pending_since < 0.15:
                return None
            size = len(self.buffer)
        return bytes(self.buffer[:size])

    def mouse(self, match, layout):
        code, col, row = (int(match[index]) for index in (1, 2, 3))
        released = match[4] == b"m"
        button = (code & 3) + 1
        active = self.buttons
        point = layout.point(col, row, clamp=bool(active) and (released or bool(code & 32)))
        if point is None and released and button in active:
            point = self.mouse_point
        if point is None or code & 128:
            return b""
        self.mouse_point = point
        if code & 64:
            wheel = button + 3
            return INPUT.pack(PRESS, wheel, *point) + INPUT.pack(RELEASE, wheel, *point)
        if code & 32:
            return INPUT.pack(MOVE, 0, *point)
        if released and button in active:
            active.remove(button)
            return INPUT.pack(RELEASE, button, *point)
        if not released and button <= 3 and button not in active:
            active.add(button)
            return INPUT.pack(PRESS, button, *point)
        return b""


def key_event(token):
    if token == ESC:
        return 0xff1b, 0
    if token.startswith(CSI) or token.startswith(ESC + b"O"):
        final = token[-1]
        params = token[2:-1].split(b";")
        modifier = 0
        if len(params) > 1 and params[-1].isdigit():
            bits = int(params[-1]) - 1
            modifier = (SHIFT if bits & 1 else 0) | (ALT if bits & 2 else 0) | (CTRL if bits & 4 else 0)
        if token.startswith(ESC + b"O") and final in FUNCTION_KEYS:
            return FUNCTION_KEYS[final], modifier
        if final in CURSOR_KEYS:
            return CURSOR_KEYS[final], modifier
        if final == ord("Z"):
            return 0xff09, modifier | SHIFT
        if final == ord("~") and params[0].isdigit():
            key = TILDE_KEYS.get(int(params[0]))
            if key:
                return key, modifier
        return None
    modifier = 0
    if token.startswith(ESC):
        if len(token) != 2:
            return None
        modifier, token = ALT, token[1:]
    if len(token) == 1 and token[0] in SIMPLE_KEYS:
        return SIMPLE_KEYS[token[0]], modifier
    if len(token) == 1 and 1 <= token[0] <= 26:
        return token[0] + 96, modifier | CTRL
    try:
        point = ord(token.decode("utf-8"))
    except (UnicodeError, TypeError):
        return None
    if point < 32:
        return None
    return (point if point <= 255 else 0x01000000 | point), modifier


def position(row, col):
    return f"\x1b[{row + 1};{col + 1}H".encode()


def kitty_image(png, layout):
    payload = base64.b64encode(png)
    parts = [KITTY_DELETE, position(layout.top, layout.left)]
    header = f"a=T,f=100,t=d,q=2,i=1,C=1,c={layout.cols},r={layout.rows},".encode()
    for start in range(0, len(payload), 4096):
        more = int(start + 4096 < len(payload))
        parts.append(ESC + b"_G" + header + f"m={more};".encode() + payload[start:start + 4096] + ST)
        header = b""
    return b"".join(parts)


def ansi_image(image, layout):
    pixels = image.resize((layout.cols, layout.rows * 2), Image.Resampling.LANCZOS).load()
    parts = []
    for row in range(layout.rows):
        parts.append(position(row + layout.top, layout.left))
        previous = None
        for col in range(layout.cols):
            colors = tuple((v & 248) for v in (*pixels[col, row * 2], *pixels[col, row * 2 + 1]))
            if colors != previous:
                parts.append(("\x1b[38;2;%d;%d;%dm\x1b[48;2;%d;%d;%dm" % colors).encode())
                previous = colors
            parts.append("▀".encode())
        parts.append(CSI + b"0m")
    return b"".join(parts)


QUADRANTS = tuple(char.encode() for char in " ▘▝▀▖▌▞▛▗▚▐▜▄▙▟█")


def quadrant_cell(samples):
    # Split four pixels along the color channel with the most contrast.
    ranges = [(min(channel), max(channel)) for channel in zip(*samples)]
    channel = max(range(3), key=lambda index: ranges[index][1] - ranges[index][0])
    low, high = ranges[channel]
    if high - low < 12:
        return 0, (0, 0, 0), samples[0]
    threshold = (low + high) / 2
    mask = sum(1 << index for index, rgb in enumerate(samples) if rgb[channel] < threshold)
    groups = ([rgb for i, rgb in enumerate(samples) if mask & (1 << i)],
              [rgb for i, rgb in enumerate(samples) if not mask & (1 << i)])
    foreground, background = (
        tuple(sum(channel) // len(group) for channel in zip(*group)) for group in groups
    )
    return mask, foreground, background


def quadrant_image(image, layout):
    pixels = image.resize((layout.cols * 2, layout.rows * 2), Image.Resampling.LANCZOS)
    pixels = pixels.filter(ImageFilter.UnsharpMask(radius=0.65, percent=130, threshold=3)).load()
    parts = []
    for row in range(layout.rows):
        parts.append(position(row + layout.top, layout.left))
        previous = None
        for col in range(layout.cols):
            x, y = col * 2, row * 2
            mask, foreground, background = quadrant_cell(
                (pixels[x, y], pixels[x + 1, y], pixels[x, y + 1], pixels[x + 1, y + 1]))
            colors = tuple(value & 248 for value in (*foreground, *background))
            if colors != previous:
                parts.append(("\x1b[38;2;%d;%d;%dm\x1b[48;2;%d;%d;%dm" % colors).encode())
                previous = colors
            parts.append(QUADRANTS[mask])
        parts.append(CSI + b"0m")
    return b"".join(parts)


def braille_image(image, layout):
    pixels = image.convert("L").resize((layout.cols * 2, layout.rows * 4), Image.Resampling.LANCZOS)
    pixels = pixels.filter(ImageFilter.UnsharpMask(radius=0.7, percent=150, threshold=4)).load()
    parts = []
    dots = ((0, 0, 1), (0, 1, 2), (0, 2, 4), (1, 0, 8),
            (1, 1, 16), (1, 2, 32), (0, 3, 64), (1, 3, 128))
    for row in range(layout.rows):
        glyphs = []
        for col in range(layout.cols):
            x, y = col * 2, row * 4
            mask = sum(bit for dx, dy, bit in dots if pixels[x + dx, y + dy] < 128)
            glyphs.append(chr(0x2800 + mask) if mask else " ")
        parts.extend((position(row + layout.top, layout.left), CSI + b"30;107m",
                      "".join(glyphs).encode(), CSI + b"0m"))
    return b"".join(parts)


def draw_image(png, layout, renderer):
    if renderer == "kitty":
        return kitty_image(png, layout)
    with Image.open(io.BytesIO(png)) as source:
        if source.size != (layout.frame_width, layout.frame_height):
            raise ValueError("Unexpected browser frame size")
        image = source.convert("RGB")
    if renderer == "ansi":
        return ansi_image(image, layout)
    if renderer == "quadrant-contrast":
        image = ImageEnhance.Contrast(image).enhance(1.9)
    if renderer in ("quadrant", "quadrant-contrast"):
        return quadrant_image(image, layout)
    if renderer == "braille":
        return braille_image(image, layout)
    # Encode direct SIXEL bytes. The terminal never needs a local image file.
    image = image.resize((layout.pixel_width, layout.pixel_height), Image.Resampling.LANCZOS)
    encoded = io.BytesIO()
    image.save(encoded, format="PNG", compress_level=1)
    result = subprocess.run(["img2sixel", "-p", "48"], input=encoded.getvalue(),
                            capture_output=True, check=True, timeout=3)
    return position(layout.top, layout.left) + result.stdout
