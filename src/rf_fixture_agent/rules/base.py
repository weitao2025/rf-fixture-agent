from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Iterable

from ..domain.geometry import (
    parallel_overlap,
    point_in_polygon,
    point_to_polygon_distance,
    sample_segment,
    source_to_polygons,
)
from ..domain.models import DesignSnapshot
from ..domain.units import mil_to_mm


def net_role(name: str, board_profile: dict[str, Any], rules: dict[str, Any]) -> str:
    roles = net_roles(name, board_profile, rules)
    for role in ("ground", "rf", "power", "high_current"):
        if role in roles:
            return role
    return "other"


def net_roles(name: str, board_profile: dict[str, Any], rules: dict[str, Any]) -> set[str]:
    """Return all roles a net belongs to.

    A board profile may declare either ``role: high_current`` or
    ``roles: [power, high_current]``.  Regex-based defaults are also applied
    so boards without an explicit profile still work.
    """

    configured = ((board_profile.get("nets") or {}).get(name) or {})
    roles: set[str] = set()
    if configured.get("role"):
        roles.add(str(configured["role"]))
    roles.update(str(role) for role in (configured.get("roles") or []) if role)
    net_classes = rules.get("net_classes") or {}
    for role, key in (
        ("ground", "ground_regex"),
        ("rf", "rf_regex"),
        ("power", "power_regex"),
        ("high_current", "high_current_regex"),
    ):
        pattern = net_classes.get(key)
        if pattern and re.search(pattern, name):
            roles.add(role)
    # A board profile can explicitly opt a net out of a regex-inferred role
    # (for example an NFC coil named ANT that is not a 50-ohm RF feed).
    excluded = {str(role) for role in (configured.get("exclude_roles") or []) if role}
    if excluded:
        roles -= excluded
    return roles


def nets_by_role(snapshot: DesignSnapshot, board_profile: dict[str, Any], rules: dict[str, Any], role: str) -> list[str]:
    return [
        name
        for name in sorted(snapshot.net_names)
        if role in net_roles(name, board_profile, rules)
    ]


def frequency_mhz(net: str, board_profile: dict[str, Any]) -> float | None:
    cfg = (board_profile.get("nets") or {}).get(net) or {}
    value = cfg.get("frequency_mhz")
    if value is None:
        value = board_profile.get("default_frequency_mhz")
    return float(value) if value is not None else None


def is_test_pad(pad: dict[str, Any], config: Any) -> bool:
    """Identify test pads from pad type, reference designator or profile."""

    if str(pad.get("pad_type", "")).upper() == "TEST":
        return True
    number = str(pad.get("number", "")).upper()
    if re.fullmatch(r"TP\d+", number):
        return True
    configured = config.board_profile.get("test_points") or {}
    return number in {str(key).upper() for key in configured}


