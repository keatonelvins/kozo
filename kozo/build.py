"""Build Kozo from Paper Mono: uv run kozo [--style medium] [--out build]"""
import argparse
import copy
import functools
import math
import tarfile
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import glyphsLib
import ufo2ft
import ufoLib2
from fontTools import subset
from fontTools.designspaceLib import InstanceDescriptor
from fontTools.misc.timeTools import timestampSinceEpoch
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables.ttProgram import Program
from ufo2ft.instantiator import Instantiator

from . import config, dots, figures, grid, letters, marks
from .charset import add_stand_ins, keeps_codepoint, kept_glyphs, prune_features
from .outline import decompose, is_translation, parts_touch, remove_overlaps, snap

# In order: the wedges use the dots, and the G reads Paper Mono's u.
DRAWN = (
    dots.square_dots, marks.wedges, marks.rules, marks.arrows, letters.plain_r, letters.straight_y, letters.spurred_g,
    letters.plain_u, figures.o_for_zero, figures.swooped_one, figures.flat_three, figures.open_four, figures.even_six,
    letters.straight_q, marks.asterisk,
)

LICENSE = (
    "This Font Software is licensed under the SIL Open Font License, Version 1.1. "
    "This license is available with a FAQ at: https://openfontlicense.org"
)

# Family-wide line metrics: 950 / -250 gives a 1.2 em line height and clears Medium's deepest marks (-246).
VERTICAL = dict(
    openTypeHheaAscender=950,
    openTypeHheaDescender=-250,
    openTypeHheaLineGap=0,
    openTypeOS2TypoAscender=950,
    openTypeOS2TypoDescender=-250,
    openTypeOS2TypoLineGap=0,
    openTypeOS2Selection=[7],  # USE_TYPO_METRICS
)


def _source() -> Path:
    """Paper Mono's Glyphs source at the pinned commit, downloaded on the first build."""
    folder = config.ROOT / "paper-mono"
    if not folder.exists():
        url = f"https://github.com/paper-design/paper-mono/archive/{config.PAPER_MONO}.tar.gz"
        with urllib.request.urlopen(url) as response, tarfile.open(fileobj=response, mode="r|gz") as archive:
            archive.extractall(config.ROOT, filter="data")
        (config.ROOT / f"paper-mono-{config.PAPER_MONO}").rename(folder)
    return folder / "sources" / "PaperMono.glyphspackage"


@functools.cache
def _instantiator() -> Instantiator:
    designspace = glyphsLib.to_designspace(glyphsLib.GSFont(str(_source())), ufo_module=ufoLib2, minimal=True)
    return Instantiator.from_designspace(designspace, round_geometry=False)


@functools.cache
def _instance(weight: float) -> ufoLib2.Font:
    location = InstanceDescriptor(designLocation={"Weight": weight}, styleName=f"w{weight:g}")
    return _instantiator().generate_instance(location)


def paper_mono(weight: float, level: float | None = None) -> ufoLib2.Font:
    """A fresh copy of Paper Mono at `weight` on its design axis, its heights read at `level` if that is another weight.

    Widths set how heavy an upright stroke is and heights how heavy a level one, so the two weights part them.
    """
    font = copy.deepcopy(_instance(float(weight)))
    if level is not None and level != weight:
        _take_heights(font, _instance(float(level)))
    return font


def _take_heights(font: ufoLib2.Font, other: ufoLib2.Font) -> None:
    """Give every point, anchor and part of `font` the height it has in `other`, the same drawing at another weight."""
    for glyph in font:
        source = other[glyph.name]
        for contour, source_contour in zip(glyph.contours, source.contours, strict=True):
            for point, source_point in zip(contour.points, source_contour.points, strict=True):
                point.y = source_point.y
            _smooth(contour)
        for anchor, source_anchor in zip(glyph.anchors, source.anchors, strict=True):
            anchor.y = source_anchor.y
        for component, source_component in zip(glyph.components, source.components, strict=True):
            xx, _, yx, _, dx, _ = component.transformation
            _, xy, _, yy, _, dy = source_component.transformation
            component.transformation = (xx, xy, yx, yy, dx, dy)


def _smooth(contour) -> None:
    """Straighten the path through each smooth point: widths and heights from two weights leave a slight bend there."""
    points = contour.points
    for index, point in enumerate(points):
        before, after = points[index - 1], points[(index + 1) % len(points)]
        handles = [neighbour for neighbour in (before, after) if neighbour.type is None]
        if not point.smooth or point.type is None or not handles:
            continue
        # Through two handles the path runs as the line from one to the other does; out of a straight, as the straight.
        along = math.atan2(after.y - before.y, after.x - before.x) if len(handles) == 2 else (
            math.atan2(point.y - before.y, point.x - before.x) if after.type is None
            else math.atan2(after.y - point.y, after.x - point.x)
        )
        for handle, sign in ((before, -1), (after, 1)):
            if handle.type is None:
                reach = sign * math.hypot(handle.x - point.x, handle.y - point.y)
                handle.x, handle.y = point.x + reach * math.cos(along), point.y + reach * math.sin(along)


def letter(style: config.Style):
    """Paper Mono at this style's weight, on the grid, with Kozo's letters drawn. Returns font, kept glyphs, metrics."""
    font = paper_mono(style.paper_weight, style.level_weight)
    metrics = grid.measure(font)
    add_stand_ins(font)
    kept_set = kept_glyphs(font)
    kept = sorted(kept_set)
    font.features.text = prune_features(font.features.text, font.keys(), kept_set)
    for name in kept:
        remove_overlaps(font[name])
    metrics = grid.fit(font, kept, metrics)
    for redraw in DRAWN:
        redraw(font, metrics)
    return font, kept, metrics


