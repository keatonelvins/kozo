"""Compensated oblique italics: 10° shear around mid x-height with optical bowl, round, and diagonal compensation."""
import math

from fontTools.misc.bezierTools import calcCubicParameters, cubicPointAtT, solveQuadratic, splitCubicAtT
from ufoLib2.objects import Font

from . import config, marks
from .grid import Metrics
from .outline import Point, closed_path, crossing, decompose, end_of, is_curve, is_translation, segments

# Optical bowl compensation; scales linearly with stem width.
COMPENSATION_AT_REGULAR = 0.030
REGULAR_STEM = 84.0
MAX_HANDLE_SHIFT = 0.18

# Fraction of pure-shear offset slid back on round top/bottom extremes.
UNLEAN_THIN = 0.28
UNLEAN_BOLD = 0.42

# Wedge quotes and comma already lean upright; translate onto the slant axis without double-shearing.
_PRE_SLANTED = frozenset({
    "comma", "quoteleft", "quotedblleft", "quoteright", "quotedblright", "quotesinglbase", "quotedblbase",
})


def _stays_upright(glyph) -> bool:
    """Glyphs that stay upright in italics: grids, shapes, Braille, checks, keycaps, arrows, .notdef."""
    if glyph.name == ".notdef":
        return True
    return any(
        0x2190 <= code <= 0x21FF or 0x2300 <= code <= 0x23FF or 0x2500 <= code <= 0x25FF
        or 0x2700 <= code <= 0x27BF or 0x2800 <= code <= 0x28FF
        for code in glyph.unicodes
    )


def _compensate_curves(contour, strength: float) -> None:
    """Rebalance off-curve handles in-place before shearing so NE/SW bowls don't bloat and NW/SE don't pinch.

    Scaling handles strictly along their tangent lines preserves G1 smoothness, extrema, and start points.
    """
    pts = contour.points
    n = len(pts)
    if strength <= 0 or n < 3:
        return
    ends = [i for i, pt in enumerate(pts) if pt.type is not None]
    for k, i1 in enumerate(ends):
        i0 = ends[k - 1]
        if (i1 - i0 - 1) % n != 2 or pts[i1].type != "curve":
            continue
        h1, h2 = (i0 + 1) % n, (i0 + 2) % n
        p0, p1 = (pts[i0].x, pts[i0].y), (pts[h1].x, pts[h1].y)
        p2, p3 = (pts[h2].x, pts[h2].y), (pts[i1].x, pts[i1].y)
        t_a = cubicPointAtT(p0, p1, p2, p3, 0.49)
        t_b = cubicPointAtT(p0, p1, p2, p3, 0.51)
        tx, ty = t_b[0] - t_a[0], t_b[1] - t_a[1]
        tlen = math.hypot(tx, ty)
        if tlen <= 1e-6:
            continue
        # Contours have fill on the left, so outward-from-ink normal is right of tangent: (ty, -tx).
        nx, ny = ty / tlen, -tx / tlen
        chx, chy = p3[0] - p0[0], p3[1] - p0[1]
        c1 = chx * (p1[1] - p0[1]) - chy * (p1[0] - p0[0])
        c2 = chx * (p2[1] - p0[1]) - chy * (p2[0] - p0[0])
        # Only adjust clean non-inflecting arcs (both handles on the same side of the chord).
        if c1 * c2 > 0:
            # Convex outer CCW arc has handles right of chord (c1 < 0); concave inner CW counter has c1 > 0.
            turn_sign = -1.0 if c1 < 0 else 1.0
            delta = max(-MAX_HANDLE_SHIFT, min(MAX_HANDLE_SHIFT, turn_sign * strength * 2.0 * nx * ny))
            scale = 1.0 + delta
            pts[h1].x, pts[h1].y = p0[0] + (p1[0] - p0[0]) * scale, p0[1] + (p1[1] - p0[1]) * scale
            pts[h2].x, pts[h2].y = p3[0] + (p2[0] - p3[0]) * scale, p3[1] + (p2[1] - p3[1]) * scale


