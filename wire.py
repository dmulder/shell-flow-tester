"""Private wire format between the terminal app and its browser child."""

from dataclasses import dataclass
import json
import struct

WIDTH, HEIGHT = 800, 480
FRAME_LENGTH = struct.Struct("!I")
TEXT_LENGTH = struct.Struct("!I")
INPUT = struct.Struct("!BBHI")
MAX_FRAME = 2 * 1024 * 1024
MOVE, PRESS, RELEASE, KEY, ZOOM = range(1, 6)
SHIFT, CTRL, ALT = 1, 4, 8
MIN_ZOOM, MAX_ZOOM = 50, 250


@dataclass(frozen=True)
class PageItem:
    kind: str
    label: str
    focused: bool
    value: str
    target: tuple[int, int] | None
    placement: tuple[int, int] | None


def printable(text):
    return "".join(char if char.isprintable() else " " for char in text)


def page_point(value):
    if value is None:
        return None
    if not isinstance(value, list) or len(value) != 2 or any(type(n) is not int or not 0 <= n < 1000 for n in value):
        raise ValueError("Invalid browser page coordinates")
    return tuple(value)


def pack_screen(png, lines):
    text = json.dumps(lines, ensure_ascii=True, separators=(",", ":")).encode()
    payload = TEXT_LENGTH.pack(len(text)) + text + png
    return FRAME_LENGTH.pack(len(payload)) + payload


def unpack_screen(payload):
    if len(payload) < TEXT_LENGTH.size:
        raise ValueError("Missing browser screen data")
    end = TEXT_LENGTH.size + TEXT_LENGTH.unpack_from(payload)[0]
    if end > len(payload):
        raise ValueError("Incomplete browser page text")
    items = json.loads(payload[TEXT_LENGTH.size:end])
    if not isinstance(items, list):
        raise ValueError("Invalid browser page text")
    clean = []
    for kind, text, focused, value, target, placement in items:
        if not isinstance(kind, str) or not isinstance(text, str) or not isinstance(focused, bool) or not isinstance(value, str):
            raise ValueError("Invalid browser page item")
        # Page content must never insert terminal control sequences, newlines, or bidi overrides.
        clean.append(PageItem(kind, printable(text), focused, printable(value), page_point(target), page_point(placement)))
    return payload[end:], tuple(clean)


class FrameReader:
    def __init__(self):
        self.buffer = bytearray()
        self.length = 0

    def feed(self, data):
        """Return the newest complete browser update, keeping any partial frame."""
        newest = None
        self.buffer.extend(data)
        while True:
            if not self.length:
                if len(self.buffer) < FRAME_LENGTH.size:
                    return newest
                self.length, = FRAME_LENGTH.unpack_from(self.buffer)
                del self.buffer[:FRAME_LENGTH.size]
                if not 0 < self.length <= MAX_FRAME:
                    raise ValueError("Invalid frame length from browser")
            if len(self.buffer) < self.length:
                return newest
            newest = bytes(self.buffer[:self.length])
            del self.buffer[:self.length]
            self.length = 0
