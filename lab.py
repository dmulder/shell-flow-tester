"""Comparable browser and terminal settings for the interactive fixture run."""

from dataclasses import dataclass

from wire import HEIGHT, WIDTH


VIEWPORTS = {"standard": (WIDTH, HEIGHT), "compact": (560, 420), "portrait": (480, 560), "tight": (420, 360)}
TEXT_RENDERERS = ("quadrant", "ansi", "braille", "quadrant-contrast")
SPATIAL_VIEWS = ("spatial-plain", "spatial")
TEXT_VIEWS = {
    "text": "text only", "dialog": "text dialog", "styled": "styled dialog",
    "spatial-plain": "page layout", "spatial": "page layout with colors and emphasis",
}
RATINGS = {
    0xffc2: "clear + input works",   # F5
    0xffc3: "clear + input problem", # F6
    0xffc4: "hard to read",           # F7
    0xffc5: "blank",                  # F8
}


@dataclass(frozen=True)
class Case:
    name: str
    renderer: str
    viewport: str
    zoom: int
    assist: str = "off"
    min_font_size: int = 0

    @property
    def size(self):
        return VIEWPORTS[self.viewport]

    def command(self):
        command = "shell-flow-tester"
        if self.assist not in TEXT_VIEWS:
            command += " --renderer " + self.renderer
        command += f" --viewport {self.viewport} --zoom {self.zoom}"
        if self.assist != "off":
            command += " --assist " + self.assist
        if self.min_font_size:
            command += f" --min-font-size {self.min_font_size}"
        return command

    def description(self):
        details = TEXT_VIEWS.get(self.assist, self.renderer)
        details += f", {self.viewport}, {self.zoom}%"
        if self.assist == "panel":
            details += ", text panel"
        if self.min_font_size:
            details += f", {self.min_font_size}px minimum font"
        return details


def build_cases(native):
    return [
        Case(f"{mode} native pixels{label}", mode, "standard", zoom)
        for mode in native for zoom, label in ((100, ""), (125, " with larger page text"))
    ] + [
        Case("Old ANSI baseline", "ansi", "standard", 100),
        Case("ANSI with larger page text", "ansi", "compact", 125),
        Case("Quadrants at old viewport", "quadrant", "standard", 100),
        Case("Quadrants with smaller viewport", "quadrant", "compact", 100),
        Case("Current ANSI fallback", "quadrant", "compact", 125),
        Case("Quadrants with extra page zoom", "quadrant", "compact", 150),
        Case("Narrow layout and extra vertical room", "quadrant", "portrait", 125),
        Case("Fine monochrome dots", "braille", "compact", 125),
        Case("Quadrants at tight viewport", "quadrant", "tight", 125),
        Case("Tight viewport with extra page zoom", "quadrant", "tight", 150),
        Case("Quadrants with stronger contrast", "quadrant-contrast", "compact", 125),
        Case("Fine monochrome dots at tight viewport", "braille", "tight", 125),
    ]


def text_cases():
    return [
        Case("Quadrants baseline", "quadrant", "compact", 125),
        Case("Larger browser fonts", "quadrant", "compact", 125, min_font_size=28),
        Case("Browser image with terminal text", "quadrant", "compact", 125, assist="panel"),
        Case("Text and input boxes", "quadrant", "compact", 125, assist="text"),
        Case("Web form as a terminal dialog", "quadrant", "compact", 125, assist="dialog"),
        Case("Page-colored dialog and aligned fields", "quadrant", "compact", 125, assist="styled"),
        Case("Text at browser page positions", "quadrant", "compact", 125, assist="spatial-plain"),
        Case("Page positions, colors, and large text", "quadrant", "compact", 125, assist="spatial"),
    ]


def report(cases, ratings):
    for index, case in enumerate(cases, 1):
        score = ratings[index - 1] if index <= len(ratings) else "not tested"
        yield f"{index}. {case.name} [{case.description()}]: {score}"
    working = [(index, case.command()) for index, (case, score) in enumerate(zip(cases, ratings), 1)
               if score == RATINGS[0xffc2]]
    if working:
        yield "Commands for clear, interactive trials"
        for index, command in working:
            yield f"Trial {index}: {command}"
