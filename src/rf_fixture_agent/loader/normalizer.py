from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Iterable

from ..domain.geometry import flat_path_points
from ..domain.models import DesignSnapshot
from ..domain.units import mil_to_mm
from .models import SCHEMA_ID, SCHEMA_VERSION


# Layer IDs 1..14 are the fixed JLCEDA Pro built-in layer numbers.  Signal
# inner layers use 15..44.  IDs 47..57 are special helper layers and must not
# be mistaken for copper.  The authoritative active stack comes from
# ``pcb_Layer.getStackup()``; this table is only a fallback when an older
# editor returns a reduced layer payload.
_BUILTIN_LAYER_KIND = {
    1: "copper",
    2: "copper",
    3: "silkscreen",
    4: "silkscreen",
    5: "solder_mask",
    6: "solder_mask",
    7: "paste_mask",
    8: "paste_mask",
    9: "assembly",
    10: "assembly",
    11: "board_outline",
    12: "multi_layer",
    13: "document",
    14: "mechanical",
}


def _round(value: float | None, digits: int = 6) -> float | None:
    if value is None:
        return None
    return round(float(value), digits)


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _mil_pair(value: Any) -> tuple[float | None, float | None]:
    """Return ``(mil, mm)`` for a length expressed in EDA mil units."""

    mil = _number(value)
    if mil is None:
        return None, None
    return _round(mil), _round(mil_to_mm(mil))


def _length_to_mm(value: Any, unit: str) -> float | None:
    number = _number(value)
    if number is None:
        return None
    normalised = str(unit or "mil").strip().lower()
    if normalised in {"mil", "mils"}:
        return _round(mil_to_mm(number))
    if normalised in {"mm", "millimeter", "millimetre"}:
        return _round(number)
    if normalised in {"in", "inch"}:
        return _round(number * 25.4)
    return None


def _layer_kind(layer_id: int | None, layer_type: str | None) -> str:
    if layer_id in _BUILTIN_LAYER_KIND:
        return _BUILTIN_LAYER_KIND[layer_id]
    if layer_id is not None and 15 <= layer_id <= 44:
        return "copper"
    normalised_type = str(layer_type or "").strip().upper()
    return {
        "SIGNAL": "signal",
        "PLANE": "copper",
        "SILKSCREEN": "silkscreen",
        "SOLDER_MASK": "solder_mask",
        "PASTE_MASK": "paste_mask",
        "ASSEMBLY": "assembly",
        "OTHER": "other",
        "CUSTOM": "custom",
    }.get(normalised_type, normalised_type.lower() or "other")


def _path_points_mil(path: Any) -> list[dict[str, float]]:
    """Convert an EasyEDA path array to explicit points for bounding boxes.

    The native ``getSource()`` representation is retained verbatim in the JSON
    output because it can contain arcs and other command-specific parameters.
    This helper only understands the common ``R`` (rectangle), ``L``/``P``
    (polyline/polygon), ``C`` (circle) and ``A`` (arc endpoints) forms used by
    pads, pours and board outlines.  Unsupported forms return an empty list
    instead of guessing.
    """

    if not isinstance(path, (list, tuple)) or len(path) < 3:
        return []
    if isinstance(path[0], (int, float)) and not isinstance(path[0], bool):
        return [{"x": x, "y": y} for x, y in flat_path_points(path)]
    command = str(path[0]).strip().upper()
    values = [
        value
        for value in path[1:]
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))
    ]
    if command == "R" and len(values) >= 4:
        x, y, width, height = (float(values[index]) for index in range(4))
        # EasyEDA rectangle paths use y as the top edge: the rectangle spans
        # [y - height, y] in document space (y-up).
        return [
            {"x": x, "y": y},
            {"x": x + width, "y": y},
            {"x": x + width, "y": y - height},
            {"x": x, "y": y - height},
        ]
    if command in {"L", "P"}:
        usable = len(values) - (len(values) % 2)
        return [
            {"x": float(values[index]), "y": float(values[index + 1])}
            for index in range(0, usable, 2)
        ]
    if command == "C" and len(values) >= 3:
        cx, cy, radius = (float(values[index]) for index in range(3))
        return [
            {"x": cx - radius, "y": cy - radius},
            {"x": cx + radius, "y": cy - radius},
            {"x": cx + radius, "y": cy + radius},
            {"x": cx - radius, "y": cy + radius},
        ]
    if command == "A" and len(values) >= 4:
        x1, y1, x2, y2 = (float(values[index]) for index in range(4))
        return [{"x": x1, "y": y1}, {"x": x2, "y": y2}]
    return []


