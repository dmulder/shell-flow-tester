"""Terminal layouts for the browser's text, controls, and rendered dimensions."""

import curses
import re
import textwrap

from lab import TEXT_VIEWS
from terminal_io import CSI, TextTargets, position


PANEL_ROWS = 8
FIELDS = {"field": "_______________", "password": " password hidden ", "code": " code hidden "}
CONTROLS = (*FIELDS, "button", "link")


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


def spatial_panel(items, layout):
    last_row = layout.top + layout.rows
    last_col = layout.left + layout.cols
    placements = {row: [] for row in range(layout.top, last_row)}
    points = {}
    parts = []
    for row in placements:
        parts.extend((position(row, 0), CSI + b"2K"))
    site = next((page_line(item) for item in items if item.kind == "site"), "")
    if site:
        parts.extend((position(1, 0), CSI + b"2K", clip(site, layout.screen_cols - 1)))
    for item in items:
        if item.placement is None:
            continue
        x, y = item.placement
        col = layout.left + x * layout.cols // 1000
        row = layout.top + y * layout.rows // 1000
        line = clip(page_line(item), last_col - col)
        if not line:
            continue
        end = col + len(line)
        for candidate in range(row, min(row + 3, last_row)):
            if any(col < right and end > left for left, right in placements[candidate]):
                continue
            placements[candidate].append((col, end))
            parts.append(position(candidate, col))
            focused_line(parts, line, item)
            target_at(points, item, layout, candidate, col, end - 1)
            break
    return b"".join(parts), TextTargets(points), 0


def page_panel(items, layout, assist, offset, color=False):
    if assist == "spatial":
        return spatial_panel(items, layout)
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
