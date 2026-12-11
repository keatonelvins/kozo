"""Marks, terminal grid, geometric shapes, and Braille."""
import math
from copy import deepcopy

from ufoLib2.objects import Component, Contour, Font, Glyph

from . import charset, config
from .grid import Metrics
from .outline import Point, closed_path, crossing, decompose, polygons

TAPER = 0.5  # the width of a wedge at its foot, in widths at its head
WEDGED = ("quotesingle", "quotedbl", "exclam", "comma")
TURNED = {"quoteleft": "quoteright", "quotedblleft": "quotedblright"}

RULES = ("emdash", "underscore")

ARMS = 6
REACH = 0.31    # length of an asterisk's arm, centre to tip, in cap heights
SLENDER = 2.5   # an arm's length over the width of its tip
WAIST = 0.71    # the width an arm narrows to at the centre, of its tip


def wedges(font: Font, metrics: Metrics) -> None:
    """Quotes, comma and exclamation mark as wedges; the semicolon and the opening quotes made from them."""
    for name in WEDGED:
        glyph = font[name]
        glyph.contours[:] = [_wedge(contour) for contour in glyph.contours]

    upper_dot = max(font["colon"].contours, key=lambda contour: contour.points[0].y)
    font["semicolon"].contours[:] = [deepcopy(upper_dot), deepcopy(font["comma"].contours[0])]

    for opening, closing in TURNED.items():
        (raised,) = font[closing].components
        heights = [y for outline in polygons(font, font[raised.baseGlyph]) for _, y in outline]
        rise = raised.transformation[5]
        font[opening].components[:] = [
            Component(raised.baseGlyph, (-1, 0, 0, -1, metrics.advance, min(heights) + max(heights) + rise))
        ]


def _wedge(stroke: Contour) -> Contour:
    """A wedge with the stroke's ink and lean. A contour that is no stroke is left alone."""
    (left, foot), (right, _), (head_left, head), (head_right, _) = sorted(
        ((point.x, point.y) for point in stroke.points), key=lambda point: point[::-1]
    )
    if head - foot < 1.2 * max(right - left, head_right - head_left):
        return stroke
    wide = (right - left + head_right - head_left) / (1 + TAPER)
    narrow = TAPER * wide
    low, high = (left + right) / 2, (head_left + head_right) / 2
    return closed_path(
        (low - narrow / 2, foot),
        (low + narrow / 2, foot),
        (high + wide / 2, head),
        (high - wide / 2, head),
    )


def rules(font: Font, metrics: Metrics) -> None:
    """The em dash and the underscore fill the cell, so a row of them is one line."""
    for name in RULES:
        (rule,) = font[name].contours
        for point in rule.points:
            point.x = 0 if point.x < metrics.advance / 2 else metrics.advance


def arrows(font: Font, metrics: Metrics) -> None:
    """The two-headed arrow, its heads moved in to the width of the one-headed ones."""
    middle = metrics.advance / 2
    reach, allowed = (
        max(x for outline in polygons(font, font[name]) for x, _ in outline) - middle
        for name in ("leftRightArrow", "rightArrow")
    )
    for contour in font["leftRightArrow"].contours:
        for point in contour.points:
            point.x += reach - allowed if point.x < middle else allowed - reach


KEYCAP_SCALE = 0.763  # fits Paper Mono's 758u keycap symbols into Kozo's 600u cell after x-height scaling


def keycaps(font: Font, metrics: Metrics) -> None:
    """Scale Paper Mono's wider keyboard symbols uniformly into Kozo's 600-unit cell around each glyph's middle."""
    by_code = _by_code(font)
    for code in charset.KEYCAPS:
        glyph = by_code[code]
        polys = polygons(font, glyph)
        xs = [x for poly in polys for x, _ in poly]
        ys = [y for poly in polys for _, y in poly]
        mid_x, mid_y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        for contour in glyph.contours:
            for point in contour.points:
                point.x = metrics.advance / 2 + (point.x - mid_x) * KEYCAP_SCALE
                point.y = mid_y + (point.y - mid_y) * KEYCAP_SCALE


