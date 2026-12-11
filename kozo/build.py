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
from typing import Any

import glyphsLib
import ufo2ft
import ufoLib2
from fontTools import subset
from fontTools.designspaceLib import (
    AxisDescriptor,
    AxisLabelDescriptor,
    DesignSpaceDocument,
    InstanceDescriptor,
    SourceDescriptor,
)
from fontTools.misc.timeTools import timestampSinceEpoch
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables.ttProgram import Program
from ufo2ft.constants import TRUETYPE_OVERLAP_KEY
from ufo2ft.instantiator import Instantiator

from . import config, dots, figures, grid, italic, kern, letters, marks
from .charset import KEYCAPS, add_stand_ins, keeps_codepoint, kept_glyphs, parse_features, prune_features
from .outline import decompose, has_overlap, is_translation, parts_touch, remove_overlaps, snap

# Paper Mono source glyphs whose contours DRAWN unpacks via segments() and needs unioned first.
_DRAWN_SOURCES = frozenset({"n", "one", "three", "four", "six", "seven", "r", "u", "y", "G"})

# In order: the wedges use the dots, and the G reads Paper Mono's u.
DRAWN = (
    dots.square_dots, marks.wedges, marks.rules, marks.arrows, marks.keycaps, letters.plain_r, letters.straight_y,
    letters.spurred_g, letters.plain_u, figures.swooped_one, figures.flat_three,
    figures.open_four, figures.even_six, letters.straight_q, letters.tuck_h, marks.asterisk,
    marks.terminal_grid, marks.geometric_shapes, marks.braille,
)

LICENSE = (
    "This Font Software is licensed under the SIL Open Font License, Version 1.1. "
    "This license is available with a FAQ at: https://openfontlicense.org"
)

VERTICAL: dict[str, Any] = {
    "openTypeHheaAscender": config.LINE_ASCENDER,
    "openTypeHheaDescender": config.LINE_DESCENDER,
    "openTypeHheaLineGap": 0,
    "openTypeOS2TypoAscender": config.LINE_ASCENDER,
    "openTypeOS2TypoDescender": config.LINE_DESCENDER,
    "openTypeOS2TypoLineGap": 0,
    "openTypeOS2Selection": [7, 8],  # USE_TYPO_METRICS | WWS
}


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
        assert glyph.name is not None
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


def letter(style: config.Style, *, variable: bool = False):
    """Paper Mono at this style's weight, on the grid, with Kozo's letters drawn. Returns font, kept glyphs, metrics."""
    font = paper_mono(style.paper_weight, style.level_weight)
    # Single-weight box drawing keeps │ and ─ equal and Bold inner counters open.
    box_source = paper_mono(style.box_weight)
    for glyph_name in list(font.keys()):
        if any(0x2500 <= code <= 0x257F for code in font[glyph_name].unicodes):
            font[glyph_name] = copy.deepcopy(box_source[glyph_name])
    # Heavier keycaps keep stroke weight matched after scaling into the cell.
    keycap_source = paper_mono(style.keycap_weight)
    keycap_set = set(KEYCAPS)
    for glyph_name in list(font.keys()):
        if any(code in keycap_set for code in font[glyph_name].unicodes):
            glyph = copy.deepcopy(keycap_source[glyph_name])
            if glyph.components:
                decompose(keycap_source, glyph)
            font[glyph_name] = glyph
    metrics = grid.measure(font)
    add_stand_ins(font)
    feature_doc = parse_features(font.features.text, font.keys())
    kept_set = kept_glyphs(font, feature_doc=feature_doc)
    kept = sorted(kept_set)
    font.features.text = prune_features(feature_doc, kept_set)
    for name in _DRAWN_SOURCES:
        remove_overlaps(font[name])
    metrics = grid.fit(font, kept, metrics)
    for redraw in DRAWN:
        redraw(font, metrics)
    kept = sorted(kept_glyphs(font))
    font.features.text = f"{font.features.text}\n{kern.feature(font, kept)}\n"
    if style.italic:
        italic.slant(font, metrics, kept, add_extrema=not variable)
    return font, kept, metrics


def draw(style: config.Style):
    """Kozo at this style, ready to compile. Returns the font, kept glyph names, and metrics."""
    font, kept, metrics = letter(style)
    # A composite stays one only if it places separate, unturned parts side by side.
    for name in kept:
        glyph = font[name]
        if glyph.components and (
            len(glyph.contours) or not all(map(is_translation, glyph.components)) or parts_touch(font, glyph)
        ):
            decompose(font, glyph)
        remove_overlaps(glyph)
    return font, kept, metrics