def _points_with_units(points_mil: Iterable[dict[str, float]]) -> tuple[list[dict[str, float]], list[dict[str, float]]]:
    mil_points: list[dict[str, float]] = []
    mm_points: list[dict[str, float]] = []
    for point in points_mil:
        x_mil = float(point["x"])
        y_mil = float(point["y"])
        mil_points.append({"x_mil": _round(x_mil), "y_mil": _round(y_mil)})
        mm_points.append({"x_mm": _round(mil_to_mm(x_mil)), "y_mm": _round(mil_to_mm(y_mil))})
    return mil_points, mm_points


def _bbox(points: Iterable[dict[str, float]], prefix: str) -> dict[str, float] | None:
    xs: list[float] = []
    ys: list[float] = []
    for point in points:
        x = point.get(f"x_{prefix}")
        y = point.get(f"y_{prefix}")
        if x is not None and y is not None:
            xs.append(float(x))
            ys.append(float(y))
    if not xs:
        return None
    return {
        "min_x": _round(min(xs)),
        "min_y": _round(min(ys)),
        "max_x": _round(max(xs)),
        "max_y": _round(max(ys)),
        "width": _round(max(xs) - min(xs)),
        "height": _round(max(ys) - min(ys)),
    }


def _normalise_path(path: Any) -> dict[str, Any]:
    points_mil = _path_points_mil(path)
    points_mil_rows, points_mm_rows = _points_with_units(points_mil)
    return {
        "path": path,
        "path_unit": "mil",
        "points_mil": points_mil_rows,
        "points_mm": points_mm_rows,
        "bbox_mil": _bbox(points_mil_rows, "mil"),
        "bbox_mm": _bbox(points_mm_rows, "mm"),
    }


def _normalise_stackup(snapshot: DesignSnapshot) -> dict[str, Any]:
    raw = dict(snapshot.stackup or {})
    unit = str(raw.get("unit") or "mil")
    layers: list[dict[str, Any]] = []
    for row in raw.get("layers") or []:
        if not isinstance(row, dict):
            continue
        thickness = row.get("thickness")
        layers.append(
            {
                "layer_id": int(row["layerId"]) if row.get("layerId") is not None else None,
                "layer_name": row.get("layerName"),
                "layer_type": row.get("layerType"),
                "kind": row.get("kind"),
                "material": row.get("material"),
                "thickness_raw": thickness,
                "thickness_mm": _length_to_mm(thickness, unit),
                "permittivity": _number(row.get("permittivity")),
                "loss_tangent": _number(row.get("lossTangent")),
                "keep_island": row.get("isKeepIsland"),
                "z_index": row.get("zIndex"),
            }
        )
    total_thickness = raw.get("totalThickness")
    return {
        "unit": unit,
        "total_thickness_raw": total_thickness,
        "total_thickness_mm": _length_to_mm(total_thickness, unit),
        "layers": layers,
    }