def asterisk(font: Font, metrics: Metrics) -> None:
    """Six arms, two of them level, hanging under the cap height."""
    glyph = font["asterisk"]
    step = math.tau / ARMS
    reach = REACH * metrics.cap
    # About a stem wide at Regular; a heavier weight adds only half of what its stem gains.
    tip = (reach / SLENDER + metrics.stem) / 2
    # Neighbouring sides cross on the line halfway between two arms.
    taper = (1 - WAIST) * tip / 2 / reach
    notch = WAIST * tip / 2 / (math.sin(step / 2) - taper * math.cos(step / 2))

    def at(radius: float, angle: float, side: float = 0) -> Point:
        """The point `radius` out from the centre along `angle`, then `side` to the left."""
        cos, sin = math.cos(angle), math.sin(angle)
        return radius * cos - side * sin, radius * sin + side * cos

    star: list[Point] = []
    for arm in range(ARMS):
        angle = arm * step
        star += [at(reach, angle, -tip / 2), at(reach, angle, tip / 2), at(notch, angle + step / 2)]

    # Centred in the cell, its top corners one overshoot short of the cap height.
    dx = metrics.advance / 2
    dy = metrics.cap - metrics.overshoot - max(y for _, y in star)
    glyph.clearContours()
    glyph.contours.append(closed_path(*((x + dx, y + dy) for x, y in star)))


BOX_H_BLEED = 16.0  # horizontal bleed past 0..CELL so fractional sizes (e.g. 13px) show no vertical seams
VERTICAL_DASHES = {
    0x254E: (2, False), 0x254F: (2, True),
    0x2506: (3, False), 0x2507: (3, True),
    0x250A: (4, False), 0x250B: (4, True),
}
DIAGONAL_BOX = (0x2571, 0x2572, 0x2573)
SHADES = (0x2591, 0x2592, 0x2593)


def _clip_polygon_to_box(poly: list[Point], x0: float, y0: float, x1: float, y1: float) -> list[Point]:
    """Clip a CCW polygon against axis-aligned box [x0, x1] x [y0, y1] (Sutherland-Hodgman)."""
    edges = (
        (lambda p: p[0] >= x0, lambda a, b: (x0, a[1] + (b[1] - a[1]) * (x0 - a[0]) / (b[0] - a[0]))),
        (lambda p: p[0] <= x1, lambda a, b: (x1, a[1] + (b[1] - a[1]) * (x1 - a[0]) / (b[0] - a[0]))),
        (lambda p: p[1] >= y0, lambda a, b: (a[0] + (b[0] - a[0]) * (y0 - a[1]) / (b[1] - a[1]), y0)),
        (lambda p: p[1] <= y1, lambda a, b: (a[0] + (b[0] - a[0]) * (y1 - a[1]) / (b[1] - a[1]), y1)),
    )
    out = poly
    for inside, intersect in edges:
        if not out:
            return []
        nxt: list[Point] = []
        prev = out[-1]
        prev_in = inside(prev)
        for cur in out:
            cur_in = inside(cur)
            if cur_in:
                if not prev_in:
                    nxt.append(intersect(prev, cur))
                nxt.append(cur)
            elif prev_in:
                nxt.append(intersect(prev, cur))
            prev, prev_in = cur, cur_in
        out = nxt
    return out


def _diagonal_contour(a: Point, b: Point, width: float, x0: float, y0: float, x1: float, y1: float) -> Contour:
    """A diagonal stroke of perpendicular `width` whose centerline connects `a` and `b`, clipped to the cell."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    # Extend ends before clipping so corners fill cleanly.
    ux, uy = dx / length, dy / length
    nx, ny = uy * (width / 2), -ux * (width / 2)
    ext = 2.0 * width
    p0 = (a[0] - ux * ext, a[1] - uy * ext)
    p1 = (b[0] + ux * ext, b[1] + uy * ext)
    strip = [
        (p0[0] + nx, p0[1] + ny),
        (p1[0] + nx, p1[1] + ny),
        (p1[0] - nx, p1[1] - ny),
        (p0[0] - nx, p0[1] - ny),
    ]
    clipped = _clip_polygon_to_box(strip, x0, y0, x1, y1)
    return closed_path(*clipped)


def _by_code(font: Font) -> dict[int, Glyph]:
    return {code: glyph for glyph in font for code in glyph.unicodes}


def _stroke_bar(a: Point, b: Point, width: float) -> Contour:
    """A rectangle of perpendicular `width` connecting `a` to `b`, fill on the left."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    nx, ny = dy / length * (width / 2), -dx / length * (width / 2)
    return closed_path(
        (a[0] + nx, a[1] + ny),
        (b[0] + nx, b[1] + ny),
        (b[0] - nx, b[1] - ny),
        (a[0] - nx, a[1] - ny),
    )