def port_objects(snapshot: DesignSnapshot, config: Any) -> list[dict[str, Any]]:
    """Collect real RF/test port objects (pads and connector components)."""

    ports: list[dict[str, Any]] = []
    configured = set((config.board_profile.get("ports") or {}).keys())
    configured_upper = {str(name).upper() for name in configured}
    # A bare J<number> pad is only treated as an RF/test port when it sits on
    # an RF net (or is explicitly declared in the board profile).  Generic
    # MCU/PC boards use J1..Jxx for headers and connectors; treating every one
    # of them as a test port produced hundreds of port-isolation false alarms.
    rf_nets = set(nets_by_role(snapshot, config.board_profile, config.rules, "rf"))
    for pad in snapshot.pads:
        number = str(pad.get("number", "")).upper()
        pad_net = str(pad.get("net", ""))
        is_rf_j_pad = bool(re.fullmatch(r"J\d+", number)) and pad_net in rf_nets
        if number in configured_upper or is_rf_j_pad:
            ports.append(
                {
                    "id": str(pad.get("id")),
                    "label": number,
                    "net": str(pad.get("net", "")),
                    "layer": int(pad.get("layer") or 1),
                    "x": mil_to_mm(float(pad["x"])),
                    "y": mil_to_mm(float(pad["y"])),
                    "radius": max(float(pad.get("width") or 0), float(pad.get("height") or 0)) / 2.0 * 0.0254,
                    "kind": "PAD",
                }
            )
    for component in snapshot.components:
        designator = str(component.get("designator", "")).upper()
        footprint = str(component.get("footprint", "")).upper()
        footprint_connector = any(token in footprint for token in ("U.FL", "MMCX", "BNC"))
        if "SMA" in footprint:
            # "SMA" is both a coaxial connector and a DO-214 diode package
            # (e.g. SMA_L4.3-W2.6-LS5.2 on motherboards).  Only treat it as an
            # RF port for connector-like designators or SMA-K/J style
            # connector footprints.
            connector_designator = bool(
                re.match(r"^(J|CN|CON|P|XP|X|RF|SMA|ANT)\d", designator)
            )
            connector_footprint = bool(
                re.search(r"SMA[-_](K|J|R|E|F|M|EDGE|PCB)", footprint)
            )
            if connector_designator or connector_footprint:
                footprint_connector = True
        if designator in configured_upper or footprint_connector:
            ports.append(
                {
                    "id": str(component.get("id")),
                    "label": designator,
                    "net": "",
                    "layer": int(component.get("layer") or 1),
                    "x": mil_to_mm(float(component["x"])),
                    "y": mil_to_mm(float(component["y"])),
                    "radius": 1.0,
                    "kind": "COMPONENT",
                }
            )
    unique: dict[tuple[str, int, int], dict[str, Any]] = {}
    for port in ports:
        unique[(port["label"], round(port["x"], 2), round(port["y"], 2))] = port
    return list(unique.values())


def board_bbox_mm(snapshot: DesignSnapshot) -> tuple[float, float, float, float] | None:
    # Only a real board outline defines the board edge.  ``board_bbox_mil``
    # falls back to the pad extents when no outline exists (useful for rough
    # action prechecks), but using that as the board edge turns every pad into
    # a negative edge-clearance violation.  Without an outline the edge checks
    # are skipped and MISSING_BOARD_OUTLINE is reported as a data gap.
    if not snapshot.board_outline:
        return None
    bbox = snapshot.board_bbox_mil
    if not bbox:
        return None
    return tuple(mil_to_mm(value) for value in bbox)  # type: ignore[return-value]


def stackup_epsilon(board_profile: dict[str, Any], snapshot: DesignSnapshot) -> float:
    # Prefer the real stackup returned by the EDA; fall back to a documented
    # value only when the API did not expose it.
    stackup = snapshot.stackup or {}
    if isinstance(stackup, dict):
        layers = stackup.get("layers") if isinstance(stackup.get("layers"), list) else []
        candidates: list[tuple[float, float]] = []
        for layer in layers:
            if not isinstance(layer, dict):
                continue
            value = layer.get("permittivity")
            thickness = layer.get("thickness") or 0.0
            if value:
                try:
                    candidates.append((float(thickness), float(value)))
                except (TypeError, ValueError):
                    pass
        if candidates:
            # The thickest dielectric dominates the effective wavelength;
            # solder-mask layers are typically thin and should not win.
            candidates.sort(reverse=True)
            return candidates[0][1]
        value = stackup.get("permittivity")
        if value:
            try:
                return float(value)
            except (TypeError, ValueError):
                pass
    value = board_profile.get("default_permittivity")
    return float(value) if value else 4.5