def _normalise_layers(snapshot: DesignSnapshot) -> tuple[list[dict[str, Any]], dict[int, dict[str, Any]], dict[int, dict[str, Any]]]:
    stackup = _normalise_stackup(snapshot)
    stack_by_id = {
        int(row["layer_id"]): row
        for row in stackup["layers"]
        if row.get("layer_id") is not None
    }
    layers: list[dict[str, Any]] = []
    for raw_layer in snapshot.layers:
        if not isinstance(raw_layer, dict):
            continue
        layer_id = int(raw_layer["id"]) if raw_layer.get("id") is not None else None
        stack_row = stack_by_id.get(layer_id or -1)
        layer_type = raw_layer.get("type")
        kind = (stack_row.get("kind") if stack_row else None) or _layer_kind(layer_id, layer_type)
        active = raw_layer.get("status") in {1, 2} or stack_row is not None
        layers.append(
            {
                "id": layer_id,
                "name": raw_layer.get("name"),
                "type": layer_type,
                "kind": kind,
                "is_copper": kind == "copper",
                "active": bool(active),
                "status": raw_layer.get("status"),
                "coordinate_unit": "mil",
                "stackup_order": stack_row.get("z_index") if stack_row else None,
                "thickness_mm": stack_row.get("thickness_mm") if stack_row else None,
                "material": stack_row.get("material") if stack_row else None,
                "permittivity": stack_row.get("permittivity") if stack_row else None,
                "loss_tangent": stack_row.get("loss_tangent") if stack_row else None,
            }
        )
    layer_by_id = {layer["id"]: layer for layer in layers if layer["id"] is not None}
    return layers, layer_by_id, stackup