def _rect_ccw(x0: float, y0: float, x1: float, y1: float) -> Contour:
    return closed_path((x0, y0), (x1, y0), (x1, y1), (x0, y1))


def _rect_cw(x0: float, y0: float, x1: float, y1: float) -> Contour:
    return closed_path((x0, y0), (x0, y1), (x1, y1), (x1, y0))


def terminal_grid(font: Font, metrics: Metrics) -> None:
    """Fit box drawing and block elements to the terminal cell (0..advance x LINE_DESCENDER..LINE_ASCENDER)."""
    line_top, line_bottom = float(config.LINE_ASCENDER), float(config.LINE_DESCENDER)
    by_code = _by_code(font)
    cell_mid_y = (line_bottom + line_top) / 2.0

    light_h, heavy_h = by_code[0x2500], by_code[0x2501]
    for g in (light_h, heavy_h):
        if g.components:
            decompose(font, g)
    lb, hb = light_h.getBounds(font), heavy_h.getBounds(font)
    assert lb is not None and hb is not None
    w_light, w_heavy = lb.yMax - lb.yMin, hb.yMax - hb.yMin
    dy_center = cell_mid_y - (lb.yMin + lb.yMax) / 2.0

    # Box drawing
    special_box = set(DIAGONAL_BOX) | set(VERTICAL_DASHES)
    for code in range(0x2500, 0x2580):
        if code in special_box:
            continue
        glyph = by_code[code]
        if glyph.components:
            decompose(font, glyph)
        for contour in glyph.contours:
            for point in contour.points:
                point.y += dy_center
                if point.x < 0:
                    point.x = -BOX_H_BLEED
                elif point.x > metrics.advance:
                    point.x = metrics.advance + BOX_H_BLEED
                if point.y < line_bottom:
                    point.y = line_bottom
                elif point.y > line_top:
                    point.y = line_top

    # Box diagonals: ╱ ╲ ╳
    box = (0.0, line_bottom, metrics.advance, line_top)
    for code in DIAGONAL_BOX:
        glyph = by_code[code]
        glyph.components.clear()
        glyph.clearContours()
        if code in (0x2571, 0x2573):
            glyph.contours.append(_diagonal_contour((0.0, line_bottom), (metrics.advance, line_top), w_light, *box))
        if code in (0x2572, 0x2573):
            glyph.contours.append(_diagonal_contour((0.0, line_top), (metrics.advance, line_bottom), w_light, *box))

    # Vertical dashes: ┆ ┇ ┊ ┋ ╎ ╏
    cell_h = line_top - line_bottom
    cx = metrics.advance / 2.0
    for code, (count, heavy) in VERTICAL_DASHES.items():
        glyph = by_code[code]
        w = w_heavy if heavy else w_light
        period = cell_h / count
        dash_h = 0.6 * period
        gap = period - dash_h
        glyph.components.clear()
        glyph.clearContours()
        for idx in range(count):
            y0 = line_bottom + idx * period + gap / 2.0
            glyph.contours.append(_rect_ccw(cx - w / 2.0, y0, cx + w / 2.0, y0 + dash_h))

    # Block elements
    solid_blocks = [by_code[c] for c in range(0x2580, 0x25A0) if c not in SHADES]
    for glyph in solid_blocks:
        if glyph.components:
            decompose(font, glyph)
    partial_boxes = [
        b for glyph in solid_blocks
        if 0x2588 not in glyph.unicodes and (b := glyph.getBounds(font)) is not None
    ]
    x0, x1 = min(b.xMin for b in partial_boxes), max(b.xMax for b in partial_boxes)
    y0, y1 = min(b.yMin for b in partial_boxes), max(b.yMax for b in partial_boxes)
    for glyph in solid_blocks:
        if 0x2588 in glyph.unicodes:
            glyph.clearContours()
            glyph.contours.append(_rect_ccw(0.0, line_bottom, metrics.advance, line_top))
            continue
        for contour in glyph.contours:
            for point in contour.points:
                point.x = (point.x - x0) / (x1 - x0) * metrics.advance
                point.y = line_bottom + (point.y - y0) / (y1 - y0) * cell_h

    # Shades: ░ ▒ ▓ (25/50/75% fill)
    cols, rows = 8, 16
    dx, dy = metrics.advance / cols, cell_h / rows
    for code in SHADES:
        glyph = by_code[code]
        glyph.components.clear()
        glyph.clearContours()
        if code == 0x2591:
            for r in range(0, rows, 2):
                for c in range(0, cols, 2):
                    glyph.contours.append(
                        _rect_ccw(c * dx, line_bottom + r * dy, (c + 1) * dx, line_bottom + (r + 1) * dy)
                    )
        elif code == 0x2592:
            for r in range(rows):
                for c in range(cols):
                    if (r + c) % 2 == 0:
                        glyph.contours.append(
                            _rect_ccw(c * dx, line_bottom + r * dy, (c + 1) * dx, line_bottom + (r + 1) * dy)
                        )
        elif code == 0x2593:
            glyph.contours.append(_rect_ccw(0.0, line_bottom, metrics.advance, line_top))
            for r in range(0, rows, 2):
                for c in range(0, cols, 2):
                    glyph.contours.append(
                        _rect_cw(c * dx, line_bottom + r * dy, (c + 1) * dx, line_bottom + (r + 1) * dy)
                    )