def stackup_rows(snapshot: DesignSnapshot) -> list[dict[str, Any]]:
    """Return normalized stack-up rows with millimetre thicknesses.

    The EDA extractor returns the raw stack-up in mils, while the loader
    normalizer returns explicit ``thickness_mm`` fields.  Both shapes are
    accepted so the risk engine behaves identically for a live snapshot and a
    saved loader JSON.
    """

    raw = snapshot.stackup or {}
    if not isinstance(raw, dict):
        return []
    unit = str(raw.get("unit") or "mil").lower()
    rows: list[dict[str, Any]] = []
    for index, row in enumerate(raw.get("layers") or []):
        if not isinstance(row, dict):
            continue
        thickness_mm = row.get("thickness_mm")
        if thickness_mm is None:
            raw_thickness = row.get("thickness")
            if raw_thickness is None:
                raw_thickness = row.get("thickness_raw")
            try:
                value = float(raw_thickness or 0.0)
            except (TypeError, ValueError):
                value = 0.0
            thickness_mm = value if unit == "mm" else value * 0.0254
        layer_id = row.get("layer_id", row.get("layerId"))
        kind = row.get("kind")
        layer_type = row.get("layer_type", row.get("layerType"))
        if not kind:
            text = str(layer_type or "").upper()
            kind = "copper" if text in {"TOP", "BOTTOM", "SIGNAL", "INNER", "COPPER"} else (
                "dielectric" if text in {"SUBSTRATE", "DIELECTRIC", "CORE", "PREPREG"} else "other"
            )
        permittivity = row.get("permittivity")
        try:
            permittivity_value = float(permittivity) if permittivity is not None else None
        except (TypeError, ValueError):
            permittivity_value = None
        z_index = row.get("z_index", row.get("zIndex", index))
        try:
            z_value = float(z_index)
        except (TypeError, ValueError):
            z_value = float(index)
        rows.append(
            {
                "layer_id": int(layer_id) if layer_id is not None else None,
                "kind": str(kind or "other").lower(),
                "thickness_mm": max(0.0, float(thickness_mm or 0.0)),
                "permittivity": permittivity_value,
                "z_index": z_value,
            }
        )
    return rows


def stackup_is_usable(snapshot: DesignSnapshot) -> bool:
    """True when the stack-up can support a first-order impedance estimate."""

    rows = stackup_rows(snapshot)
    copper = [row for row in rows if row["kind"] == "copper" and row["layer_id"] is not None]
    dielectric = [
        row
        for row in rows
        if row["kind"] == "dielectric"
        and row.get("thickness_mm", 0.0) > 0
        and row.get("permittivity", 0.0) is not None
        and float(row.get("permittivity") or 0.0) > 0
    ]
    return len(copper) >= 2 and bool(dielectric)


def _ground_net(name: Any) -> bool:
    return str(name or "").upper() in {"GND", "AGND", "PGND", "DGND", "EARTH", "SHIELD", "VSS"}


def layer_has_ground_geometry(snapshot: DesignSnapshot, layer_id: int) -> bool:
    """Whether a copper layer contains any explicit GND copper object."""

    for collection, key in (
        (snapshot.pours, "layer"),
        (snapshot.pads, "layer"),
        (snapshot.lines, "layer"),
        (snapshot.arcs, "layer"),
    ):
        for item in collection:
            try:
                item_layer = int(item.get(key) or 0)
            except (TypeError, ValueError):
                continue
            if item_layer == int(layer_id) and _ground_net(item.get("net")):
                return True
    return False


def ordered_copper_layers(snapshot: DesignSnapshot) -> list[int]:
    """Return copper layer IDs in stack-up order, falling back to layer order."""

    rows = stackup_rows(snapshot)
    ordered = [
        int(row["layer_id"])
        for row in sorted(rows, key=lambda item: item["z_index"])
        if row["kind"] == "copper" and row.get("layer_id") is not None
    ]
    if ordered:
        return ordered
    return [
        int(layer["id"])
        for layer in snapshot.layers
        if layer.get("kind") == "copper" and layer.get("id") is not None
    ]