def _normalise_components(
    snapshot: DesignSnapshot,
    layer_by_id: dict[int, dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    components: list[dict[str, Any]] = []
    for raw in snapshot.components:
        if not isinstance(raw, dict):
            continue
        layer_id = int(raw["layer"]) if raw.get("layer") is not None else None
        x_mil, x_mm = _mil_pair(raw.get("x"))
        y_mil, y_mm = _mil_pair(raw.get("y"))
        component = {
            "id": str(raw.get("id", "")),
            "designator": raw.get("designator") or "",
            "name": raw.get("name") or "",
            "footprint": raw.get("footprint") or "",
            "layer": layer_id,
            "layer_name": (layer_by_id.get(layer_id) or {}).get("name"),
            "x_mil": x_mil,
            "y_mil": y_mil,
            "x_mm": x_mm,
            "y_mm": y_mm,
            "rotation_deg": _round(_number(raw.get("rotation"))),
            "locked": bool(raw.get("locked", False)),
        }
        components.append(component)
    return components, {component["id"]: component for component in components}


def _pad_ring_mil(width: float, height: float, hole_w: float, hole_h: float) -> float:
    """Best-case annular ring in mil, allowing a slot rotated relative to the pad."""

    return max(
        min(width - hole_w, height - hole_h),
        min(width - hole_h, height - hole_w),
    ) / 2.0


def _repair_pad_units(
    width_mil: float | None,
    height_mil: float | None,
    hole_w_mil: float | None,
    hole_h_mil: float | None,
) -> tuple[float | None, float | None]:
    """Repair mm/mil mixed pad dimensions using hole-containment as evidence."""

    if not width_mil or not height_mil or not hole_w_mil:
        return width_mil, height_mil
    if width_mil <= 0 or height_mil <= 0 or hole_w_mil <= 0:
        return width_mil, height_mil
    hole_h = hole_h_mil if hole_h_mil and hole_h_mil > 0 else hole_w_mil
    if _pad_ring_mil(width_mil, height_mil, hole_w_mil, hole_h) >= 0:
        return width_mil, height_mil
    mil_per_mm = 1.0 / 0.0254

    def plausible(a: float, b: float) -> bool:
        return a > 0 and b > 0 and 0.1 <= a / b <= 10.0

    candidates: list[tuple[float, float, float]] = []
    scaled_width = width_mil * mil_per_mm
    if plausible(scaled_width, height_mil):
        ring = _pad_ring_mil(scaled_width, height_mil, hole_w_mil, hole_h)
        if ring >= 0:
            candidates.append((ring, scaled_width, height_mil))
    scaled_height = height_mil * mil_per_mm
    if plausible(scaled_height, width_mil):
        ring = _pad_ring_mil(width_mil, scaled_height, hole_w_mil, hole_h)
        if ring >= 0:
            candidates.append((ring, width_mil, scaled_height))
    if not candidates:
        return width_mil, height_mil
    candidates.sort(key=lambda item: item[0])
    _, repaired_w, repaired_h = candidates[0]
    return _round(repaired_w), _round(repaired_h)


def _normalise_pads(
    snapshot: DesignSnapshot,
    layer_by_id: dict[int, dict[str, Any]],
    component_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    pads: list[dict[str, Any]] = []
    for raw in snapshot.pads:
        if not isinstance(raw, dict):
            continue
        layer_id = int(raw["layer"]) if raw.get("layer") is not None else None
        x_mil, x_mm = _mil_pair(raw.get("x"))
        y_mil, y_mm = _mil_pair(raw.get("y"))
        width_mil, width_mm = _mil_pair(raw.get("width"))
        height_mil, height_mm = _mil_pair(raw.get("height"))
        hole_diameter_mil, hole_diameter_mm = _mil_pair(raw.get("hole_diameter"))
        hole_height_mil, hole_height_mm = _mil_pair(raw.get("hole_height"))
        shape_type = raw.get("shape_type")
        # Some EasyEDA builds report one pad dimension in millimetres while
        # the other stays in mil (ELLIPSE pads and OVAL slot pads).  Repair
        # only impossible geometry (pad cannot contain its own hole) and only
        # when the converted aspect ratio stays plausible.
        width_mil, height_mil = _repair_pad_units(
            width_mil, height_mil, hole_diameter_mil, hole_height_mil
        )
        if width_mil is not None:
            width_mm = _round(mil_to_mm(float(width_mil)))
        if height_mil is not None:
            height_mm = _round(mil_to_mm(float(height_mil)))
        parent_id = raw.get("parent_component_id")
        parent = component_by_id.get(str(parent_id)) if parent_id else None
        pads.append(
            {
                "id": str(raw.get("id", "")),
                "number": raw.get("number") or "",
                "net": raw.get("net") or "",
                "layer": layer_id,
                "layer_name": (layer_by_id.get(layer_id) or {}).get("name"),
                "parent_component_id": str(parent_id) if parent_id else None,
                "component_designator": (parent or {}).get("designator"),
                "x_mil": x_mil,
                "y_mil": y_mil,
                "x_mm": x_mm,
                "y_mm": y_mm,
                "width_mil": width_mil,
                "height_mil": height_mil,
                "width_mm": width_mm,
                "height_mm": height_mm,
                "rotation_deg": _round(_number(raw.get("rotation"))),
                "shape_type": shape_type,
                "pad_type": raw.get("pad_type") or "NORMAL",
                "plated": bool(raw.get("plated", False)),
                "through_hole": layer_id == 12,
                "hole_type": raw.get("hole_type"),
                "hole_diameter_mil": hole_diameter_mil,
                "hole_diameter_mm": hole_diameter_mm,
                "hole_height_mil": hole_height_mil,
                "hole_height_mm": hole_height_mm,
                "locked": bool(raw.get("locked", False)),
            }
        )
    return pads


def _normalise_lines(snapshot: DesignSnapshot, layer_by_id: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    for raw in snapshot.lines:
        if not isinstance(raw, dict):
            continue
        layer_id = int(raw["layer"]) if raw.get("layer") is not None else None
        x1_mil, x1_mm = _mil_pair(raw.get("x1"))
        y1_mil, y1_mm = _mil_pair(raw.get("y1"))
        x2_mil, x2_mm = _mil_pair(raw.get("x2"))
        y2_mil, y2_mm = _mil_pair(raw.get("y2"))
        width_mil, width_mm = _mil_pair(raw.get("width"))
        length_mil = None
        length_mm = None
        if None not in (x1_mil, y1_mil, x2_mil, y2_mil):
            value = math.hypot(float(x2_mil) - float(x1_mil), float(y2_mil) - float(y1_mil))
            length_mil = _round(value)
            length_mm = _round(mil_to_mm(value))
        lines.append(
            {
                "id": str(raw.get("id", "")),
                "net": raw.get("net") or "",
                "layer": layer_id,
                "layer_name": (layer_by_id.get(layer_id) or {}).get("name"),
                "x1_mil": x1_mil,
                "y1_mil": y1_mil,
                "x1_mm": x1_mm,
                "y1_mm": y1_mm,
                "x2_mil": x2_mil,
                "y2_mil": y2_mil,
                "x2_mm": x2_mm,
                "y2_mm": y2_mm,
                "width_mil": width_mil,
                "width_mm": width_mm,
                "length_mil": length_mil,
                "length_mm": length_mm,
                "locked": bool(raw.get("locked", False)),
            }
        )
    return lines


def _arc_length_mil(chord_mil: float | None, angle_deg: float | None) -> float | None:
    if chord_mil is None:
        return None
    if angle_deg is None or abs(angle_deg) <= 1e-9:
        return chord_mil
    theta = math.radians(abs(angle_deg))
    if theta >= 2 * math.pi or theta <= 0:
        return chord_mil
    half_sin = math.sin(theta / 2)
    if half_sin <= 1e-12:
        return chord_mil
    radius = chord_mil / (2 * half_sin)
    return radius * theta


def _normalise_arcs(snapshot: DesignSnapshot, layer_by_id: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    arcs: list[dict[str, Any]] = []
    for raw in snapshot.arcs:
        if not isinstance(raw, dict):
            continue
        layer_id = int(raw["layer"]) if raw.get("layer") is not None else None
        x1_mil, x1_mm = _mil_pair(raw.get("x1"))
        y1_mil, y1_mm = _mil_pair(raw.get("y1"))
        x2_mil, x2_mm = _mil_pair(raw.get("x2"))
        y2_mil, y2_mm = _mil_pair(raw.get("y2"))
        width_mil, width_mm = _mil_pair(raw.get("width"))
        angle_deg = _round(_number(raw.get("angle")))
        chord_mil = None
        if None not in (x1_mil, y1_mil, x2_mil, y2_mil):
            chord_mil = math.hypot(float(x2_mil) - float(x1_mil), float(y2_mil) - float(y1_mil))
        arc_length = _arc_length_mil(chord_mil, angle_deg)
        arcs.append(
            {
                "id": str(raw.get("id", "")),
                "net": raw.get("net") or "",
                "layer": layer_id,
                "layer_name": (layer_by_id.get(layer_id) or {}).get("name"),
                "x1_mil": x1_mil,
                "y1_mil": y1_mil,
                "x1_mm": x1_mm,
                "y1_mm": y1_mm,
                "x2_mil": x2_mil,
                "y2_mil": y2_mil,
                "x2_mm": x2_mm,
                "y2_mm": y2_mm,
                "width_mil": width_mil,
                "width_mm": width_mm,
                "angle_deg": angle_deg,
                "length_mil": _round(arc_length),
                "length_mm": _round(mil_to_mm(arc_length)) if arc_length is not None else None,
                "locked": bool(raw.get("locked", False)),
            }
        )
    return arcs


def _normalise_polylines(snapshot: DesignSnapshot, layer_by_id: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    polylines: list[dict[str, Any]] = []
    for raw in snapshot.polylines:
        if not isinstance(raw, dict):
            continue
        layer_id = int(raw["layer"]) if raw.get("layer") is not None else None
        width_mil, width_mm = _mil_pair(raw.get("width"))
        path = _normalise_path(raw.get("path"))
        polylines.append(
            {
                "id": str(raw.get("id", "")),
                "net": raw.get("net") or "",
                "layer": layer_id,
                "layer_name": (layer_by_id.get(layer_id) or {}).get("name") or raw.get("layer_name"),
                "width_mil": width_mil,
                "width_mm": width_mm,
                "locked": bool(raw.get("locked", False)),
                **path,
            }
        )
    return polylines


def _normalise_pours(snapshot: DesignSnapshot, layer_by_id: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    pours: list[dict[str, Any]] = []
    for raw in snapshot.pours:
        if not isinstance(raw, dict):
            continue
        layer_id = int(raw["layer"]) if raw.get("layer") is not None else None
        width_mil, width_mm = _mil_pair(raw.get("width"))
        outline = _normalise_path(raw.get("outline"))
        fills: list[dict[str, Any]] = []
        for raw_fill in raw.get("fills") or []:
            if not isinstance(raw_fill, dict):
                continue
            fill_width_mil, fill_width_mm = _mil_pair(raw_fill.get("line_width"))
            fill_path = _normalise_path(raw_fill.get("path"))
            fills.append(
                {
                    "filled": bool(raw_fill.get("fill")),
                    "line_width_mil": fill_width_mil,
                    "line_width_mm": fill_width_mm,
                    **fill_path,
                }
            )
        pours.append(
            {
                "id": str(raw.get("id", "")),
                "net": raw.get("net") or "",
                "layer": layer_id,
                "layer_name": (layer_by_id.get(layer_id) or {}).get("name") or raw.get("layer_name"),
                "name": raw.get("name") or "",
                "width_mil": width_mil,
                "width_mm": width_mm,
                "priority": raw.get("priority"),
                "fill_method": raw.get("fill_method"),
                "keep_island": bool(raw.get("keep_island", False)),
                "has_fill": any(fill["filled"] for fill in fills),
                "fills": fills,
                "locked": bool(raw.get("locked", False)),
                "outline": outline["path"],
                "outline_unit": outline["path_unit"],
                "outline_points_mil": outline["points_mil"],
                "outline_points_mm": outline["points_mm"],
                "outline_bbox_mil": outline["bbox_mil"],
                "outline_bbox_mm": outline["bbox_mm"],
            }
        )
    return pours


def _normalise_vias(snapshot: DesignSnapshot) -> list[dict[str, Any]]:
    vias: list[dict[str, Any]] = []
    for raw in snapshot.vias:
        if not isinstance(raw, dict):
            continue
        x_mil, x_mm = _mil_pair(raw.get("x"))
        y_mil, y_mm = _mil_pair(raw.get("y"))
        hole_mil, hole_mm = _mil_pair(raw.get("hole_diameter"))
        diameter_mil, diameter_mm = _mil_pair(raw.get("diameter"))
        vias.append(
            {
                "id": str(raw.get("id", "")),
                "net": raw.get("net") or "",
                "x_mil": x_mil,
                "y_mil": y_mil,
                "x_mm": x_mm,
                "y_mm": y_mm,
                "hole_diameter_mil": hole_mil,
                "hole_diameter_mm": hole_mm,
                "diameter_mil": diameter_mil,
                "diameter_mm": diameter_mm,
                "locked": bool(raw.get("locked", False)),
            }
        )
    return vias


def _normalise_board(snapshot: DesignSnapshot) -> dict[str, Any]:
    polygons: list[dict[str, Any]] = []
    all_points_mil: list[dict[str, float]] = []
    all_points_mm: list[dict[str, float]] = []
    for raw_polygon in snapshot.board_outline:
        raw_points = [
            {"x": float(point["x"]), "y": float(point["y"])}
            for point in (raw_polygon or [])
            if isinstance(point, dict) and point.get("x") is not None and point.get("y") is not None
        ]
        points_mil, points_mm = _points_with_units(raw_points)
        all_points_mil.extend(points_mil)
        all_points_mm.extend(points_mm)
        polygons.append(
            {
                "points_mil": points_mil,
                "points_mm": points_mm,
                "bbox_mil": _bbox(points_mil, "mil"),
                "bbox_mm": _bbox(points_mm, "mm"),
                "point_count": len(points_mil),
            }
        )
    bbox_mil = _bbox(all_points_mil, "mil")
    bbox_mm = _bbox(all_points_mm, "mm")
    return {
        "outline_polygons": polygons,
        "bbox_mil": bbox_mil,
        "bbox_mm": bbox_mm,
        "width_mil": bbox_mil["width"] if bbox_mil else None,
        "height_mil": bbox_mil["height"] if bbox_mil else None,
        "width_mm": bbox_mm["width"] if bbox_mm else None,
        "height_mm": bbox_mm["height"] if bbox_mm else None,
        "bbox_source": "board_outline" if bbox_mil else "none",
    }


def _normalise_nets(
    snapshot: DesignSnapshot,
    pads: list[dict[str, Any]],
    lines: list[dict[str, Any]],
    arcs: list[dict[str, Any]],
    pours: list[dict[str, Any]],
    vias: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    known: dict[str, dict[str, Any]] = {}
    for raw in snapshot.nets:
        if isinstance(raw, dict) and raw.get("name"):
            known[str(raw["name"])] = {
                "name": str(raw["name"]),
                "color": raw.get("color"),
                "api_length": raw.get("length"),
            }
    for rows in (pads, lines, arcs, pours, vias):
        for row in rows:
            name = str(row.get("net") or "")
            if name and name not in known:
                known[name] = {"name": name, "color": None, "api_length": None}

    stats: dict[str, dict[str, float | int]] = {
        name: {"pad_count": 0, "track_count": 0, "pour_count": 0, "via_count": 0, "track_length_mil": 0.0}
        for name in known
    }
    for pad in pads:
        name = str(pad.get("net") or "")
        if name:
            stats[name]["pad_count"] += 1
    for row in lines:
        name = str(row.get("net") or "")
        if name:
            stats[name]["track_count"] += 1
            stats[name]["track_length_mil"] += float(row.get("length_mil") or 0)
    for row in arcs:
        name = str(row.get("net") or "")
        if name:
            stats[name]["track_count"] += 1
            stats[name]["track_length_mil"] += float(row.get("length_mil") or 0)
    for pour in pours:
        name = str(pour.get("net") or "")
        if name:
            stats[name]["pour_count"] += 1
    for via in vias:
        name = str(via.get("net") or "")
        if name:
            stats[name]["via_count"] += 1

    result: list[dict[str, Any]] = []
    for name in sorted(known):
        item = dict(known[name])
        stat = stats[name]
        item.update(
            {
                "pad_count": stat["pad_count"],
                "track_count": stat["track_count"],
                "pour_count": stat["pour_count"],
                "via_count": stat["via_count"],
                "track_length_mil": _round(float(stat["track_length_mil"])),
                "track_length_mm": _round(mil_to_mm(float(stat["track_length_mil"]))),
            }
        )
        result.append(item)
    return result


def _format_validation_meta(format_validation: Any) -> dict[str, Any]:
    if format_validation is None:
        return {"status": "skipped", "files": []}
    records = list(format_validation) if isinstance(format_validation, list) else []
    legacy = any(record.get("legacy_compatibility") for record in records)
    tolerated = [
        {
            "file": record.get("file"),
            "errors": record.get("tolerated_errors"),
            "reason": record.get("tolerated_reason"),
        }
        for record in records
        if record.get("tolerated")
    ]
    return {
        "status": "legacy_compatible" if legacy else ("ok" if records else "no_source_files"),
        "files": records,
        "tolerated_documents": tolerated,
    }


def _collect_warnings(
    snapshot: DesignSnapshot,
    layers: list[dict[str, Any]],
    components: list[dict[str, Any]],
    pads: list[dict[str, Any]],
    lines: list[dict[str, Any]],
    board: dict[str, Any],
    stackup: dict[str, Any],
) -> list[str]:
    warnings: list[str] = []
    layer_ids = {layer["id"] for layer in layers if layer["id"] is not None}
    if not layers:
        warnings.append("CLI 未返回任何图层信息，后续风险评估无法按层分析。")
    if not stackup.get("layers"):
        warnings.append("CLI 未返回叠层信息，介质厚度和介电常数不可用。")
    if not board.get("outline_polygons"):
        warnings.append("CLI 未返回板框轮廓，坐标边界校验不可用。")
    missing_component_coordinates = [
        component.get("designator") or component.get("id")
        for component in components
        if component.get("x_mil") is None or component.get("y_mil") is None
    ]
    if missing_component_coordinates:
        warnings.append(
            f"有 {len(missing_component_coordinates)} 个元件缺少坐标: {missing_component_coordinates[:5]}"
        )
    missing_pad_coordinates = [pad.get("id") for pad in pads if pad.get("x_mil") is None or pad.get("y_mil") is None]
    if missing_pad_coordinates:
        warnings.append(f"有 {len(missing_pad_coordinates)} 个焊盘缺少坐标: {missing_pad_coordinates[:5]}")
    unknown_pad_layers = sorted(
        {
            int(pad["layer"])
            for pad in pads
            if pad.get("layer") is not None and int(pad["layer"]) not in layer_ids
        }
    )
    if unknown_pad_layers:
        warnings.append(f"焊盘引用了未返回的图层 ID: {unknown_pad_layers[:10]}")
    unknown_line_layers = sorted(
        {
            int(line["layer"])
            for line in lines
            if line.get("layer") is not None and int(line["layer"]) not in layer_ids
        }
    )
    if unknown_line_layers:
        warnings.append(f"走线引用了未返回的图层 ID: {unknown_line_layers[:10]}")
    if snapshot.drc.get("state") == "error":
        warnings.append(f"DRC 读取失败: {snapshot.drc.get('error')}")
    return warnings


def normalize_snapshot(
    snapshot: DesignSnapshot,
    *,
    project_file: str,
    format_validation: Any = None,
    include_drc: bool = False,
    extra_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convert a raw CLI snapshot into the stable project-loader JSON schema.

    The EDA bridge reports coordinates and line widths in **mil**.  This
    function keeps the original mil values and adds millimetre values using
    the exact conversion ``1 mil = 0.0254 mm``.  Consumers should use the
    explicit ``*_mil`` / ``*_mm`` fields instead of guessing units.
    """

    layers, layer_by_id, stackup = _normalise_layers(snapshot)
    components, component_by_id = _normalise_components(snapshot, layer_by_id)
    pads = _normalise_pads(snapshot, layer_by_id, component_by_id)
    lines = _normalise_lines(snapshot, layer_by_id)
    arcs = _normalise_arcs(snapshot, layer_by_id)
    polylines = _normalise_polylines(snapshot, layer_by_id)
    pours = _normalise_pours(snapshot, layer_by_id)
    vias = _normalise_vias(snapshot)
    nets = _normalise_nets(snapshot, pads, lines, arcs, pours, vias)
    board = _normalise_board(snapshot)

    meta = dict(snapshot.extraction_meta or {})
    meta.update(
        {
            "schema": SCHEMA_ID,
            "schema_version": SCHEMA_VERSION,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "project_file": str(project_file),
            "source": "lceda-pro CLI + js/extract_snapshot.js",
            "format_validation": _format_validation_meta(format_validation),
            "units": {
                "coordinate_source": "mil",
                "coordinate_outputs": ["mil", "mm"],
                "length_source": "mil",
                "conversion": "mm = mil * 0.0254",
            },
            "drc_requested": bool(include_drc),
        }
    )
    if extra_meta:
        meta.update(extra_meta)

    warnings = _collect_warnings(snapshot, layers, components, pads, lines, board, stackup)
    counts = {
        "layers": len(layers),
        "copper_layers": sum(1 for layer in layers if layer["is_copper"] and layer["active"]),
        "nets": len(nets),
        "components": len(components),
        "pads": len(pads),
        "tracks": len(lines) + len(arcs),
        "track_lines": len(lines),
        "track_arcs": len(arcs),
        "polylines": len(polylines),
        "pours": len(pours),
        "vias": len(vias),
    }
    return {
        "schema": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "meta": meta,
        "project": dict(snapshot.project or {}),
        "pcb": dict(snapshot.pcb or {}),
        "board": board,
        "layers": layers,
        "stackup": stackup,
        "nets": nets,
        "components": components,
        "pads": pads,
        "tracks": {
            "lines": lines,
            "arcs": arcs,
            "polylines": polylines,
            "counts": {"lines": len(lines), "arcs": len(arcs), "polylines": len(polylines)},
        },
        "pours": pours,
        "vias": vias,
        "drc": dict(snapshot.drc or {}),
        "counts": counts,
        "warnings": warnings,
    }