def _ensure_glyph(font: Font, by_code: dict[int, Glyph], code: int, name: str, advance: float) -> Glyph:
    """Return the glyph mapped to `code`, creating it at `advance` if Paper Mono didn't ship it."""
    glyph = by_code.get(code)
    if glyph is None:
        glyph = font.newGlyph(name)
        glyph.unicodes = [code]
        by_code[code] = glyph
    glyph.width = advance
    glyph.components.clear()
    glyph.clearContours()
    return glyph


def _inset_polygon(pts: list[Point], d: float) -> list[Point]:
    """Shrink a CCW convex polygon inward by perpendicular distance `d` on every edge."""
    shifted: list[tuple[Point, Point]] = []
    n = len(pts)
    for i in range(n):
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % n]
        length = math.hypot(bx - ax, by - ay)
        nx, ny = -(by - ay) / length * d, (bx - ax) / length * d
        shifted.append(((ax + nx, ay + ny), (bx + nx, by + ny)))
    out: list[Point] = []
    for i in range(n):
        hit = crossing(*shifted[i - 1], *shifted[i])
        assert hit is not None
        out.append(hit)
    return out


def _circle_contour(cx: float, cy: float, r: float, *, ccw: bool = True) -> Contour:
    k = 4.0 * (math.sqrt(2.0) - 1.0) / 3.0 * r
    if ccw:
        return closed_path(
            ((cx + k, cy - r), (cx + r, cy - k), (cx + r, cy)),
            ((cx + r, cy + k), (cx + k, cy + r), (cx, cy + r)),
            ((cx - k, cy + r), (cx - r, cy + k), (cx - r, cy)),
            ((cx - r, cy - k), (cx - k, cy - r), (cx, cy - r)),
        )
    return closed_path(
        ((cx - k, cy - r), (cx - r, cy - k), (cx - r, cy)),
        ((cx - r, cy + k), (cx - k, cy + r), (cx, cy + r)),
        ((cx + k, cy + r), (cx + r, cy + k), (cx + r, cy)),
        ((cx + r, cy - k), (cx + k, cy - r), (cx, cy - r)),
    )


