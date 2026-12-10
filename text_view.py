"""Terminal layouts for the browser's text, controls, and rendered dimensions."""

import curses
from functools import lru_cache
from itertools import groupby
import re
import textwrap

from PIL import Image, ImageDraw, ImageFont

from lab import SPATIAL_VIEWS, TEXT_VIEWS
from terminal_io import CSI, TextTargets, position
from wire import BACKDROP_SIZE


PANEL_ROWS = 8
FIELDS = {"field": "_______________", "password": " password hidden "}
CONTROLS = (*FIELDS, "button", "link")
COLOR_LEVELS = (0, 95, 135, 175, 215, 255)
COLOR_CUBE = tuple((r, g, b) for r in COLOR_LEVELS for g in COLOR_LEVELS for b in COLOR_LEVELS)
XTERM_COLORS = COLOR_CUBE + tuple((g, g, g) for g in range(8, 239, 10))
RGB = re.compile(r"rgb\(\s*(\d{1,3}),\s*(\d{1,3}),\s*(\d{1,3})\s*\)")


def clip(text, width):
    return text.encode()[:width].decode(errors="ignore").encode()


def page_line(item):
    prefix = "> " if item.focused else "- "
    if item.kind in FIELDS:
        return f"{prefix}{item.label}  [{item.value or FIELDS[item.kind]}]"
    if item.kind in ("button", "link"):
        return f"{prefix}[ {item.label} ]"
    if item.kind in ("focus", "site"):
        return f"{item.kind.capitalize()}: {item.label}"
    return item.label


