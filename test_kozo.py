"""One fact about each letter Kozo draws, at every weight, and what the built fonts promise."""
import functools
import io
import math
import unicodedata
from typing import Any

import pytest
import uharfbuzz as hb
from booleanOperations import union, xor
from fontTools.misc.bezierTools import calcQuadraticBounds
from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import OVERLAP_COMPOUND, flagOverlapSimple
from fontTools.varLib.instancer import instantiateVariableFont
from ufoLib2.objects import Contour, Glyph
from ufoLib2.objects import Point as UfoPoint

from kozo import build, config, italic, letters
from kozo.charset import FEATURES, KEYCAPS, keeps_codepoint
from kozo.outline import polygons, runs

UPRIGHTS = tuple(style for style in config.STYLES if not style.italic)
ITALICS = tuple(style for style in config.STYLES if style.italic)
CELL_HEIGHT = config.LINE_ASCENDER - config.LINE_DESCENDER
CELL_MID_Y = (config.LINE_ASCENDER + config.LINE_DESCENDER) / 2.0


@functools.cache
def _lettered(style: config.Style):
    font, _, metrics = build.letter(style)
    return font, metrics


@pytest.fixture(scope="module", params=UPRIGHTS, ids=lambda style: style.name.lower())
def lettered(request):
    """Paper Mono at one upright weight, on the grid, with Kozo's letters drawn and nothing else done."""
    return _lettered(request.param)


@pytest.fixture(scope="module", params=ITALICS, ids=lambda style: style.filename.lower())
def slanted(request):
    """Kozo at one italic weight, after optical compensation and shearing."""
    font, metrics = _lettered(request.param)
    return request.param, font, metrics


def _hb_font(ttf: TTFont):
    data = io.BytesIO()
    ttf.save(data)
    harfbuzz: Any = hb
    return harfbuzz.Font(harfbuzz.Face(data.getvalue()))


def corners(contour) -> list[tuple[float, float]]:
    return [(point.x, point.y) for point in contour.points if point.type is not None]


def level_edges(font, name: str, height: float) -> list[float]:
    """The lengths of the glyph's straight edges that lie along `height`."""
    lengths = []
    for contour in font[name].contours:
        points = corners(contour)
        for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]):
            if abs(y0 - height) < 0.01 and abs(y1 - height) < 0.01:
                lengths.append(abs(x1 - x0))
    return lengths


def test_dots_are_squares_on_their_lines(lettered):
    font, metrics = lettered
    (period,) = font["period"].contours
    xs, ys = zip(*corners(period))
    assert len(period.points) == 4
    assert max(xs) - min(xs) == max(ys) - min(ys)
    assert min(ys) == 0
    upper, _ = sorted(font["colon"].contours, key=lambda contour: -contour.points[0].y)
    assert max(y for _, y in corners(upper)) == pytest.approx(metrics.xheight)
    assert max(y for c in font["dieresiscomb"].contours for _, y in corners(c)) == pytest.approx(metrics.ascender)
    (bullet,) = font["bullet"].contours
    bullet_xs, bullet_ys = zip(*corners(bullet))
    assert max(bullet_xs) - min(bullet_xs) == max(bullet_ys) - min(bullet_ys) == 2 * (max(xs) - min(xs))
    assert len(font["degree"].contours[0].points) > 4  # a ring stays round


def test_one_mark_one_size(lettered):
    font, _ = lettered

    def dot_side(name: str) -> float:
        """The side of the glyph's squares (they are all one size)."""
        sides = set()
        for contour in font[name].contours:
            xs, ys = zip(*corners(contour))
            wide, tall = round(max(xs) - min(xs), 6), round(max(ys) - min(ys), 6)  # a dot off the grid is a float
            if len(contour.points) == 4 and wide == tall:
                sides.add(wide)
        (side,) = sides
        return side

    assert dot_side("exclam") == dot_side("question") < dot_side("period")
    assert dot_side("divide") == dot_side("dotaccentcomb")


def test_i_dot_stands_on_its_stem(lettered):
    font, metrics = lettered
    left, right = runs(polygons(font, font["idotless"]), y=metrics.xheight / 2)[0]
    dot = font["dotaccentcomb"].contours[0]
    xs = [x for x, _ in corners(dot)]
    offset = font["i"].components[1].transformation[4]
    assert (min(xs) + max(xs)) / 2 + offset == pytest.approx((left + right) / 2, abs=0.01)


def test_r_is_a_stem_and_an_arm(lettered):
    font, metrics = lettered
    outline = polygons(font, font["r"])
    foot, head = runs(outline, y=1), runs(outline, y=metrics.xheight - 1)
    assert len(foot) == 1 and foot[0][1] - foot[0][0] == pytest.approx(metrics.stem, abs=1)
    assert head[0][0] == pytest.approx(foot[0][0])
    end, n_side = (max(x for x, _ in polygons(font, font[name])[0]) for name in "rn")
    low, high = runs(outline, x=end - 1)[0]
    assert n_side < end < n_side + max(metrics.stem / 2, 40)
    assert high < metrics.xheight and high - low == pytest.approx(metrics.stem, abs=1)


def test_one_hangs_its_flag_on_the_x_height(lettered):
    font, metrics = lettered
    assert max(level_edges(font, "one", metrics.xheight)) > metrics.stem


def test_three_has_a_flat_top(lettered):
    font, metrics = lettered
    top = max(y for outline in polygons(font, font["seven"]) for _, y in outline)
    assert max(level_edges(font, "three", top)) > 2 * metrics.stem


def test_four_is_open_at_the_top(lettered):
    font, metrics = lettered
    outline = polygons(font, font["four"])
    top = max(y for poly in outline for _, y in poly)
    (arm, stem), (bar,) = runs(outline, y=top - 1), runs(outline, y=metrics.cap / 3.5)
    assert arm[1] < stem[0]
    assert arm[1] - arm[0] == pytest.approx(stem[1] - stem[0])
    assert bar[0] == arm[0] and bar[1] > stem[1]
    assert bar[0] == pytest.approx(metrics.advance - bar[1])


