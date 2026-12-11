"""The grid, the weights, the names."""
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAPER_MONO = "74fc5537cc1f7b39aa8cccfa7dd3822e17143cca"  # the upstream commit Kozo is drawn from
FONTS = ROOT / "fonts"

FAMILY = "Kozo"
VERSION = (1, 0)
RELEASED = (2026, 12, 13)  # stamped in place of the build time, so a build repeats exactly
REPOSITORY = "https://github.com/keatonelvins/kozo"
COPYRIGHT = " ".join(f"{notice}." for notice in (ROOT / "OFL.txt").read_text().split("\n\n")[0].splitlines())
DESIGNER = "Keaton Elvins"

# Font units, 1000 to the em. The cell and the x-height are whole pixels on a 2x screen at 15 and 20 px.
CELL = 600
X_HEIGHT = 500
DESCENDER = -225
LINE_ASCENDER = 950
LINE_DESCENDER = -250
ITALIC_ANGLE = 10.0  # degrees right of upright


@dataclass(frozen=True)
class Style:
    name: str
    weight_class: int
    paper_weight: float   # Paper Mono weight for upright strokes (its Regular is 86)
    level_weight: float   # Paper Mono weight for level strokes
    box_weight: float     # single-weight Paper Mono value for box-drawing strokes (│ == ─)
    keycap_weight: float  # heavier Paper Mono weight so scaled-down keycaps match text strokes
    italic: bool = False

    @property
    def filename(self) -> str:
        return f"{FAMILY}-{self.name.replace(' ', '')}"

    @property
    def panose_weight(self) -> int:
        return {100: 2, 300: 4, 400: 5, 500: 6, 700: 8}.get(self.weight_class, 5)

    @property
    def style_map_family(self) -> str:
        """RIBBI style-linked family name: Regular/Italic/Bold/Bold Italic share Kozo; others pair upright+italic."""
        base = self.name.removesuffix(" Italic")
        if base in ("Regular", "Italic", "Bold"):
            return FAMILY
        return f"{FAMILY} {base}"

    @property
    def style_map_style(self) -> str:
        base = self.name.removesuffix(" Italic")
        if base == "Bold":
            return "bold italic" if self.italic else "bold"
        return "italic" if self.italic else "regular"


_WEIGHTS = (
    ("Thin", 100, 48, 42, 46, 60),
    ("Light", 300, 66, 58, 62, 80),
    ("Regular", 400, 84, 76, 78, 100),
    ("Medium", 500, 103, 93, 90, 112),
    ("Bold", 700, 126, 110, 100, 118),
)

STYLES = tuple(
    style
    for label, weight_class, paper_weight, level_weight, box_weight, keycap_weight in _WEIGHTS
    for style in (
        Style(label, weight_class, paper_weight, level_weight, box_weight, keycap_weight, italic=False),
        Style(
            "Italic" if label == "Regular" else f"{label} Italic",
            weight_class,
            paper_weight,
            level_weight,
            box_weight,
            keycap_weight,
            italic=True,
        ),
    )
)
