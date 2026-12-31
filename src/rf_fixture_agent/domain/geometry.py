from __future__ import annotations

import math
from typing import Iterable

from .units import mil_to_mm

Point = tuple[float, float]
Segment = tuple[float, float, float, float]


def distance(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def distance_point_to_segment(point: Point, segment: Segment) -> float:
    px, py = point
    x1, y1, x2, y2 = segment
    dx, dy = x2 - x1, y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length_sq))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def segment_length(segment: Segment) -> float:
    return math.hypot(segment[2] - segment[0], segment[3] - segment[1])


def segment_distance(a: Segment, b: Segment) -> float:
    """Minimum distance between two line segments."""

    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    if _segments_intersect(a, b):
        return 0.0
    candidates = [
        distance_point_to_segment((ax1, ay1), b),
        distance_point_to_segment((ax2, ay2), b),
        distance_point_to_segment((bx1, by1), a),
        distance_point_to_segment((bx2, by2), a),
    ]
    return min(candidates)


def _cross(ax: float, ay: float, bx: float, by: float) -> float:
    return ax * by - ay * bx


def _segments_intersect(a: Segment, b: Segment) -> bool:
    px, py, qx, qy = a
    rx, ry, sx, sy = b
    d1 = _cross(qx - px, qy - py, rx - px, ry - py)
    d2 = _cross(qx - px, qy - py, sx - px, sy - py)
    d3 = _cross(sx - rx, sy - ry, px - rx, py - ry)
    d4 = _cross(sx - rx, sy - ry, qx - rx, qy - ry)
    return (d1 > 0) != (d2 > 0) and (d3 > 0) != (d4 > 0)


def parallel_overlap(a: Segment, b: Segment, angle_tol_deg: float = 10.0) -> tuple[float, float]:
    """Return ``(parallel_length, centerline_distance)`` for two segments.

    The centerline distance is evaluated as the average distance from the
    shorter segment's endpoints to the other segment, which is stable for
    nearly parallel traces.
    """

    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    av = (ax2 - ax1, ay2 - ay1)
    bv = (bx2 - bx1, by2 - by1)
    alen = math.hypot(*av)
    blen = math.hypot(*bv)
    if alen == 0 or blen == 0:
        return 0.0, segment_distance(a, b)
    dot = av[0] * bv[0] + av[1] * bv[1]
    cross = av[0] * bv[1] - av[1] * bv[0]
    angle = abs(math.degrees(math.atan2(cross, dot)))
    angle = min(angle, 180.0 - angle)
    if angle > angle_tol_deg:
        return 0.0, segment_distance(a, b)

    ux, uy = av[0] / alen, av[1] / alen
    a0 = ax1 * ux + ay1 * uy
    a1 = ax2 * ux + ay2 * uy
    b0 = bx1 * ux + by1 * uy
    b1 = bx2 * ux + by2 * uy
    overlap = max(0.0, min(max(a0, a1), max(b0, b1)) - max(min(a0, a1), min(b0, b1)))

    if alen <= blen:
        center = (
            distance_point_to_segment((ax1, ay1), b)
            + distance_point_to_segment((ax2, ay2), b)
        ) / 2.0
    else:
        center = (
            distance_point_to_segment((bx1, by1), a)
            + distance_point_to_segment((bx2, by2), a)
        ) / 2.0
    return overlap, center


def effective_edge_gap(centerline_distance_mil: float, width_a_mil: float, width_b_mil: float) -> float:
    return max(0.0, centerline_distance_mil - (width_a_mil + width_b_mil) / 2.0)


def point_to_mm(point: dict) -> Point:
    return mil_to_mm(float(point["x"])), mil_to_mm(float(point["y"]))


def segment_to_mm(x1: float, y1: float, x2: float, y2: float) -> Segment:
    return mil_to_mm(x1), mil_to_mm(y1), mil_to_mm(x2), mil_to_mm(y2)


def rect_polygon(x: float, y: float, width: float, height: float) -> list[Point]:
    return [
        (x, y),
        (x + width, y),
        (x + width, y + height),
        (x, y + height),
    ]


def polygon_bbox(points: Iterable[Point]) -> tuple[float, float, float, float]:
    pts = list(points)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def point_in_polygon(point: Point, polygon: list[Point]) -> bool:
    x, y = point
    inside = False
    if len(polygon) < 3:
        return False
    j = len(polygon) - 1
    for i in range(len(polygon)):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        intersects = ((yi > y) != (yj > y)) and (
            x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi
        )
        if intersects:
            inside = not inside
        j = i
    return inside