def test_quotes_comma_and_exclamation_are_wedges(lettered):
    font, _ = lettered
    marks = ("quotesingle", "quotedbl", "exclam", "comma", "semicolon")
    strokes = [sides(contour) for name in marks for contour in font[name].contours]
    strokes = [(foot, head) for foot, head in strokes if foot != head]
    assert len(strokes) == 6
    for foot, head in strokes:
        assert foot == pytest.approx(0.5 * head)


def sides(contour) -> tuple[float, float]:
    """The lengths of a four-cornered contour's lower and upper sides."""
    low_left, low_right, high_left, high_right = sorted(corners(contour), key=lambda point: point[::-1])
    return low_right[0] - low_left[0], high_right[0] - high_left[0]


def ink_box(font, name: str) -> tuple[float, float, float, float]:
    """Left, bottom, right and top of a glyph's ink, components included."""
    xs, ys = zip(*(point for outline in polygons(font, font[name]) for point in outline))
    return min(xs), min(ys), max(xs), max(ys)


def test_marks_are_put_together_from_shared_parts(lettered):
    font, metrics = lettered
    upper_dot = max(font["colon"].contours, key=lambda contour: contour.points[0].y)
    assert list(map(corners, font["semicolon"].contours)) == [corners(upper_dot), corners(font["comma"].contours[0])]
    for opening, closing in (("quoteleft", "quoteright"), ("quotedblleft", "quotedblright")):
        left, bottom, right, top = ink_box(font, opening)
        closing_left, closing_bottom, closing_right, closing_top = ink_box(font, closing)
        assert (bottom, top) == pytest.approx((closing_bottom, closing_top))
        assert (left, right) == pytest.approx((metrics.advance - closing_right, metrics.advance - closing_left))


def test_rules_fill_the_cell(lettered):
    font, metrics = lettered
    for name in ("emdash", "underscore"):
        left, _, right, _ = ink_box(font, name)
        assert (left, right) == (0, metrics.advance)


def test_two_headed_arrow_keeps_to_its_cell(lettered):
    font, _ = lettered
    left, _, right, _ = ink_box(font, "leftRightArrow")
    one_headed_left, _, one_headed_right, _ = ink_box(font, "rightArrow")
    assert (left, right) == pytest.approx((one_headed_left, one_headed_right))


def test_q_tail_is_a_straight_bar_through_the_bowl(lettered):
    font, metrics = lettered
    q = font["Q"]
    assert [component.baseGlyph for component in q.components] == ["O"]
    (tail,) = q.contours
    a, b, c, d = corners(tail)
    assert math.degrees(math.atan2(b[1] - c[1], c[0] - b[0])) == pytest.approx(45)
    assert math.dist(a, b) == pytest.approx(letters.q_tail_weight(metrics.cap_stem))
    bowl = polygons(font, font["O"])
    assert runs(bowl, y=a[1])[0][1] < a[0] < runs(bowl, y=a[1])[-1][0]  # starts in the white of the counter
    assert metrics.descender < min(y for _, y in (a, b, c, d)) < 0
    assert max(x for x, _ in (a, b, c, d)) <= metrics.advance


def test_asterisk_is_raised_with_two_arms_level(lettered):
    font, metrics = lettered
    (star,) = font["asterisk"].contours
    points = corners(star)
    xs, ys = zip(*points)
    assert len(points) == 18
    assert max(ys) == pytest.approx(metrics.cap - metrics.overshoot)
    assert (min(xs) + max(xs)) / 2 == pytest.approx(config.CELL / 2)
    assert max(xs) - min(xs) > max(ys) - min(ys)


def test_descenders_reach_their_line(lettered):
    font, metrics = lettered

    def lowest(name: str) -> tuple[float, float]:
        pts = ((point.x, point.y) for contour in font[name].contours for point in contour.points)
        return min(pts, key=lambda p: p[1])

    assert metrics.descender == config.DESCENDER
    assert lowest("p")[1] == lowest("q")[1] == pytest.approx(config.DESCENDER)
    under, foot = lowest("g")
    assert foot == lowest("jdotless")[1] == pytest.approx(config.DESCENDER - metrics.overshoot)
    # ij's i-stem stays on the baseline while j descends.
    ij_mins = sorted(min(point.y for point in contour.points) for contour in font["ij"].contours)
    assert ij_mins[0] == pytest.approx(config.DESCENDER - metrics.overshoot)
    assert ij_mins[1] == pytest.approx(0)
    (low, high), *_ = runs(polygons(font, font["g"]), x=under)
    assert high - low == pytest.approx(metrics.bar, rel=0.15)
    (below,) = (anchor.y for anchor in font["g"].anchors if anchor.name == "bottom")
    assert below == pytest.approx(foot)


def test_y_is_two_straight_strokes_that_meet_above_the_baseline(lettered):
    font, metrics = lettered
    (outline,) = font["y"].contours
    assert all(point.type == "line" for point in outline.points)
    toe, heel, notch, crotch, *heads = sorted(corners(outline), key=lambda point: point[::-1])
    assert len(heads) == 4
    assert toe[1] == heel[1] == metrics.descender
    assert notch[1] > 0
    (ax, ay), (bx, by) = sorted(heads)[2], toe
    for x, y in (crotch, notch):
        assert (x - ax) * (by - ay) == pytest.approx((y - ay) * (bx - ax))


def test_u_is_a_bowl_without_a_spur(lettered):
    font, metrics = lettered
    outline = polygons(font, font["u"])
    left, _, right, _ = ink_box(font, "u")
    ((start, end),) = runs(outline, y=0)
    assert start + end == pytest.approx(left + right)
    for height in (metrics.xheight / 4, metrics.xheight / 2):
        (a, b), (c, d) = runs(outline, y=height)
        assert (a + d, b + c) == pytest.approx((left + right, left + right))


def test_g_stands_on_a_spur(lettered):
    font, metrics = lettered
    outline = polygons(font, font["G"])
    left, right = runs(outline, y=1)[-1]
    assert right - left == pytest.approx(metrics.cap_stem)
    assert level_edges(font, "G", 0) == [pytest.approx(metrics.cap_stem)]
    foot, head = runs(outline, x=(left + right) / 2)[0]
    bar_left, bar_right = runs(outline, y=head - 1)[-1]
    assert foot == 0 and bar_left < left and bar_right == pytest.approx(right)