def name(font, style: config.Style, metrics: grid.Metrics) -> None:
    """Fill in the font info."""
    info = font.info
    major, minor = config.VERSION
    info.familyName = config.FAMILY
    info.styleName = style.name
    info.styleMapFamilyName = style.style_map_family
    info.styleMapStyleName = style.style_map_style
    info.postscriptFontName = style.filename
    info.openTypeOS2WeightClass = style.weight_class
    info.openTypeOS2Panose = [2, 0, style.panose_weight, 9, 0, 0, 0, 0, 0, 0]
    info.postscriptIsFixedPitch = True
    rule_weight = max(30, round(metrics.bar * 0.72))
    info.postscriptUnderlineThickness = rule_weight
    info.openTypeOS2StrikeoutSize = rule_weight
    info.openTypeOS2StrikeoutPosition = round(metrics.xheight * 0.56)
    info.openTypeHheaCaretSlopeRise = 1000
    if style.italic:
        info.italicAngle = -config.ITALIC_ANGLE
        info.openTypeHheaCaretSlopeRun = round(1000 * math.tan(math.radians(config.ITALIC_ANGLE)))
    else:
        info.italicAngle = 0
        info.openTypeHheaCaretSlopeRun = 0
    info.versionMajor, info.versionMinor = major, minor * 100  # a font counts in thousandths: Kozo 1.1 is 1.100
    info.openTypeNameUniqueID = f"{major}.{minor * 100:03d};{style.filename}"
    info.copyright = config.COPYRIGHT
    info.openTypeNameDesigner = f"{info.openTypeNameDesigner}, {config.DESIGNER}"
    info.openTypeNameDesignerURL = config.REPOSITORY
    info.openTypeNameManufacturer = config.DESIGNER
    info.openTypeNameManufacturerURL = config.REPOSITORY
    info.openTypeNameLicense = LICENSE
    info.openTypeNameLicenseURL = "https://openfontlicense.org"
    info.openTypeOS2VendorID = "KOZO"
    for field, value in VERTICAL.items():
        setattr(info, field, value)


def _trim_ufo(font, kept: list[str]) -> None:
    """Drop unused glyphs before compiling so ufo2ft skips Paper Mono's dropped alternates and ligatures."""
    kept_set = set(kept)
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