def _compensate_diagonals(contour, s: float, stroke_w: float, max_move: float) -> None:
    """Offset straight diagonal stroke edges before shearing so '/' doesn't thin and '\\' doesn't bloat.

    Under unit-determinant shear S(x, y) = (x + s*y, y), a straight edge of unit direction (tx, ty) changes
    perpendicular thickness by 1 / sqrt(1 + 2*s*tx*ty + s^2*ty^2). Shifting each diagonal line along its
    outward normal before shearing and re-intersecting with adjacent straight lines keeps baselines and
    crotches exact while preserving upright stroke weight.
    """
    points = contour.points
    n = len(points)
    if n < 4:
        return
    ends = [i for i, pt in enumerate(points) if pt.type is not None]
    m = len(ends)
    if m < 3:
        return

    is_line: list[bool] = []
    shifted_lines: list[tuple[Point, Point] | None] = []
    has_diag = False

    for k in range(m):
        i0, i1 = ends[k], ends[(k + 1) % m]
        between = (i1 - i0 - 1) % n
        straight = between == 0 and points[i1].type == "line"
        is_line.append(straight)
        if not straight:
            shifted_lines.append(None)
            continue
        p0 = (points[i0].x, points[i0].y)
        p1 = (points[i1].x, points[i1].y)
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        length = math.hypot(dx, dy)
        if length < 1e-6:
            shifted_lines.append((p0, p1))
            continue
        tx, ty = dx / length, dy / length
        # Only compensate genuine straight diagonals of meaningful stroke length (not tiny bevels/stubs).
        if 0.15 < abs(tx) < 0.94 and length >= 0.75 * stroke_w:
            stretch = math.sqrt(1.0 + 2.0 * s * tx * ty + s * s * ty * ty)
            offset = (stretch - 1.0) * (stroke_w / 2.0)
            ox, oy = ty * offset, -tx * offset
            shifted_lines.append(((p0[0] + ox, p0[1] + oy), (p1[0] + ox, p1[1] + oy)))
            has_diag = True
        else:
            shifted_lines.append((p0, p1))

    if not has_diag:
        return

    new_coords: dict[int, Point] = {}
    for k in range(m):
        prev_e, next_e = (k - 1) % m, k
        if not (is_line[prev_e] and is_line[next_e]):
            continue
        l_prev, l_next = shifted_lines[prev_e], shifted_lines[next_e]
        if l_prev is None or l_next is None:
            continue
        idx = ends[k]
        orig = (points[idx].x, points[idx].y)
        if l_prev[1] == orig and l_next[0] == orig:
            continue
        hit = crossing(l_prev[0], l_prev[1], l_next[0], l_next[1])
        if hit is not None and math.hypot(hit[0] - orig[0], hit[1] - orig[1]) <= max_move:
            new_coords[idx] = hit

    for idx, (nx, ny) in new_coords.items():
        points[idx].x, points[idx].y = nx, ny


def _unlean_rounds(contour, s: float, pivot_y: float, factor: float) -> None:
    """Slide top/bottom horizontal-tangent round extremes (with their handles) slightly back against shear."""
    points = contour.points
    n = len(points)
    if n < 6 or factor <= 0:
        return

    shifts: dict[int, float] = {}
    for idx, pt in enumerate(points):
        if pt.type is None:
            continue
        b_idx, a_idx = (idx - 1) % n, (idx + 1) % n
        before, after = points[b_idx], points[a_idx]
        if before.type is not None or after.type is not None:
            continue
        if abs(before.y - pt.y) > 1.0 or abs(after.y - pt.y) > 1.0:
            continue
        if (before.x - pt.x) * (after.x - pt.x) >= 0:
            continue
        raw_dx = -factor * (pt.y - pivot_y) * s
        # Keep handles safely bounded by neighboring on-curve points so short tight arcs never fold.
        prev_on = points[(idx - 3) % n]
        next_on = points[(idx + 3) % n]
        span = min(abs(pt.x - prev_on.x), abs(next_on.x - pt.x))
        limit = 0.35 * span
        dx = max(-limit, min(limit, raw_dx))
        shifts[b_idx] = shifts.get(b_idx, 0.0) + dx
        shifts[idx] = shifts.get(idx, 0.0) + dx
        shifts[a_idx] = shifts.get(a_idx, 0.0) + dx

    for idx, dx in shifts.items():
        points[idx].x += dx