def test_six_and_nine_have_no_inlet(lettered):
    font, _ = lettered
    assert [component.baseGlyph for component in font["nine"].components] == ["six"]
    left, _, right, _ = ink_box(font, "six")
    assert left + right == pytest.approx(config.CELL)
    ring, _ = font["six"].contours
    points = list(ring.points)
    # Bowl and stem part where the ring's curve stops and the stem's straight side begins.
    following = points[1:] + points[:1]
    at = next(
        i for i, (point, after) in enumerate(zip(points, following)) if (point.type, after.type) == ("curve", "line")
    )
    notch = points[at]
    bowl, stem = points[at - 1], points[(at + 1) % len(points)]
    spread = math.atan2(stem.y - notch.y, stem.x - notch.x) - math.atan2(bowl.y - notch.y, bowl.x - notch.x)
    assert math.degrees(spread) > 34
    xs = [point.x for point in points]
    # Measure just right of centre so Bold's stem doesn't merge into the vertical slice.
    slice_x = (min(xs) + max(xs)) / 2 + 40
    _, (under, top), *_ = runs(polygons(font, font["six"]), x=slice_x)
    assert top - notch.y < (top - under) / 3


TYPED_PAGE = (
    "April is older now and has both hands on her windowsill. "
    "“She mustn’t mince it” — 17th, 1955; Mütter, naïve, façade, Łódź, Þór. "
    "0123456789 ← → ↑ ↓ * & @ ? ! § † © ™ … – —"
)


@functools.cache
def _built_static(style: config.Style) -> TTFont:
    font, kept, metrics = build.draw(style)
    build.name(font, style, metrics)
    return build.compile_ttf(font, kept)


@pytest.fixture(scope="module", params=config.STYLES, ids=lambda style: style.filename)
def built(request) -> tuple[config.Style, TTFont]:
    style = request.param
    return style, _built_static(style)


def test_one_cell_per_character(built):
    _, ttf = built
    advances = {advance for advance, _ in ttf["hmtx"].metrics.values()}
    assert advances <= {0, config.CELL}
    assert ttf["OS/2"].xAvgCharWidth == config.CELL
    assert ttf["post"].isFixedPitch


def test_sits_on_the_grid(built):
    style, ttf = built
    hhea, os2 = ttf["hhea"], ttf["OS/2"]
    assert ttf["head"].unitsPerEm == 1000
    assert os2.sxHeight == config.X_HEIGHT
    assert ttf["glyf"]["x"].yMax == config.X_HEIGHT
    assert ttf["glyf"]["x"].yMin == 0
    assert (hhea.ascent, hhea.descent, hhea.lineGap) == (config.LINE_ASCENDER, config.LINE_DESCENDER, 0)
    assert (os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap) == (config.LINE_ASCENDER, config.LINE_DESCENDER, 0)
    assert os2.fsSelection & (1 << 7)
    if not style.italic:
        cmap = ttf.getBestCmap()
        box_names = {cmap[c] for c in range(0x2500, 0x2580) if c in cmap}
        glyf = ttf["glyf"]
        for name in ttf.getGlyphOrder():
            adv, _ = ttf["hmtx"][name]
            g = glyf[name]
            if adv and g.numberOfContours and name not in box_names:
                assert 0 <= g.xMin and g.xMax <= config.CELL, (name, g.xMin, g.xMax)


def test_windows_clips_no_glyph(built):
    _, ttf = built
    glyf = ttf["glyf"]
    cmap = ttf.getBestCmap()
    grid_names = {cmap[c] for c in (*range(0x2500, 0x25A0), 0x25E2, 0x25E3, 0x25E4, 0x25E5) if c in cmap}
    drawn = [glyf[name] for name in ttf.getGlyphOrder() if glyf[name].numberOfContours]
    assert max(glyph.yMax for glyph in drawn) <= ttf["OS/2"].usWinAscent == config.LINE_ASCENDER
    assert min(glyph.yMin for glyph in drawn) >= -ttf["OS/2"].usWinDescent == config.LINE_DESCENDER
    text_drawn = [
        glyf[name] for name in ttf.getGlyphOrder() if name not in grid_names and glyf[name].numberOfContours
    ]
    assert max(glyph.yMax for glyph in text_drawn) < config.LINE_ASCENDER
    assert min(glyph.yMin for glyph in text_drawn) > config.LINE_DESCENDER


def test_no_point_sits_on_its_neighbour(built):
    _, ttf = built
    glyf = ttf["glyf"]
    for name in ttf.getGlyphOrder():
        glyph = glyf[name]
        if glyph.numberOfContours <= 0:
            continue
        coords, end_pts, flags = glyph.getCoordinates(glyf)
        start = 0
        for end in end_pts:
            pts = [(coords[i][0], coords[i][1], bool(flags[i] & 1)) for i in range(start, end + 1)]
            start = end + 1
            assert all((a[0], a[1]) != (b[0], b[1]) for a, b in zip(pts, pts[1:] + pts[:1])), name
            # Verify quadratic curve extrema are on-curve (including sheared Italics).
            expanded = []
            for idx, cur in enumerate(pts):
                nxt = pts[(idx + 1) % len(pts)]
                expanded.append(cur)
                if not cur[2] and not nxt[2]:
                    expanded.append(((cur[0] + nxt[0]) / 2, (cur[1] + nxt[1]) / 2, True))
            first_on = next((i for i, p in enumerate(expanded) if p[2]), None)
            if first_on is None:
                continue
            expanded = expanded[first_on:] + expanded[:first_on]
            i, m = 0, len(expanded)
            while i < m:
                p0, p1 = expanded[i], expanded[(i + 1) % m]
                if p1[2]:
                    i += 1
                else:
                    p2 = expanded[(i + 2) % m]
                    x0, y0, x1, y1 = calcQuadraticBounds(p0[:2], p1[:2], p2[:2])
                    miss = max(
                        min(p0[0], p2[0]) - x0,
                        x1 - max(p0[0], p2[0]),
                        min(p0[1], p2[1]) - y0,
                        y1 - max(p0[1], p2[1]),
                    )
                    assert miss <= 1.5, f"{name}: extrema miss {miss:.1f}u"
                    i += 2


def test_builds_the_same_twice(built):
    style, ttf = built
    font, kept, metrics = build.draw(style)
    build.name(font, style, metrics)
    again = build.compile_ttf(font, kept)
    files = [io.BytesIO(), io.BytesIO()]
    ttf.save(files[0])
    again.save(files[1])
    assert files[0].getvalue() == files[1].getvalue()