def _finalize_ttf(ttf: TTFont, font, kept: list[str]) -> TTFont:
    """Apply line metrics, subsetting, unhinted rasterizer tables, and reproducible timestamps."""
    # Match hhea/Typo line metrics so Windows GDI keeps the 1.2 em cell and box-drawing verticals join.
    os2: Any = ttf["OS/2"]
    os2.usWinAscent = config.LINE_ASCENDER
    os2.usWinDescent = -config.LINE_DESCENDER
    options = subset.Options(
        name_IDs=["*"],
        layout_features=["*"],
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
    gasp: Any = newTable("gasp")
    gasp.gaspRange = {0xFFFF: 0x000F}
    ttf["gasp"] = gasp
    prep: Any = newTable("prep")
    prep.program = Program()
    prep.program.fromAssembly(["PUSHW[]", "511", "SCANCTRL[]", "PUSHB[]", "4", "SCANTYPE[]"])
    ttf["prep"] = prep
    head: Any = ttf["head"]
    head.flags |= 1 << 3  # sizes are whole pixels
    released = timestampSinceEpoch(datetime(*config.RELEASED, tzinfo=UTC).timestamp())
    head.created = head.modified = released
    ttf.recalcTimestamp = False
    return ttf


def compile_ttf(font, kept) -> TTFont:
    """Compile to TrueType, cut down to the characters among `kept` and what typing them needs."""
    for glyph_name in kept:
        snap(font[glyph_name])
    _trim_ufo(font, kept)
    ttf = ufo2ft.compileTTF(font, removeOverlaps=False, dropImpliedOnCurves=True, flattenComponents=True)
    return _finalize_ttf(ttf, font, kept)


def compile_variable_ttf() -> TTFont:
    """Compile the 5x2 variable TrueType font (wght 100..700 x slnt -10..0)."""
    masters: list[tuple[config.Style, Any]] = []
    kept: list[str] = []
    for style in config.STYLES:
        font, kept, metrics = letter(style, variable=True)
        name(font, style, metrics)
        _trim_ufo(font, kept)
        masters.append((style, font))

    # Decompose any glyph with mixed contours or non-translation components consistently across all masters.
    to_decompose = {
        glyph_name
        for glyph_name in kept
        if any(
            font[glyph_name].components
            and (len(font[glyph_name].contours) or not all(map(is_translation, font[glyph_name].components)))
            for _, font in masters
        )
    }
    for _, font in masters:
        for glyph_name in to_decompose:
            if font[glyph_name].components:
                decompose(font, font[glyph_name])

    # Flag only glyphs that genuinely overlap so non-overlapping glyphs stay unflagged in CoreText.
    overlapping = {
        glyph_name
        for glyph_name in kept
        if any(has_overlap(font, font[glyph_name]) for _, font in masters)
    }
    for _, font in masters:
        for glyph_name in overlapping:
            font[glyph_name].lib[TRUETYPE_OVERLAP_KEY] = True

    ds = DesignSpaceDocument()
    ds.addAxis(
        AxisDescriptor(
            tag="wght",
            name="Weight",
            minimum=100,
            default=400,
            maximum=700,
            axisLabels=[
                AxisLabelDescriptor(name="Thin", userValue=100),
                AxisLabelDescriptor(name="Light", userValue=300),
                AxisLabelDescriptor(name="Regular", userValue=400, linkedUserValue=700, elidable=True),
                AxisLabelDescriptor(name="Medium", userValue=500),
                AxisLabelDescriptor(name="Bold", userValue=700),
            ],
        )
    )
    ds.addAxis(
        AxisDescriptor(
            tag="slnt",
            name="Slant",
            minimum=-config.ITALIC_ANGLE,
            default=0,
            maximum=0,
            axisLabels=[
                AxisLabelDescriptor(name="Upright", userValue=0, linkedUserValue=-config.ITALIC_ANGLE, elidable=True),
                AxisLabelDescriptor(name="Italic", userValue=-config.ITALIC_ANGLE),
            ],
        )
    )

    default_font = None
    for style, font in masters:
        location = {"Weight": style.weight_class, "Slant": -config.ITALIC_ANGLE if style.italic else 0}
        src = SourceDescriptor()
        src.font = font
        src.name = style.filename
        src.familyName = config.FAMILY
        src.styleName = style.name
        src.location = location
        if style.name == "Regular":
            src.copyLib = src.copyInfo = src.copyGroups = src.copyFeatures = True
            default_font = font
        ds.addSource(src)
        ds.addInstance(InstanceDescriptor(familyName=config.FAMILY, styleName=style.name, location=location))

    assert default_font is not None
    ttf = ufo2ft.compileVariableTTF(ds, dropImpliedOnCurves=True, flattenComponents=True)
    name_table: Any = ttf["name"]
    name_table.setName(config.FAMILY, 25, 3, 1, 0x0409)
    return _finalize_ttf(ttf, default_font, kept)


def build(style: config.Style, out: Path) -> None:
    """Write the style's .ttf and .woff2 into `out`."""
    font, kept, metrics = draw(style)
    name(font, style, metrics)
    ttf = compile_ttf(font, kept)
    out.mkdir(parents=True, exist_ok=True)
    ttf.save(out / f"{style.filename}.ttf")
    post: Any = ttf["post"]
    post.formatType = 3.0
    ttf.flavor = "woff2"
    ttf.save(out / f"{style.filename}.woff2")


def build_variable(out: Path) -> None:
    """Write the variable webfont `Kozo-Variable.woff2` into `out`."""
    ttf = compile_variable_ttf()
    out.mkdir(parents=True, exist_ok=True)
    post: Any = ttf["post"]
    post.formatType = 3.0
    ttf.flavor = "woff2"
    ttf.save(out / f"{config.FAMILY}-Variable.woff2")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the Kozo fonts.")
    names = [style.name for style in config.STYLES]
    parser.add_argument("--style", action="append", type=str.title, choices=names, help="build only this style")
    parser.add_argument("--variable", action="store_true", help="build Kozo-Variable.woff2")
    parser.add_argument("--out", type=Path, default=config.FONTS, help="output folder (default: fonts/)")
    args = parser.parse_args()
    build_statics = bool(args.style) or not args.variable
    build_vf = args.variable or not args.style
    if build_statics:
        for style in config.STYLES:
            if args.style and style.name not in args.style:
                continue
            start = time.perf_counter()
            build(style, args.out)
            print(f"{style.filename}  {time.perf_counter() - start:.1f}s")
    if build_vf:
        start = time.perf_counter()
        build_variable(args.out)
        print(f"{config.FAMILY}-Variable  {time.perf_counter() - start:.1f}s")


if __name__ == "__main__":
    main()