def padded_field(item, width):
    label_width = min(22, width // 3)
    field_width = min(38, width - label_width - 6)
    mark = ">" if item.focused else " "
    placeholder = "" if item.kind == "field" else FIELDS[item.kind].strip()
    value = item.value or placeholder
    return f"{mark} {item.label[:label_width]:<{label_width}} [{value[:field_width]:<{field_width}}]"


def dialog_lines(items, width, styled):
    heading = next((item.label for item in items if item.kind == "heading"), "Browser form")
    content = [(heading, None)]
    content.extend((page_line(item), item) for item in items if item.kind == "site")
    content.append(("", None))
    for item in items:
        if item.kind in CONTROLS:
            line = padded_field(item, width - 4) if styled and item.kind in FIELDS else page_line(item)
            if item.kind in FIELDS and item.value and (len(page_line(item)) > width - 4 or len(item.value) > 38):
                mark = ">" if item.focused else "-"
                content.extend(((f"{mark} {item.label}", item), (f"  [{item.value}]", item)))
                continue
            content.append((line, item))
    content.append(("", None))
    content.extend((page_line(item), item) for item in items
                   if item.kind in ("status", "focus", "text") or (item.kind == "heading" and item.label != heading))
    if not items:
        content.append(("Waiting for visible page text...", None))
    lines = []
    for paragraph, item in content:
        for line in textwrap.wrap(paragraph, width=width - 4, drop_whitespace=False) or [""]:
            lines.append((b"| " + clip(line, width - 4), item))
    return lines


def has_terminal_colors(fd):
    try:
        curses.setupterm(fd=fd)
        return curses.tigetnum("colors") >= 256
    except curses.error:
        return False


def palette(items):
    css = next((item.label for item in items if item.kind == "theme"), "")
    colors = re.findall(r"rgb\(\s*(\d{1,3}),\s*(\d{1,3}),\s*(\d{1,3})\s*\)|rgba\([^)]*\)", css)
    if len(colors) != 3:
        return b"", b""

    def index(color, default):
        if not all(color):
            return default
        rgb = tuple(int(channel) for channel in color)
        levels = (0, 95, 135, 175, 215, 255)
        red, green, blue = [min(range(6), key=lambda i: abs(levels[i] - channel)) for channel in rgb]
        return 16 + 36 * red + 6 * green + blue

    ink, surface, accent = (index(color, default) for color, default in zip(colors, (16, 231, 25)))
    if ink == surface:
        ink = 16 if surface >= 100 else 231
    if accent == surface:
        accent = ink
    return (f"\x1b[38;5;{ink};48;5;{surface}m".encode(),
            f"\x1b[1;38;5;{accent};48;5;{surface}m".encode())


def target_at(points, item, layout, row, start, end):
    if item and item.target:
        x, y = item.target
        point = x * layout.frame_width // 1000, y * layout.frame_height // 1000
        points.setdefault(row + 1, []).append((start + 1, end + 1, point))


def focused_line(parts, line, item):
    if item and item.focused:
        parts.extend((CSI + b"7m", line, CSI + b"0m"))
    else:
        parts.append(line)


@lru_cache(maxsize=4096)
def xterm_index(rgb):
    r, g, b = (min(range(6), key=lambda i: abs(COLOR_LEVELS[i] - channel)) for channel in rgb)
    cube_index = 36 * r + 6 * g + b
    gray_index = 216 + max(0, min(23, round((sum(rgb) / 3 - 8) / 10)))

    def difference(index):
        return sum((a - b) ** 2 for a, b in zip(rgb, XTERM_COLORS[index]))

    return 16 + min((cube_index, gray_index), key=difference)


def relative_luminance(rgb):
    channels = [value / 255 for value in rgb]
    linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
    return sum(weight * value for weight, value in zip((0.2126, 0.7152, 0.0722), linear))


LUMINANCE = tuple(relative_luminance(rgb) for rgb in XTERM_COLORS)


def spatial_ink(item, background):
    match = RGB.fullmatch(item.ink)
    candidate = xterm_index(tuple(int(channel) for channel in match.groups())) if match else 16
    light, dark = sorted((LUMINANCE[candidate - 16], LUMINANCE[background - 16]))
    if (light + 0.05) / (dark + 0.05) < 4.5:
        candidate = 231 if LUMINANCE[background - 16] < 0.18 else 16
    return f"\x1b[38;5;{candidate};48;5;{background}m".encode()


def backdrop_rows(backdrop, layout):
    width, height = BACKDROP_SIZE
    colors = [xterm_index(tuple(backdrop[i:i + 3])) for i in range(0, len(backdrop), 3)]
    return [[colors[(y * height // layout.rows) * width + x * width // layout.cols]
             for x in range(layout.cols)] for y in range(layout.rows)]


@lru_cache(maxsize=64)
def large_text(text, height, cell_aspect):
    font = ImageFont.load_default(size=24)
    left, top, right, bottom = font.getbbox(text)
    bitmap = Image.new("L", (right - left, bottom - top))
    ImageDraw.Draw(bitmap).text((-left, -top), text, fill=255, font=font)
    width = max(1, round(bitmap.width * height / (bitmap.height * cell_aspect)))
    pixels = bitmap.resize((width, height * 2), Image.Resampling.LANCZOS).load()
    blocks = " ▀▄█"
    return tuple("".join(blocks[(pixels[x, row * 2] >= 100) + 2 * (pixels[x, row * 2 + 1] >= 100)]
                         for x in range(width)) for row in range(height))


def add_positioned_text(parts, points, placements, background, layout, row, col, lines, width, item, bold):
    end = col + width
    if any(candidate not in placements or any(col < right and end > left for left, right in placements[candidate])
           for candidate in range(row, row + len(lines))):
        return False
    for index, line in enumerate(lines, row):
        placements[index].append((col, end))
        parts.append(position(index, col))
        if background:
            color = background[index - layout.top][col - layout.left + width // 2]
            parts.append(spatial_ink(item, color))
        if bold:
            parts.append(CSI + b"1m")
        focused_line(parts, line, item)
        if background or bold:
            parts.append(CSI + b"0m")
        target_at(points, item, layout, index, col, end - 1)
    return True


def spatial_panel(items, layout, backdrop=b"", emphasize=False):
    last_row = layout.top + layout.rows
    last_col = layout.left + layout.cols
    placements = {row: [] for row in range(layout.top, last_row)}
    points = {}
    parts = []
    background = backdrop_rows(backdrop, layout) if backdrop else []
    for row in placements:
        parts.extend((position(row, 0), CSI + b"2K"))
        if background:
            parts.append(position(row, layout.left))
            for color, cells in groupby(background[row - layout.top]):
                parts.append(f"\x1b[48;5;{color}m".encode())
                parts.append(b" " * sum(1 for _ in cells))
            parts.append(CSI + b"0m")
    site = next((page_line(item) for item in items if item.kind == "site"), "")
    if site:
        parts.extend((position(1, 0), CSI + b"2K", clip(site, layout.screen_cols - 1)))
    for item in items:
        if item.placement is None:
            continue
        x, y = item.placement
        if emphasize and item.target is not None:
            y = item.target[1]
        col = layout.left + x * layout.cols // 1000
        row = layout.top + y * layout.rows // 1000
        font_rows = item.font_height * layout.rows / 1000
        bold = emphasize and font_rows >= 2
        if (emphasize and font_rows >= 2.5 and item.kind in ("heading", "status", "text")
                and re.fullmatch(r"[A-Z0-9 -]{1,10}", item.label) and any(char.isdigit() for char in item.label)):
            aspect = max(0.1, round((layout.pixel_width / layout.cols) / (layout.pixel_height / layout.rows), 2))
            glyphs = large_text(item.label, min(5, round(font_rows)), aspect)
            width = len(glyphs[0])
            if width <= layout.cols:
                measured = item.text_width * layout.cols // 1000
                start = max(layout.left, min(last_col - width, col + (measured - width) // 2))
                if add_positioned_text(parts, points, placements, background, layout, row, start,
                                       tuple(line.encode() for line in glyphs), width, item, bold=False):
                    continue
        line = clip(page_line(item), last_col - col)
        if not line:
            continue
        for candidate in range(row, min(row + 3, last_row)):
            if add_positioned_text(parts, points, placements, background, layout, candidate, col,
                                   (line,), len(line), item, bold):
                break
    return b"".join(parts), TextTargets(points), 0


def page_panel(items, layout, assist, offset, color=False, backdrop=b""):
    if assist in SPATIAL_VIEWS:
        return spatial_panel(items, layout, backdrop, emphasize=assist == "spatial")
    rows = layout.screen_rows - 3 if assist in TEXT_VIEWS else PANEL_ROWS
    width = layout.screen_cols - 1
    framed = assist in ("dialog", "styled")
    if framed:
        width = min(width, 76)
        content = dialog_lines(items, width, assist == "styled")
        offset = min(offset, max(0, len(content) - (rows - 2)))
        border = (b"+" + b"-" * (width - 2) + b"+", None)
        content = [border, *content[offset:offset + rows - 2], border]
    else:
        content = []
        for item in items:
            if item.kind == "theme":
                continue
            line = page_line(item)
            wrapped = textwrap.wrap(line, width=width) if assist == "text" else [line]
            content.extend((clip(part, width), item) for part in wrapped)
        if not content:
            content.append((b"Waiting for visible page text...", None))
        offset = min(offset, max(0, len(content) - rows))
        content = content[offset:offset + rows]
    surface, accent = palette(items) if assist == "styled" and color else (b"", b"")
    parts = []
    points = {}
    for index in range(rows):
        line, item = content[index] if index < len(content) else (b"", None)
        row = 2 + index
        parts.extend((position(row, 0), CSI + b"2K"))
        if line and surface:
            parts.extend((surface, b" " * width, position(row, 0),
                          accent if line.startswith(b"+") or (item and item.kind == "button") else surface))
        focused_line(parts, line, item)
        target_at(points, item, layout, row, 0, width - 1)
        if framed and line.startswith(b"|"):
            parts.extend((position(row, width - 1), surface, b"|"))
        if surface:
            parts.append(CSI + b"0m")
    return b"".join(parts), TextTargets(points), offset