def test_types_a_page(built):
    _, ttf = built
    cmap = ttf.getBestCmap()
    missing = {character for character in TYPED_PAGE if not character.isspace() and ord(character) not in cmap}
    assert not missing


def test_has_every_character_it_promises(built):
    """Everything in the kept ranges that Paper Mono draws at one cell is in the font."""
    _, ttf = built
    cmap = ttf.getBestCmap()
    source_font = build.paper_mono(86)
    cell = source_font["n"].width
    promised = {
        code
        for glyph in source_font
        for code in glyph.unicodes
        if keeps_codepoint(code) and glyph.width in (0, cell)
    }
    assert not {chr(code) for code in promised - set(cmap)}
    assert not {chr(code) for code in range(0x21, 0x7F) if code not in cmap}
    assert 0x2010 in cmap and 0x00B2 not in cmap and 0x00AD not in cmap
    assert not ({0x0335, 0x0336, 0x0337, 0x0338} & set(cmap))  # internal bar/slash overlays stay unencoded
    assert {0x2713, 0x2715, 0x2717, 0x25B8, 0x25E6, 0x221E, 0x03C0, *KEYCAPS} <= set(cmap)


def test_no_code_apparatus(built):
    _, ttf = built
    names = ttf.getGlyphOrder()
    assert not [name for name in names if "liga" in name or name.endswith((".ss02", ".ss03", ".ss04", ".cv01"))]
    features = {record.FeatureTag for record in ttf["GSUB"].table.FeatureList.FeatureRecord}
    assert features == set(FEATURES)


def test_box_drawing_and_blocks_tile_the_cell(built):
    _, ttf = built
    cmap = ttf.getBestCmap()
    glyf = ttf["glyf"]
    top, bot = config.LINE_ASCENDER, config.LINE_DESCENDER
    assert all(code in cmap for code in range(0x2500, 0x25A0))
    for code in range(0x2500, 0x2580):
        glyph = glyf[cmap[code]]
        if glyph.numberOfContours > 0:
            assert -16 <= glyph.xMin and glyph.xMax <= config.CELL + 16
            assert bot <= glyph.yMin and glyph.yMax <= top
    for code in range(0x2580, 0x25A0):
        glyph = glyf[cmap[code]]
        if glyph.numberOfContours > 0:
            assert 0 <= glyph.xMin and glyph.xMax <= config.CELL
            assert bot <= glyph.yMin and glyph.yMax <= top
    horiz, vert = glyf[cmap[0x2500]], glyf[cmap[0x2502]]
    assert (horiz.xMin, horiz.xMax) == (-16, config.CELL + 16)
    assert (vert.yMin, vert.yMax) == (bot, top)
    assert abs((horiz.yMax - horiz.yMin) - (vert.xMax - vert.xMin)) <= 1
    assert (horiz.yMin + horiz.yMax) / 2 == pytest.approx(CELL_MID_Y, abs=0.5)
    for code in (0x2571, 0x2572, 0x2573):
        d = glyf[cmap[code]]
        assert (d.xMin, d.yMin, d.xMax, d.yMax) == (0, bot, config.CELL, top)
    for code, count in ((0x254E, 2), (0x2506, 3), (0x250A, 4)):
        g = glyf[cmap[code]]
        assert g.numberOfContours == count
        period = CELL_HEIGHT / count
        expected_gap = 0.4 * period
        assert g.yMin - bot == pytest.approx(expected_gap / 2, abs=1)
        assert top - g.yMax == pytest.approx(expected_gap / 2, abs=1)
    full = glyf[cmap[0x2588]]
    assert (full.xMin, full.yMin, full.xMax, full.yMax) == (0, bot, config.CELL, top)
    assert glyf[cmap[0x2591]].numberOfContours == 32
    assert glyf[cmap[0x2592]].numberOfContours == 64
    # 0x2593 merges its 11 border cutouts into the outer contour (33 - 11 = 22).
    assert glyf[cmap[0x2593]].numberOfContours == 22


def test_shapes_opentype_features(built):
    _, ttf = built
    harfbuzz: Any = hb
    font = _hb_font(ttf)
    order = ttf.getGlyphOrder()

    def shape(
        text: str, language: str | None = None, features: dict[str, bool] | None = None
    ) -> tuple[list[str], list[int]]:
        buf = harfbuzz.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        if language:
            buf.language = language
        harfbuzz.shape(font, buf, features or {})
        return [order[info.codepoint] for info in buf.glyph_infos], [p.x_advance for p in buf.glyph_positions]

    assert shape("i\u030a")[0][0] == shape("\u0131")[0][0]  # ccmp: dotless i before combining mark
    assert shape("\u015e", language="ro")[0] == shape("\u0218")[0]  # locl Romanian S-cedilla -> S-comma
    assert shape("l\u00b7l", language="ca")[1] == [config.CELL] * 3  # Catalan l·l stays 3 cells
    assert shape("L\u00b7L", language="ca")[1] == [config.CELL] * 3
    assert shape("0")[0] == ["zero"]
    assert shape("0", features={"zero": True})[0] == ["zero.zero"]
    assert ttf["glyf"]["zero.zero"].numberOfContours == 3