def draw(style: config.Style):
    """Kozo at this style, ready to compile. Returns the font and its kept glyph names."""
    font, kept, _ = letter(style)
    # A composite stays one only if it places separate, unturned parts side by side.
    for name in kept:
        glyph = font[name]
        if glyph.components and (
            len(glyph.contours) or not all(map(is_translation, glyph.components)) or parts_touch(font, glyph)
        ):
            decompose(font, glyph)
        remove_overlaps(glyph)
    return font, kept


def name(font, style: config.Style) -> None:
    """Fill in the font info."""
    info = font.info
    major, minor = config.VERSION
    info.familyName = config.FAMILY
    info.styleName = style.name
    info.styleMapFamilyName = config.FAMILY if style.name == "Regular" else f"{config.FAMILY} {style.name}"
    info.postscriptFontName = style.filename
    info.openTypeOS2WeightClass = style.weight_class
    info.postscriptIsFixedPitch = True
    info.versionMajor, info.versionMinor = major, minor * 100  # a font counts in thousandths: Kozo 1.1 is 1.100
    info.openTypeNameUniqueID = f"{major}.{minor * 100:03d};{style.filename}"
    info.copyright = config.COPYRIGHT
    info.openTypeNameDesigner = f"{info.openTypeNameDesigner}, {config.DESIGNER}"  # after Paper Mono's
    info.openTypeNameDesignerURL = config.REPOSITORY
    info.openTypeNameManufacturer = config.DESIGNER
    info.openTypeNameManufacturerURL = config.REPOSITORY
    info.openTypeNameLicense = LICENSE
    info.openTypeNameLicenseURL = "https://openfontlicense.org"
    info.openTypeOS2VendorID = "NONE"
    for field, value in VERTICAL.items():
        setattr(info, field, value)


@functools.cache
def win_metrics() -> tuple[int, int]:
    """usWinAscent and usWinDescent: the family's real extents (+10), so Windows clips no mark or descender."""
    top, bottom = VERTICAL["openTypeHheaAscender"], VERTICAL["openTypeHheaDescender"]
    for style in config.STYLES:
        font, kept = draw(style)
        for glyph_name in kept:
            if bounds := font[glyph_name].getBounds(font):
                top, bottom = max(top, round(bounds.yMax) + 10), min(bottom, round(bounds.yMin) - 10)
    return top, -bottom


def compile_ttf(font, kept) -> TTFont:
    """Compile to TrueType, cut down to the characters among `kept` and what typing them needs."""
    kept_set = set(kept)
    for glyph_name in kept:
        snap(font[glyph_name])
    # Drop unused glyphs before compiling so ufo2ft only compiles Kozo's glyphs (~400 instead of Paper Mono's 818).
    for glyph_name in [n for n in list(font.keys()) if n not in kept_set]:
        del font[glyph_name]
    if "public.glyphOrder" in font.lib:
        font.lib["public.glyphOrder"] = [n for n in font.lib["public.glyphOrder"] if n in kept_set]
    for group, members in list(font.groups.items()):
        filtered = [m for m in members if m in kept_set]
        if filtered:
            font.groups[group] = filtered
        else:
            del font.groups[group]
    ttf = ufo2ft.compileTTF(font, removeOverlaps=False, dropImpliedOnCurves=True, flattenComponents=True)
    ttf["OS/2"].usWinAscent, ttf["OS/2"].usWinDescent = win_metrics()
    options = subset.Options(
        name_IDs=["*"],
        glyph_names=True,
        notdef_outline=True,
        passthrough_tables=True,
        recalc_average_width=True,
    )
    subsetter = subset.Subsetter(options)
    codes = [code for glyph_name in kept for code in font[glyph_name].unicodes if keeps_codepoint(code)]
    subsetter.populate(unicodes=codes)
    subsetter.subset(ttf)
    if "meta" in ttf:
        del ttf["meta"]
    # Unhinted: Windows smooths at every size and keeps thin strokes whole.
    ttf["gasp"] = gasp = newTable("gasp")
    gasp.gaspRange = {0xFFFF: 0x000F}
    ttf["prep"] = prep = newTable("prep")
    prep.program = Program()
    prep.program.fromAssembly(["PUSHW[]", "511", "SCANCTRL[]", "PUSHB[]", "4", "SCANTYPE[]"])
    ttf["head"].flags |= 1 << 3  # sizes are whole pixels
    released = timestampSinceEpoch(datetime(*config.RELEASED, tzinfo=UTC).timestamp())
    ttf["head"].created = ttf["head"].modified = released
    ttf.recalcTimestamp = False
    return ttf


def build(style: config.Style, out: Path) -> None:
    """Write the style's .ttf and .woff2 into `out`."""
    font, kept = draw(style)
    name(font, style)
    ttf = compile_ttf(font, kept)
    out.mkdir(parents=True, exist_ok=True)
    ttf.save(out / f"{style.filename}.ttf")
    ttf["post"].formatType = 3.0
    ttf.flavor = "woff2"
    ttf.save(out / f"{style.filename}.woff2")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the Kozo fonts.")
    names = [style.name for style in config.STYLES]
    parser.add_argument("--style", action="append", type=str.title, choices=names, help="build only this style")
    parser.add_argument("--out", type=Path, default=config.FONTS, help="output folder (default: fonts/)")
    args = parser.parse_args()
    for style in config.STYLES:
        if args.style and style.name not in args.style:
            continue
        start = time.perf_counter()
        build(style, args.out)
        print(f"{style.filename}  {time.perf_counter() - start:.1f}s")


if __name__ == "__main__":
    main()
