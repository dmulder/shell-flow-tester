"""Comparable browser and terminal settings for the interactive fixture run."""

from dataclasses import dataclass

from wire import HEIGHT, WIDTH


VIEWPORTS = {"standard": (WIDTH, HEIGHT), "compact": (560, 420), "portrait": (480, 560), "tight": (420, 360)}
TEXT_RENDERERS = ("quadrant", "ansi", "braille", "quadrant-contrast")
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

    @property
    def size(self):
        return VIEWPORTS[self.viewport]

    def command(self):
        return (f"shell-flow-tester --renderer {self.renderer} "
                f"--viewport {self.viewport} --zoom {self.zoom}")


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


def report(cases, ratings):
    for index, case in enumerate(cases, 1):
        score = ratings[index - 1] if index <= len(ratings) else "not tested"
        yield (f"{index}. {case.name} [{case.renderer}, {case.viewport}, {case.zoom}%]: {score}")
    winner = next((case for case, score in zip(cases, ratings)
                   if score == RATINGS[0xffc2]), None)
    if winner:
        yield f"First clear, interactive profile: {winner.command()}"