def test_smart_kerning(built):
    _, ttf = built
    harfbuzz: Any = hb
    font = _hb_font(ttf)

    def offsets(text: str, features: dict[str, bool] | None = None) -> tuple[list[int], list[int]]:
        buf = harfbuzz.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        harfbuzz.shape(font, buf, features or {})
        return [p.x_offset for p in buf.glyph_positions], [p.x_advance for p in buf.glyph_positions]

    assert offsets("moi") == ([0, 44, 0], [600, 600, 600])
    assert offsets("iom") == ([0, -44, 0], [600, 600, 600])
    assert offsets("ioH") == ([0, -30, 0], [600, 600, 600])
    assert offsets("moH") == ([0, 18, 0], [600, 600, 600])
    assert offsets("moi", {"calt": False}) == ([0, 0, 0], [600, 600, 600])
    assert offsets("mo om")[0] == [0, 30, 0, -30, 0]
    assert offsets("mo\u2014om")[0] == [0, 30, 0, -30, 0]
    assert offsets("\u00abom\u00bb")[0] == [0, -30, 0, 0]
    assert offsets(" Ve ")[0] == [0, 0, -18, 0]
    assert offsets(" Ke ")[0] == [0, 0, -18, 0]
    assert offsets("\u013ead")[0] == [0, 0, 0]
    assert offsets("mom")[0] == [0, 0, 0]
    assert offsets("ioi")[0] == [0, 0, 0]
    assert offsets("momo")[0] == [0, 0, 0, 0]
    assert offsets("moms")[0] == [0, 0, 12, 0]
    assert offsets("commit")[0] == [0, -30, -18, 24, 24, 0]
    assert offsets("mQ_")[0] == [0, 0, 0]
    assert offsets("_gm")[0] == [0, 0, 0]
    assert offsets("m\u00c6i")[0] == [0, 0, 0]
    assert offsets("m\u010fi")[0] == [0, 0, 0]
    assert offsets("mAAm")[0] == [0, 18, -18, 0]
    assert offsets("mQAm")[0] == [0, 18, -12, 0]
    assert offsets("0om")[0] == [0, -18, 0]
    assert offsets("naïve")[0] == [0, 18, 12, -12, 0]
    mark_offsets, mark_advances = offsets("mi\u030ao")
    assert mark_advances == [600, 600, 0, 600]
    assert mark_offsets[1] == 18
    assert mark_offsets[3] == 0


def test_smart_kerning_has_no_collisions(built):
    """Worst-case simultaneous closing shifts (`mXYm`) across all encoded letters keep clearance."""
    _, ttf = built
    harfbuzz: Any = hb
    hb_font = _hb_font(ttf)
    glyph_set = ttf.getGlyphSet()
    cmap = ttf.getBestCmap()

    def mid_offset(text: str) -> int:
        buf = harfbuzz.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        harfbuzz.shape(hb_font, buf, {})
        return buf.glyph_positions[1].x_offset

    class _FlatPen(BasePen):
        def __init__(self, gs):
            super().__init__(gs)
            self.segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
            self.cur: tuple[float, float] = (0.0, 0.0)
            self.start: tuple[float, float] = (0.0, 0.0)

        def _moveTo(self, pt):
            self.cur = self.start = pt

        def _lineTo(self, pt):
            self.segs.append((self.cur, pt))
            self.cur = pt

        def _qCurveToOne(self, pt1, pt2):
            p0 = self.cur
            for i in range(1, 9):
                t = i / 8
                u = 1 - t
                q = (
                    u * u * p0[0] + 2 * u * t * pt1[0] + t * t * pt2[0],
                    u * u * p0[1] + 2 * u * t * pt1[1] + t * t * pt2[1],
                )
                self._lineTo(q)

        def _closePath(self):
            if self.cur != self.start:
                self.segs.append((self.cur, self.start))

    # Measure every encoded Unicode letter (excluding superscript ordinals / standalone modifier letters).
    letters_map = {
        chr(cp): name
        for cp, name in sorted(cmap.items())
        if unicodedata.category(chr(cp)).startswith("L") and cp not in (0x00AA, 0x00BA, 0x02C6, 0x02C7)
    }
    tier_from_o = {44: 0, 30: 1, 18: 2, 0: 3}
    probes = ("i", "o", "H", "m")
    left_tier: dict[str, int] = {}
    right_tier: dict[str, int] = {}
    rshift: dict[str, tuple[int, ...]] = {}
    lshift: dict[str, tuple[int, ...]] = {}
    bboxes: dict[str, tuple[float, float]] = {}
    extents_cache: dict[str, dict[int, tuple[float, float]]] = {}
    glyf = ttf["glyf"]

    for ch, gname in letters_map.items():
        left_tier[ch] = tier_from_o[mid_offset("mo" + ch)]
        right_tier[ch] = tier_from_o[-mid_offset(ch + "om")]
        rshift[ch] = tuple(mid_offset("m" + ch + p) for p in probes)
        lshift[ch] = tuple(-mid_offset(p + ch + "m") for p in probes)
        g = glyf[gname]
        bboxes[ch] = (float(g.xMin), float(g.xMax)) if g.numberOfContours else (0.0, 0.0)

    ys = range(config.LINE_DESCENDER, config.LINE_ASCENDER, 4)

    def get_extents(ch: str) -> dict[int, tuple[float, float]]:
        if ch not in extents_cache:
            pen = _FlatPen(glyph_set)
            glyph_set[letters_map[ch]].draw(pen)
            band: dict[int, tuple[float, float]] = {}
            for y in ys:
                yy = y + 0.5
                xs = [
                    x0 + (yy - y0) * (x1 - x0) / (y1 - y0)
                    for (x0, y0), (x1, y1) in pen.segs
                    if (y0 <= yy < y1) or (y1 <= yy < y0)
                ]
                if xs:
                    band[y] = (min(xs), max(xs))
            extents_cache[ch] = band
        return extents_cache[ch]

    chars = list(letters_map)
    for a in chars:
        ra = right_tier[a]
        rs_a = rshift[a]
        x1_a = bboxes[a][1]
        for b in chars:
            closing = rs_a[left_tier[b]] + lshift[b][ra]
            if closing <= 0 or config.CELL - x1_a + bboxes[b][0] > closing:
                continue
            ea, eb = get_extents(a), get_extents(b)
            clearance = min(
                (
                    config.CELL - x1 + eb[y + dy][0]
                    for y, (_, x1) in ea.items()
                    for dy in (-12, -8, -4, 0, 4, 8, 12)
                    if y + dy in eb
                ),
                default=float(config.CELL),
            )
            assert clearance > closing, f"{a}{b}: clearance {clearance:.1f}u <= closing {closing}u"