def reference_plane_candidates(snapshot: DesignSnapshot, signal_layer: int) -> list[dict[str, Any]]:
    """Find adjacent GND-bearing copper layers usable as reference planes.

    The rule engine only treats a neighbouring copper layer as a reference
    when that layer actually contains a GND pour, pad, line or arc.  This
    prevents a signal layer from being mistaken for a reference plane while
    still allowing a normal bottom-plane microstrip stack-up.
    """

    rows = stackup_rows(snapshot)
    copper_ids = ordered_copper_layers(snapshot)
    if not copper_ids:
        return []
    if signal_layer not in copper_ids:
        return []
    signal_index = copper_ids.index(signal_layer)
    row_by_id = {row["layer_id"]: row for row in rows if row.get("layer_id") is not None}
    candidates: list[dict[str, Any]] = []
    for neighbor_index in (signal_index - 1, signal_index + 1):
        if neighbor_index < 0 or neighbor_index >= len(copper_ids):
            continue
        neighbor_id = copper_ids[neighbor_index]
        if not layer_has_ground_geometry(snapshot, neighbor_id):
            continue
        signal_row = row_by_id.get(signal_layer)
        neighbor_row = row_by_id.get(neighbor_id)
        if not signal_row or not neighbor_row:
            continue
        low_z, high_z = sorted((signal_row["z_index"], neighbor_row["z_index"]))
        dielectric_rows = [
            row
            for row in rows
            if row["kind"] == "dielectric" and low_z < row["z_index"] < high_z
        ]
        thickness = sum(float(row.get("thickness_mm") or 0.0) for row in dielectric_rows)
        weighted = [
            (float(row["permittivity"]), float(row.get("thickness_mm") or 0.0))
            for row in dielectric_rows
            if row.get("permittivity") is not None and float(row.get("permittivity") or 0.0) > 0
        ]
        permittivity = (
            sum(value * weight for value, weight in weighted) / sum(weight for _, weight in weighted)
            if weighted and sum(weight for _, weight in weighted) > 0
            else None
        )
        if thickness <= 0 or permittivity is None:
            continue
        candidates.append(
            {
                "layer_id": neighbor_id,
                "thickness_mm": thickness,
                "permittivity": permittivity,
                "side": "below" if neighbor_index > signal_index else "above",
            }
        )
    return candidates


def layer_relation(layer_a: int | None, layer_b: int | None, copper_layers: list[int]) -> str:
    if layer_a == layer_b:
        return "same"
    if layer_a is None or layer_b is None:
        return "unknown"
    ordered = sorted(copper_layers)
    if layer_a in ordered and layer_b in ordered:
        if abs(ordered.index(layer_a) - ordered.index(layer_b)) == 1:
            return "adjacent"
    return "far"


def _segment_mm(segment: dict[str, Any]) -> tuple[float, float, float, float]:
    return tuple(float(v) for v in segment["segment"])  # type: ignore[return-value]