def geometric_shapes(font: Font, metrics: Metrics) -> None:
    """TUI geometric markers, checkmarks, crosses, and full-cell diagonal triangles."""
    line_top, line_bottom = float(config.LINE_ASCENDER), float(config.LINE_DESCENDER)
    by_code = _by_code(font)
    cx, cy = metrics.advance / 2.0, (line_bottom + line_top) / 2.0
    stroke = 0.85 * metrics.bar
    small_stroke = min(0.70 * metrics.bar, 68.0)

    def put_poly(code: int, name: str, pts: list[Point], hollow_stroke: float | None = None) -> None:
        g = _ensure_glyph(font, by_code, code, name, metrics.advance)
        g.contours.append(closed_path(*pts))
        if hollow_stroke is not None:
            g.contours.append(closed_path(*reversed(_inset_polygon(pts, hollow_stroke))))

    # Squares: ■ □ ▪ ▫
    for (solid, hollow, s_name, h_name, side, st) in (
        (0x25A0, 0x25A1, "filledbox", "H22073", 440.0, stroke),
        (0x25AA, 0x25AB, "blackSmallSquare", "whiteSmallSquare", 260.0, small_stroke),
    ):
        r = side / 2.0
        sq = [(cx - r, cy - r), (cx + r, cy - r), (cx + r, cy + r), (cx - r, cy + r)]
        put_poly(solid, s_name, sq)
        put_poly(hollow, h_name, sq, st)

    # Circles: ● ○
    radius = 240.0
    g_dot = _ensure_glyph(font, by_code, 0x25CF, "blackCircle", metrics.advance)
    g_dot.contours.append(_circle_contour(cx, cy, radius, ccw=True))
    g_ring = _ensure_glyph(font, by_code, 0x25CB, "whiteCircle", metrics.advance)
    g_ring.contours.append(_circle_contour(cx, cy, radius, ccw=True))
    g_ring.contours.append(_circle_contour(cx, cy, radius - stroke, ccw=False))

    # Diamonds: ◆ ◇
    dr = 255.0
    diamond = [(cx, cy - dr), (cx + dr, cy), (cx, cy + dr), (cx - dr, cy)]
    put_poly(0x25C6, "blackDiamond", diamond)
    put_poly(0x25C7, "whiteDiamond", diamond, stroke)

    # Equilateral triangles: ▲ △ ▼ ▽ ▶ ▷ ◀ ◁ / ▴ ▵ ▾ ▿ ▸ ▹ ◂ ◃
    for base, st, specs in (
        (
            480.0,
            0.85 * stroke,
            (
                (0x25B2, 0x25B3, "triagup", "whiteUpTriangle"),
                (0x25BC, 0x25BD, "triagdn", "whiteDownTriangle"),
                (0x25B6, 0x25B7, "blackRightTriangle", "whiteRightTriangle"),
                (0x25C0, 0x25C1, "blackLeftTriangle", "whiteLeftTriangle"),
            ),
        ),
        (
            300.0,
            min(0.48 * metrics.bar, 44.0),
            (
                (0x25B4, 0x25B5, "blackUpSmallTriangle", "whiteUpSmallTriangle"),
                (0x25BE, 0x25BF, "blackDownSmallTriangle", "whiteDownSmallTriangle"),
                (0x25B8, 0x25B9, "blackRightSmallTriangle", "whiteRightSmallTriangle"),
                (0x25C2, 0x25C3, "blackLeftSmallTriangle", "whiteLeftSmallTriangle"),
            ),
        ),
    ):
        h = base * math.sqrt(3.0) / 2.0
        shapes = (
            [(cx - base / 2.0, cy - h / 2.0), (cx + base / 2.0, cy - h / 2.0), (cx, cy + h / 2.0)],
            [(cx, cy - h / 2.0), (cx + base / 2.0, cy + h / 2.0), (cx - base / 2.0, cy + h / 2.0)],
            [(cx - h / 2.0, cy - base / 2.0), (cx + h / 2.0, cy), (cx - h / 2.0, cy + base / 2.0)],
            [(cx - h / 2.0, cy), (cx + h / 2.0, cy - base / 2.0), (cx + h / 2.0, cy + base / 2.0)],
        )
        for (solid, hollow, s_name, h_name), pts in zip(specs, shapes, strict=True):
            put_poly(solid, s_name, pts)
            put_poly(hollow, h_name, pts, st)

    # Corner diagonals: ◢ ◣ ◤ ◥
    adv = metrics.advance
    for code, name, pts in (
        (0x25E2, "lowerRightTriangle", [(0.0, line_bottom), (adv, line_bottom), (adv, line_top)]),
        (0x25E3, "lowerLeftTriangle", [(0.0, line_bottom), (adv, line_bottom), (0.0, line_top)]),
        (0x25E4, "upperLeftTriangle", [(0.0, line_bottom), (adv, line_top), (0.0, line_top)]),
        (0x25E5, "upperRightTriangle", [(adv, line_bottom), (adv, line_top), (0.0, line_top)]),
    ):
        put_poly(code, name, pts)

    # Checkmark and crosses: ✓ ✕ ✗
    p0, p1, p2 = (85.0, cy - 10.0), (225.0, cy - 220.0), (515.0, cy + 225.0)
    l1, l2 = math.dist(p0, p1), math.dist(p1, p2)
    r1 = ((p1[1] - p0[1]) / l1 * stroke / 2, -(p1[0] - p0[0]) / l1 * stroke / 2)
    r2 = ((p2[1] - p1[1]) / l2 * stroke / 2, -(p2[0] - p1[0]) / l2 * stroke / 2)
    outer = crossing((p0[0] + r1[0], p0[1] + r1[1]), (p1[0] + r1[0], p1[1] + r1[1]),
                     (p1[0] + r2[0], p1[1] + r2[1]), (p2[0] + r2[0], p2[1] + r2[1]))
    inner = crossing((p0[0] - r1[0], p0[1] - r1[1]), (p1[0] - r1[0], p1[1] - r1[1]),
                     (p1[0] - r2[0], p1[1] - r2[1]), (p2[0] - r2[0], p2[1] - r2[1]))
    assert outer is not None and inner is not None
    g_check = _ensure_glyph(font, by_code, 0x2713, "checkMark", adv)
    g_check.contours.append(
        closed_path(
            (p0[0] + r1[0], p0[1] + r1[1]), outer, (p2[0] + r2[0], p2[1] + r2[1]),
            (p2[0] - r2[0], p2[1] - r2[1]), inner, (p0[0] - r1[0], p0[1] - r1[1]),
        )
    )
    for code, name, rx, ry in ((0x2715, "multiplicationX", 185.0, 185.0), (0x2717, "ballotX", 195.0, 225.0)):
        g_x = _ensure_glyph(font, by_code, code, name, adv)
        g_x.contours.append(_stroke_bar((cx - rx, cy - ry), (cx + rx, cy + ry), stroke))
        g_x.contours.append(_stroke_bar((cx - rx, cy + ry), (cx + rx, cy - ry), stroke))


BRAILLE_BITS = ((0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2), (0, 3), (1, 3))


def braille(font: Font, metrics: Metrics) -> None:
    """All 256 Braille patterns (U+2800..28FF) on a full-cell 2x4 grid with Kozo's square period dots."""
    line_top, line_bottom = float(config.LINE_ASCENDER), float(config.LINE_DESCENDER)
    by_code = _by_code(font)
    period_bounds = font["period"].getBounds(font)
    assert period_bounds is not None
    dot = min(180.0, period_bounds.xMax - period_bounds.xMin)
    half = dot / 2.0
    cell_h = line_top - line_bottom
    xs = (metrics.advance / 4.0, 3.0 * metrics.advance / 4.0)
    ys = tuple(line_top - (row + 0.5) * cell_h / 4.0 for row in range(4))

    for mask in range(256):
        code = 0x2800 + mask
        glyph = _ensure_glyph(font, by_code, code, f"uni{code:04X}", metrics.advance)
        for bit, (col, row) in enumerate(BRAILLE_BITS):
            if mask & (1 << bit):
                x, y = xs[col], ys[row]
                glyph.contours.append(_rect_ccw(x - half, y - half, x + half, y + half))