def test_names_its_style(built):
    style, ttf = built
    name = ttf["name"]
    os2 = ttf["OS/2"]
    assert name.getBestFamilyName() == config.FAMILY
    assert name.getBestSubFamilyName() == style.name
    assert os2.usWeightClass == style.weight_class
    assert os2.achVendID == "KOZO"
    assert os2.fsSelection & (1 << 8)  # WWS
    assert os2.panose.bProportion == 9
    assert os2.panose.bWeight == style.panose_weight
    assert ttf["post"].underlineThickness >= 30
    expected_mac = (1 if "bold" in style.style_map_style else 0) | (2 if style.italic else 0)
    assert ttf["head"].macStyle == expected_mac
    if style.italic:
        assert ttf["post"].italicAngle == pytest.approx(-config.ITALIC_ANGLE)
        assert os2.fsSelection & (1 << 0)  # ITALIC
        assert ttf["hhea"].caretSlopeRun > 0
    else:
        assert ttf["post"].italicAngle == 0
        assert not (os2.fsSelection & (1 << 0))
        assert ttf["hhea"].caretSlopeRun == 0
    assert "SIL Open Font License" in name.getDebugName(13)
    assert all(holder in name.getDebugName(0) for holder in ("Kozo", "Paper Design", "Vercel"))
    assert name.getDebugName(9).endswith(f", {config.DESIGNER}")


def _radial_thickness(polys, cx: float, cy: float, angle_deg: float) -> float:
    rad = math.radians(angle_deg)
    dx, dy = math.cos(rad), math.sin(rad)
    hits = []
    for poly in polys:
        for a, b in zip(poly, poly[1:] + poly[:1]):
            sx, sy = b[0] - a[0], b[1] - a[1]
            denom = dx * sy - dy * sx
            if abs(denom) < 1e-9:
                continue
            rx, ry = a[0] - cx, a[1] - cy
            t = (rx * sy - ry * sx) / denom
            u = (rx * dy - ry * dx) / denom
            if t > 0 and 0 <= u <= 1:
                hits.append(t)
    hits.sort()
    return hits[1] - hits[0]