def point_to_polygon_distance(point: Point, polygon: list[Point]) -> float:
    if point_in_polygon(point, polygon):
        return 0.0
    if len(polygon) < 2:
        return float("inf")
    distances = []
    for i in range(len(polygon)):
        a = polygon[i]
        b = polygon[(i + 1) % len(polygon)]
        distances.append(distance_point_to_segment(point, (a[0], a[1], b[0], b[1])))
    return min(distances)


def sample_segment(segment: Segment, step_mm: float) -> list[Point]:
    length = math.hypot(segment[2] - segment[0], segment[3] - segment[1])
    if length == 0:
        return [(segment[0], segment[1])]
    count = max(1, int(math.ceil(length / step_mm)))
    return [
        (
            segment[0] + (segment[2] - segment[0]) * i / count,
            segment[1] + (segment[3] - segment[1]) * i / count,
        )
        for i in range(count + 1)
    ]


def flat_path_points(tokens: object) -> list[Point]:
    """Parse a flat EasyEDA path token stream into ``(x, y)`` points (mil).

    Flat paths interleave coordinates and command tokens, e.g.
    ``[x0, y0, "L", x1, y1, "ARC", angleDeg, ex, ey, ...]``.  ``ARC`` carries
    an extra sweep-angle number before its endpoint, so filtering all numeric
    values and pairing them would shift every following x/y pair (observed on
    real motherboard outlines).  This walker keeps coordinate pairs as points
    and uses each ARC endpoint, skipping the sweep angle.
    """

    if not isinstance(tokens, (list, tuple)):
        return []

    def is_number(value: object) -> bool:
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(float(value))
        )

    points: list[Point] = []
    index = 0
    total = len(tokens)
    while index < total:
        token = tokens[index]
        if is_number(token) and index + 1 < total and is_number(tokens[index + 1]):
            points.append((float(token), float(tokens[index + 1])))  # type: ignore[arg-type]
            index += 2
            continue
        if isinstance(token, str):
            command = token.strip().upper()
            index += 1
            if (
                command in {"ARC", "CARC"}
                and index + 2 < total
                and all(is_number(tokens[index + offset]) for offset in range(3))
            ):
                points.append(
                    (float(tokens[index + 1]), float(tokens[index + 2]))  # type: ignore[arg-type]
                )
                index += 3
            continue
        index += 1
    return points


def source_to_polygons(source: object) -> list[list[Point]]:
    """Best-effort conversion of EDA path arrays to mm polygons.

    The fixture and the majority of PCB copper outlines are rectangles or
    explicit ``x/y`` point sequences. Unsupported path forms return an empty
    list rather than inventing geometry.
    """

    if not isinstance(source, list) or not source:
        return []
    first = source[0]
    if isinstance(first, str):
        if first == "R" and len(source) >= 5:
            x, y, width, height = map(float, source[1:5])
            # EasyEDA rectangle paths use y as the top edge: the rectangle
            # spans [y - height, y] in document space (y-up).
            return [[
                (mil_to_mm(x), mil_to_mm(y)),
                (mil_to_mm(x + width), mil_to_mm(y)),
                (mil_to_mm(x + width), mil_to_mm(y - height)),
                (mil_to_mm(x), mil_to_mm(y - height)),
            ]]
        if first in {"ELLIPSE", "CIRCLE"} and len(source) >= 5:
            cx, cy, rx, ry = map(float, source[1:5])
            return [_ellipse_points(mil_to_mm(cx), mil_to_mm(cy), mil_to_mm(rx), mil_to_mm(ry))]
        return []
    if isinstance(first, (int, float)):
        flat_points = flat_path_points(source)
        if len(flat_points) < 2:
            return []
        return [[(mil_to_mm(x), mil_to_mm(y)) for x, y in flat_points]]
    if isinstance(first, list):
        polygons: list[list[Point]] = []
        for item in source:
            polygons.extend(source_to_polygons(item))
        return polygons
    return []


def _ellipse_points(cx: float, cy: float, rx: float, ry: float, count: int = 32) -> list[Point]:
    return [
        (
            cx + rx * math.cos(2.0 * math.pi * i / count),
            cy + ry * math.sin(2.0 * math.pi * i / count),
        )
        for i in range(count)
    ]