def parallel_candidates(
    segments_a: Iterable[dict[str, Any]],
    segments_b: Iterable[dict[str, Any]],
    *,
    max_edge_gap_mm: float,
    min_parallel_length_mm: float,
    angle_tol_deg: float,
    copper_layers: list[int] | None = None,
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    copper_layers = copper_layers or [1, 2]
    b_list = list(segments_b)
    if not b_list:
        return result
    a_list = list(segments_a)
    if not a_list:
        return result
    # Spatial grid over B so large boards (tens of thousands of segments per
    # net) do not pay O(Na * Nb) full overlap checks.  A candidate pair must
    # have bounding boxes within reach = gap + (w_a + w_b) / 2 on both axes.
    max_width = 0.0
    for item in list(a_list) + b_list:
        width = float(item.get("width_mm") or 0.0)
        if width > max_width:
            max_width = width
    reach_max = max_edge_gap_mm + max_width + 1e-6
    cell = max(5.0, reach_max)
    grid: dict[tuple[int, int], list[tuple[dict[str, Any], tuple[float, float, float, float], float, float, float, float, float]]] = {}
    for b in b_list:
        seg_b = _segment_mm(b)
        width_b = float(b.get("width_mm") or 0.0)
        item = (
            b,
            seg_b,
            min(seg_b[0], seg_b[2]),
            max(seg_b[0], seg_b[2]),
            min(seg_b[1], seg_b[3]),
            max(seg_b[1], seg_b[3]),
            width_b,
        )
        for gx in range(math.floor(item[2] / cell), math.floor(item[3] / cell) + 1):
            for gy in range(math.floor(item[4] / cell), math.floor(item[5] / cell) + 1):
                grid.setdefault((gx, gy), []).append(item)

    for a in a_list:
        seg_a = _segment_mm(a)
        width_a = float(a.get("width_mm") or 0.0)
        reach = max_edge_gap_mm + (width_a + max_width) / 2.0 + 1e-6
        ax0, ax1 = min(seg_a[0], seg_a[2]), max(seg_a[0], seg_a[2])
        ay0, ay1 = min(seg_a[1], seg_a[3]), max(seg_a[1], seg_a[3])
        rx0, rx1, ry0, ry1 = ax0 - reach, ax1 + reach, ay0 - reach, ay1 + reach
        seen: set[int] = set()
        for gx in range(math.floor(rx0 / cell), math.floor(rx1 / cell) + 1):
            for gy in range(math.floor(ry0 / cell), math.floor(ry1 / cell) + 1):
                for item in grid.get((gx, gy), ()):
                    if id(item[0]) in seen:
                        continue
                    seen.add(id(item[0]))
                    b, seg_b, bx0, bx1, by0, by1, width_b = item
                    if a.get("id") == b.get("id"):
                        continue
                    if bx1 < rx0 or bx0 > rx1 or by1 < ry0 or by0 > ry1:
                        continue
                    overlap, center = parallel_overlap(seg_a, seg_b, angle_tol_deg=angle_tol_deg)
                    if overlap < min_parallel_length_mm:
                        continue
                    edge_gap = center - (width_a + width_b) / 2.0
                    if edge_gap > max_edge_gap_mm:
                        continue
                    mid = (
                        (seg_a[0] + seg_a[2] + seg_b[0] + seg_b[2]) / 4.0,
                        (seg_a[1] + seg_a[3] + seg_b[1] + seg_b[3]) / 4.0,
                    )
                    result.append(
                        {
                            "a": a,
                            "b": b,
                            "parallel_length_mm": overlap,
                            "center_distance_mm": center,
                            "edge_gap_mm": max(0.0, edge_gap),
                            "midpoint_mm": mid,
                            "layer_relation": layer_relation(a.get("layer"), b.get("layer"), copper_layers),
                        }
                    )
    return result


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def severity_from_score(score: float, rules: dict[str, Any]) -> str:
    scoring = rules.get("scoring") or {}
    if score <= float(scoring.get("info_max", 19)):
        return "INFO"
    if score <= float(scoring.get("low_max", 39)):
        return "LOW"
    if score <= float(scoring.get("medium_max", 59)):
        return "MEDIUM"
    if score <= float(scoring.get("high_max", 79)):
        return "HIGH"
    return "CRITICAL"


def pour_polygons(pour: dict[str, Any]) -> tuple[list[list[tuple[float, float]]], bool]:
    """Return real copper fill polygons when available, else outline polygons.

    The second return value is True when real fill data was used.
    """

    fills = pour.get("fills") or []
    polygons: list[list[tuple[float, float]]] = []
    for fill in fills:
        if isinstance(fill, dict) and fill.get("fill", True):
            path = fill.get("path")
            polygons.extend(source_to_polygons(path))
    if polygons:
        return polygons, True
    return source_to_polygons(pour.get("outline")), False


def ground_geometry(snapshot: DesignSnapshot) -> dict[str, Any]:
    """Collect real ground copper objects in mm for the return-path rule."""

    pours: list[dict[str, Any]] = []
    for pour in snapshot.pours:
        if net_role(pour.get("net", ""), {}, {}) != "ground" and str(pour.get("net", "")).upper() not in {"GND", "AGND", "PGND", "DGND", "VSS"}:
            continue
        polygons, real_fill = pour_polygons(pour)
        if polygons:
            pours.append(
                {
                    "id": str(pour.get("id")),
                    "layer": int(pour.get("layer") or 0),
                    "polygons": polygons,
                    "real_fill": real_fill,
                }
            )
    pads = [
        {
            "id": str(pad.get("id")),
            "layer": int(pad.get("layer") or 0),
            "x": mil_to_mm(float(pad["x"])),
            "y": mil_to_mm(float(pad["y"])),
            "radius": max(float(pad.get("width") or 0), float(pad.get("height") or 0)) / 2.0 * 0.0254,
        }
        for pad in snapshot.pads
        if str(pad.get("net", "")).upper() in {"GND", "AGND", "PGND", "DGND", "VSS"}
    ]
    lines = []
    for line in snapshot.lines:
        if str(line.get("net", "")).upper() not in {"GND", "AGND", "PGND", "DGND", "VSS"}:
            continue
        lines.append(
            {
                "id": str(line.get("id")),
                "layer": int(line.get("layer") or 0),
                "segment": (
                    mil_to_mm(float(line["x1"])),
                    mil_to_mm(float(line["y1"])),
                    mil_to_mm(float(line["x2"])),
                    mil_to_mm(float(line["y2"])),
                ),
                "width_mm": mil_to_mm(float(line.get("width") or 0)),
            }
        )
    vias = [
        {
            "id": str(via.get("id")),
            "x": mil_to_mm(float(via["x"])),
            "y": mil_to_mm(float(via["y"])),
        }
        for via in snapshot.vias
        if str(via.get("net", "")).upper() in {"GND", "AGND", "PGND", "DGND", "VSS"}
    ]
    return {"pours": pours, "pads": pads, "lines": lines, "vias": vias}


def point_covered_by_ground(point: tuple[float, float], layer: int, geometry: dict[str, Any], search_radius_mm: float) -> bool:
    for pour in geometry["pours"]:
        if int(pour["layer"]) != int(layer):
            continue
        for polygon in pour["polygons"]:
            if point_in_polygon(point, polygon):
                return True
            if point_to_polygon_distance(point, polygon) <= search_radius_mm:
                return True
    for pad in geometry["pads"]:
        pad_layer = int(pad.get("layer") or 0)
        if pad_layer and pad_layer != int(layer):
            continue
        if math.hypot(point[0] - pad["x"], point[1] - pad["y"]) <= search_radius_mm + pad["radius"]:
            return True
    for line in geometry["lines"]:
        line_layer = int(line.get("layer") or 0)
        if line_layer and line_layer != int(layer):
            continue
        x1, y1, x2, y2 = line["segment"]
        dx, dy = x2 - x1, y2 - y1
        length_sq = dx * dx + dy * dy
        if length_sq:
            t = max(0.0, min(1.0, ((point[0] - x1) * dx + (point[1] - y1) * dy) / length_sq))
            qx, qy = x1 + t * dx, y1 + t * dy
        else:
            qx, qy = x1, y1
        if math.hypot(point[0] - qx, point[1] - qy) <= search_radius_mm + line["width_mm"] / 2.0:
            return True
    return False


def nearest_ground_distance_mm(
    point: tuple[float, float],
    geometry: dict[str, Any],
    *,
    layer: int | None = None,
) -> float | None:
    distances: list[float] = []
    for pour in geometry["pours"]:
        if layer is not None and int(pour["layer"]) != int(layer):
            continue
        for polygon in pour["polygons"]:
            distances.append(point_to_polygon_distance(point, polygon))
    for pad in geometry["pads"]:
        pad_layer = int(pad.get("layer") or 0)
        if layer is not None and pad_layer and pad_layer != int(layer):
            continue
        distances.append(max(0.0, math.hypot(point[0] - pad["x"], point[1] - pad["y"]) - pad["radius"]))
    for via in geometry["vias"]:
        distances.append(math.hypot(point[0] - via["x"], point[1] - via["y"]))
    for line in geometry["lines"]:
        line_layer = int(line.get("layer") or 0)
        if layer is not None and line_layer and line_layer != int(layer):
            continue
        x1, y1, x2, y2 = line["segment"]
        dx, dy = x2 - x1, y2 - y1
        length_sq = dx * dx + dy * dy
        if length_sq:
            t = max(0.0, min(1.0, ((point[0] - x1) * dx + (point[1] - y1) * dy) / length_sq))
            qx, qy = x1 + t * dx, y1 + t * dy
        else:
            qx, qy = x1, y1
        distances.append(max(0.0, math.hypot(point[0] - qx, point[1] - qy) - line["width_mm"] / 2.0))
    return min(distances) if distances else None