def test_italic_slant_and_rules(slanted):
    style, font, metrics = slanted
    low_x = runs(polygons(font, font["H"]), y=100)[0][0]
    high_x = runs(polygons(font, font["H"]), y=metrics.cap - 100)[0][0]
    angle = math.degrees(math.atan2(high_x - low_x, metrics.cap - 200))
    assert angle == pytest.approx(config.ITALIC_ANGLE, abs=0.15)

    # Rounds are un-leaned below full shear and keep balanced bowl walls.
    o_pts = [(p.x, p.y) for p in font["o"].contours[0].points if p.type]
    top_o, bot_o = max(o_pts, key=lambda p: p[1]), min(o_pts, key=lambda p: p[1])
    o_lean = math.degrees(math.atan2(top_o[0] - bot_o[0], top_o[1] - bot_o[1]))
    assert 4.5 < o_lean < 8.0
    o_polys = polygons(font, font["o"], steps=32)
    xs = [x for p in o_polys for x, _ in p]
    ys = [y for p in o_polys for _, y in p]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    ne = _radial_thickness(o_polys, cx, cy, 45)
    sw = _radial_thickness(o_polys, cx, cy, 225)
    nw = _radial_thickness(o_polys, cx, cy, 135)
    se = _radial_thickness(o_polys, cx, cy, 315)
    assert 0.94 <= (ne + sw) / (nw + se) <= 1.06

    # Pre-slanted wedge quotes keep their upright lean instead of double-shearing.
    for qname in ("quoteleft", "quoteright", "comma"):
        pts = sorted(polygons(font, font[qname])[0], key=lambda p: p[1])
        low_mid = ((pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2)
        hi_mid = ((pts[2][0] + pts[3][0]) / 2, (pts[2][1] + pts[3][1]) / 2)
        assert 9.0 < math.degrees(math.atan2(hi_mid[0] - low_mid[0], hi_mid[1] - low_mid[1])) < 15.0

    # Straight diagonals keep balanced perpendicular weight under shear.
    v_polys = polygons(font, font["v"], steps=16)
    (la, lb), (ra, rb) = runs(v_polys, y=300)
    (lla, llb), (rla, rlb) = runs(v_polys, y=290)
    (lha, lhb), (rha, rhb) = runs(v_polys, y=310)
    l_perp = (lb - la) / math.hypot(1.0, ((lha + lhb) - (lla + llb)) / 40.0)
    r_perp = (rb - ra) / math.hypot(1.0, ((rha + rhb) - (rla + rlb)) / 40.0)
    assert abs(l_perp - r_perp) < 2.0

    # Flipped-component glyphs like ')' stay mirror-symmetric with '(' in Italic.
    lp, rp = polygons(font, font["parenleft"], steps=24), polygons(font, font["parenright"], steps=24)
    l_low = runs(lp, y=150)[0]
    r_high = runs(rp, y=549)[0]
    assert (l_low[1] - l_low[0]) == pytest.approx(r_high[1] - r_high[0], abs=1.0)

    upright_style = next(s for s in UPRIGHTS if s.weight_class == style.weight_class)
    upright_font, _ = _lettered(upright_style)
    upright_names = (
        "upArrow", "rightArrow", ".notdef", "boxLightVertical", "boxLightHorizontal", "fullBlock",
        "blackCircle", "lowerRightTriangle", "checkMark", "ballotX", "propellor", "optionKey",
        "control", "deleteLeftKey", "uni28FF",
    )
    for name in upright_names:
        assert polygons(font, font[name]) == polygons(upright_font, upright_font[name])
    for rule in ("emdash", "underscore"):
        left, _, right, _ = ink_box(font, rule)
        assert (left, right) == (0, metrics.advance)


def test_geometric_shapes_and_diagonals(lettered):
    font, metrics = lettered
    by_code = {code: glyph for glyph in font for code in glyph.unicodes}
    solids = (0x25A0, 0x25AA, 0x25B2, 0x25B4, 0x25B6, 0x25B8, 0x25BC, 0x25BE, 0x25C0, 0x25C2, 0x25C6, 0x25CF)
    hollows = (0x25A1, 0x25AB, 0x25B3, 0x25B5, 0x25B7, 0x25B9, 0x25BD, 0x25BF, 0x25C1, 0x25C3, 0x25C7, 0x25CB)
    diagonals = (0x25E2, 0x25E3, 0x25E4, 0x25E5)
    for code in solids:
        g = by_code[code]
        assert len(g.contours) == 1
        left, bottom, right, top = ink_box(font, g.name)
        assert (left + right) / 2 == pytest.approx(metrics.advance / 2)
        assert (bottom + top) / 2 == pytest.approx(CELL_MID_Y)
    for code in hollows:
        g = by_code[code]
        assert len(g.contours) == 2
        left, bottom, right, top = ink_box(font, g.name)
        assert (left + right) / 2 == pytest.approx(metrics.advance / 2)
        assert (bottom + top) / 2 == pytest.approx(CELL_MID_Y)
    for code in diagonals:
        g = by_code[code]
        assert len(g.contours) == 1
        assert ink_box(font, g.name) == pytest.approx(
            (0.0, config.LINE_DESCENDER, metrics.advance, config.LINE_ASCENDER)
        )
    for code in (0x2713, 0x2715, 0x2717):
        left, bottom, right, top = ink_box(font, by_code[code].name)
        assert 0 < left < right < metrics.advance
        assert config.LINE_DESCENDER < bottom < top < config.LINE_ASCENDER


def test_braille_patterns_tile_full_cell(lettered):
    font, metrics = lettered
    by_code = {code: glyph for glyph in font for code in glyph.unicodes}
    p_left, _, p_right, _ = ink_box(font, "period")
    dot_side = p_right - p_left
    for mask in range(256):
        g = by_code[0x2800 + mask]
        assert len(g.contours) == mask.bit_count()
    full = by_code[0x28FF]
    centres = sorted(
        (
            round((min(p.x for p in c.points) + max(p.x for p in c.points)) / 2, 1),
            round((min(p.y for p in c.points) + max(p.y for p in c.points)) / 2, 1),
        )
        for c in full.contours
    )
    row_ys = tuple(config.LINE_ASCENDER - (row + 0.5) * CELL_HEIGHT / 4.0 for row in range(4))
    expected = sorted((x, y) for x in (metrics.advance / 4.0, 3.0 * metrics.advance / 4.0) for y in row_ys)
    assert centres == expected
    for c in full.contours:
        xs = [p.x for p in c.points]
        ys = [p.y for p in c.points]
        assert max(xs) - min(xs) == pytest.approx(dot_side)
        assert max(ys) - min(ys) == pytest.approx(dot_side)


class _FlatPolyPen(BasePen):
    def __init__(self, glyph_set, steps: int = 8):
        super().__init__(glyph_set)
        self.steps = steps
        self.polys: list[list[tuple[float, float]]] = []
        self.cur: list[tuple[float, float]] = []

    def _moveTo(self, pt):
        self.cur = [pt]

    def _lineTo(self, pt):
        self.cur.append(pt)

    def _qCurveToOne(self, pt1, pt2):
        p0 = self.cur[-1]
        for i in range(1, self.steps + 1):
            t = i / self.steps
            u = 1 - t
            self.cur.append((
                u * u * p0[0] + 2 * u * t * pt1[0] + t * t * pt2[0],
                u * u * p0[1] + 2 * u * t * pt1[1] + t * t * pt2[1],
            ))

    def _closePath(self):
        if len(self.cur) >= 3:
            self.polys.append(self.cur)
        self.cur = []


def _ttf_ink_diff(ttf_a: TTFont, name_a: str, ttf_b: TTFont, name_b: str) -> float:
    """Exact 2D symmetric-difference ink fraction between two TrueType glyphs."""
    pen_a, pen_b = _FlatPolyPen(ttf_a.getGlyphSet()), _FlatPolyPen(ttf_b.getGlyphSet())
    ttf_a.getGlyphSet()[name_a].draw(pen_a)
    ttf_b.getGlyphSet()[name_b].draw(pen_b)
    if not pen_a.polys and not pen_b.polys:
        return 0.0

    def to_contours(polys: list[list[tuple[float, float]]]) -> list[Contour]:
        return [Contour(points=[UfoPoint(x, y, "line") for x, y in poly]) for poly in polys]

    def area(glyph: Glyph) -> float:
        return sum(
            sum(a.x * b.y - b.x * a.y for a, b in zip(c.points, c.points[1:] + c.points[:1])) / 2.0
            for c in glyph.contours
        )

    ca, cb = to_contours(pen_a.polys), to_contours(pen_b.polys)
    merged, diff = Glyph(), Glyph()
    union(ca + cb, merged.getPointPen())
    xor(ca, cb, diff.getPointPen())
    total = area(merged)
    return area(diff) / total if total > 1e-6 else 0.0


@pytest.fixture(scope="module")
def variable_font() -> Any:
    return build.compile_variable_ttf()


def test_variable_axes_tables_and_flags(variable_font):
    axes = [(a.axisTag, a.minValue, a.defaultValue, a.maxValue) for a in variable_font["fvar"].axes]
    assert axes == [("wght", 100.0, 400.0, 700.0), ("slnt", -config.ITALIC_ANGLE, 0.0, 0.0)]
    name = variable_font["name"]
    assert name.getDebugName(25) == config.FAMILY
    instances = [(name.getDebugName(i.subfamilyNameID), i.coordinates) for i in variable_font["fvar"].instances]
    expected_instances = [
        (s.name, {"wght": float(s.weight_class), "slnt": -config.ITALIC_ANGLE if s.italic else 0.0})
        for s in config.STYLES
    ]
    assert instances == expected_instances

    stat_values = [
        (av.Format, av.AxisIndex, av.Value, getattr(av, "LinkedValue", None), av.Flags)
        for av in variable_font["STAT"].table.AxisValueArray.AxisValue
    ]
    assert (3, 0, 400.0, 700.0, 2) in stat_values  # Regular elidable, linked -> Bold
    assert (3, 1, 0.0, -config.ITALIC_ANGLE, 2) in stat_values  # Upright elidable, linked -> Italic

    # Caret slope interpolates linearly across intermediate slant values.
    for slnt in (0.0, -1.0, -5.0, -10.0):
        inst = instantiateVariableFont(variable_font, {"wght": 400.0, "slnt": slnt})
        rise, run = inst["hhea"].caretSlopeRise, inst["hhea"].caretSlopeRun
        assert math.degrees(math.atan2(run, rise)) == pytest.approx(-slnt, abs=0.15)

    assert variable_font["post"].isFixedPitch
    assert variable_font["OS/2"].xAvgCharWidth == config.CELL
    assert variable_font["OS/2"].usWinAscent == config.LINE_ASCENDER
    assert variable_font["OS/2"].usWinDescent == -config.LINE_DESCENDER
    assert not ({0x0335, 0x0336, 0x0337, 0x0338} & set(variable_font.getBestCmap()))

    # Only genuinely overlapping glyphs carry OVERLAP_SIMPLE / OVERLAP_COMPOUND.
    glyf = variable_font["glyf"]
    cmap = variable_font.getBestCmap()
    for gname in ("H", "four", "e", cmap[0x2593]):
        assert glyf[gname].flags[0] & flagOverlapSimple, gname
    for gname in ("Hbar", "Lslash"):
        assert glyf[gname].isComposite() and (glyf[gname].components[0].flags & OVERLAP_COMPOUND), gname
    for gname in ("o", "i", "equal", "zero", cmap[0x28FF]):
        gl = glyf[gname]
        if gl.numberOfContours > 0 and gl.flags:
            assert not (gl.flags[0] & flagOverlapSimple), gname
        if gl.isComposite():
            assert not (gl.components[0].flags & OVERLAP_COMPOUND), gname

    # Reproducible byte-for-byte.
    again = build.compile_variable_ttf()
    b1, b2 = io.BytesIO(), io.BytesIO()
    variable_font.save(b1)
    again.save(b2)
    assert b1.getvalue() == b2.getvalue()


def test_variable_shaping_and_mark_variation(variable_font):
    assert getattr(variable_font["GDEF"].table, "VarStore", None) is not None
    gpos_feats = {r.FeatureTag for r in variable_font["GPOS"].table.FeatureList.FeatureRecord}
    assert {"calt", "mark", "mkmk"} <= gpos_feats

    harfbuzz: Any = hb

    def shape_font(
        ttf: TTFont, text: str, variations: dict[str, float] | None = None, features: dict[str, bool] | None = None
    ):
        hf = _hb_font(ttf)
        if variations:
            hf.set_variations(variations)
        buf = harfbuzz.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        harfbuzz.shape(hf, buf, features or {})
        order = ttf.getGlyphOrder()
        return [
            (order[i.codepoint], p.x_offset, p.y_offset, p.x_advance)
            for i, p in zip(buf.glyph_infos, buf.glyph_positions)
        ]

    # Smart kerning and slashed zero work at arbitrary variable coordinates.
    assert [p[1] for p in shape_font(variable_font, "moi", {"wght": 450, "slnt": -6})] == [0, 44, 0]
    assert [p[3] for p in shape_font(variable_font, "moi", {"wght": 450, "slnt": -6})] == [600, 600, 600]
    assert [p[0] for p in shape_font(variable_font, "0", {"wght": 600, "slnt": -5}, {"zero": True})] == ["zero.zero"]

    # Variable mark/mkmk anchors match static Regular at slnt=0, interpolate at slnt=-5, and match Italic at slnt=-10.
    styles = {s.name: s for s in config.STYLES}
    static_reg = _built_static(styles["Regular"])
    static_ita = _built_static(styles["Italic"])
    for text in ("a\u0302\u0301", "H\u0301", "i\u030a"):
        pos_reg = shape_font(static_reg, text)
        pos_ita = shape_font(static_ita, text)
        pos_v0 = shape_font(variable_font, text, {"wght": 400, "slnt": 0})
        pos_v5 = shape_font(variable_font, text, {"wght": 400, "slnt": -5})
        pos_v10 = shape_font(variable_font, text, {"wght": 400, "slnt": -10})
        assert pos_v0 == pos_reg
        assert pos_v10 == pos_ita
        if pos_reg[-1][1] != pos_ita[-1][1]:
            lo, hi = sorted((pos_reg[-1][1], pos_ita[-1][1]))
            assert lo < pos_v5[-1][1] < hi


def test_variable_parity_at_all_ten_stops(variable_font):
    for style in config.STYLES:
        static: Any = _built_static(style)
        loc = {"wght": float(style.weight_class), "slnt": -config.ITALIC_ANGLE if style.italic else 0.0}
        inst: Any = instantiateVariableFont(variable_font, loc)
        cmap_s, cmap_v = static.getBestCmap(), inst.getBestCmap()
        assert cmap_s is not None and cmap_v is not None
        assert set(cmap_s) == set(cmap_v)
        assert {adv for adv, _ in inst["hmtx"].metrics.values()} <= {0, config.CELL}
        for cp, gname in cmap_s.items():
            if cp == 0x20:
                continue
            diff = _ttf_ink_diff(static, gname, inst, cmap_v[cp])
            assert diff < 0.025, f"{style.name} {gname} (U+{cp:04X}): ink diff {diff:.2%}"


def test_variable_midpoint_oracle(variable_font):
    def build_oracle(paper_w: float, level_w: float, box_w: float, keycap_w: float, slant_deg: float) -> Any:
        style = config.Style("Oracle", 500, paper_w, level_w, box_w, keycap_w, italic=False)
        font, kept, metrics = build.letter(style, variable=True)
        if slant_deg:
            italic.slant(font, metrics, kept, angle_deg=slant_deg, add_extrema=False)
        for gname in kept:
            gl = font[gname]
            if gl.components and (len(gl.contours) or not all(map(build.is_translation, gl.components))):
                build.decompose(font, gl)
        build.name(font, style, metrics)
        return build.compile_ttf(font, kept)

    oracles = (
        ({"wght": 200.0, "slnt": 0.0}, (57.0, 50.0, 54.0, 70.0, 0.0)),
        ({"wght": 600.0, "slnt": 0.0}, (114.5, 101.5, 95.0, 115.0, 0.0)),
        ({"wght": 400.0, "slnt": -5.0}, (84.0, 76.0, 78.0, 100.0, 5.0)),
        ({"wght": 600.0, "slnt": -5.0}, (114.5, 101.5, 95.0, 115.0, 5.0)),
    )
    for loc, params in oracles:
        oracle = build_oracle(*params)
        inst: Any = instantiateVariableFont(variable_font, loc)
        cmap_o, cmap_v = oracle.getBestCmap(), inst.getBestCmap()
        assert cmap_o is not None and cmap_v is not None
        for cp, gname in cmap_o.items():
            if cp == 0x20:
                continue
            diff = _ttf_ink_diff(oracle, gname, inst, cmap_v[cp])
            assert diff < 0.04, f"{loc} {gname} (U+{cp:04X}): ink diff {diff:.2%}"