def _add_extrema(contour) -> None:
    """Split sheared cubic segments at any interior horizontal or vertical extremum."""
    segs = segments(contour)
    if not any(is_curve(seg) for seg in segs):
        return
    out = []
    prev = end_of(segs[-1])
    for seg in segs:
        if is_curve(seg):
            p0, p1, p2, p3 = prev, seg[0], seg[1], seg[2]
            (ax, ay), (bx, by), (cx, cy), _ = calcCubicParameters(p0, p1, p2, p3)
            ts = sorted(
                t
                for t in (*solveQuadratic(3 * ax, 2 * bx, cx), *solveQuadratic(3 * ay, 2 * by, cy))
                if 0.01 < t < 0.99
            )
            if ts:
                dedup = [ts[0]]
                for t in ts[1:]:
                    if t - dedup[-1] > 0.01:
                        dedup.append(t)
                for piece in splitCubicAtT(p0, p1, p2, p3, *dedup):
                    out.append((piece[1], piece[2], piece[3]))
            else:
                out.append(seg)
            prev = p3
        else:
            out.append(seg)
            prev = seg
    contour.points[:] = closed_path(*out).points


def _translate_contour(contour, dx: float) -> None:
    for point in contour.points:
        point.x += dx


def slant(
    font: Font, metrics: Metrics, kept: list[str], angle_deg: float = config.ITALIC_ANGLE, *, add_extrema: bool = True
) -> None:
    """Apply optically compensated oblique shear to `kept` glyphs, leaving terminal grids and arrows upright."""
    s = math.tan(math.radians(angle_deg))
    pivot_y = metrics.xheight / 2.0
    strength = COMPENSATION_AT_REGULAR * (metrics.stem / REGULAR_STEM)
    t = max(0.0, min(1.0, (metrics.stem - 48.0) / 77.0))
    unlean = UNLEAN_THIN + (UNLEAN_BOLD - UNLEAN_THIN) * t

    # Decompose any glyph with rotated/flipped components first so all remaining components are pure translations.
    for name in kept:
        glyph = font[name]
        if _stays_upright(glyph):
            continue
        if glyph.components and not all(map(is_translation, glyph.components)):
            decompose(font, glyph)

    for name in kept:
        glyph = font[name]
        if _stays_upright(glyph):
            continue
        if name in _PRE_SLANTED:
            if glyph.contours:
                ys = [pt.y for c in glyph.contours for pt in c.points]
                dx = ((min(ys) + max(ys)) / 2.0 - pivot_y) * s
                for contour in glyph.contours:
                    _translate_contour(contour, dx)
        else:
            bounds = glyph.getBounds(font)
            is_tall = bounds is not None and bounds.yMax > metrics.xheight + 80
            diag_stroke = 0.94 * (metrics.cap_stem if is_tall else metrics.stem)
            max_move = 0.35 * metrics.cap_stem
            for contour in glyph.contours:
                if name == "semicolon" and max(pt.y for pt in contour.points) < pivot_y:
                    ys = [pt.y for pt in contour.points]
                    _translate_contour(contour, ((min(ys) + max(ys)) / 2.0 - pivot_y) * s)
                    continue
                _compensate_curves(contour, strength)
                _compensate_diagonals(contour, s, diag_stroke, max_move)
                for point in contour.points:
                    point.x += (point.y - pivot_y) * s
                _unlean_rounds(contour, s, pivot_y, unlean)
                if add_extrema:
                    _add_extrema(contour)
        for anchor in glyph.anchors:
            anchor.x += (anchor.y - pivot_y) * s
        for component in glyph.components:
            xx, xy, yx, yy, dx, dy = component.transformation
            component.transformation = (xx, xy, yx, yy, dx + dy * s, dy)

    # Keep full-cell horizontal rules unbroken after shearing.
    marks.rules(font, metrics)
