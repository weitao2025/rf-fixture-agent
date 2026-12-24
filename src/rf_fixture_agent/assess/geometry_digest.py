from __future__ import annotations

from typing import Any

from ..domain.geometry import polygon_bbox, source_to_polygons
from ..domain.models import DesignSnapshot
from ..domain.units import mil_to_mm
from ..rules.base import board_bbox_mm, net_roles, pour_polygons


SCHEMA = "rf-fixture-agent/geometry-digest"
SCHEMA_VERSION = "1.0.0"


def _round(value: float, digits: int = 4) -> float:
    return round(float(value), digits)


def _mm(value_mil: float) -> float:
    return _round(mil_to_mm(float(value_mil)))


def _limit(items: list[dict[str, Any]], maximum: int) -> tuple[list[dict[str, Any]], int]:
    return items[: max(0, int(maximum))], max(0, len(items) - max(0, int(maximum)))


def _primitive_entry(
    *,
    primitive_type: str,
    primitive_id: str,
    x_mil: float,
    y_mil: float,
    net: str = "",
    layer: int | None = None,
) -> dict[str, Any]:
    return {
        "id": str(primitive_id),
        "type": primitive_type,
        "x_mil": _round(x_mil, 3),
        "y_mil": _round(y_mil, 3),
        "x_mm": _mm(x_mil),
        "y_mm": _mm(y_mil),
        "net": str(net or ""),
        "layer": int(layer) if layer is not None else None,
    }


def build_primitive_index(snapshot: DesignSnapshot) -> dict[str, dict[str, Any]]:
    """Build a lookup of real EDA primitive IDs to their geometry.

    The index is the only source of truth for LLM-referenced primitive IDs.
    Coordinates reported by the LLM itself are never trusted.
    """

    index: dict[str, dict[str, Any]] = {}

    for pad in snapshot.pads:
        primitive_id = str(pad.get("id", ""))
        if not primitive_id:
            continue
        index[primitive_id] = _primitive_entry(
            primitive_type="PAD",
            primitive_id=primitive_id,
            x_mil=float(pad.get("x") or 0.0),
            y_mil=float(pad.get("y") or 0.0),
            net=str(pad.get("net") or ""),
            layer=int(pad.get("layer") or 0) or None,
        )

    for line in snapshot.lines:
        primitive_id = str(line.get("id", ""))
        if not primitive_id:
            continue
        index[primitive_id] = _primitive_entry(
            primitive_type="LINE",
            primitive_id=primitive_id,
            x_mil=(float(line.get("x1") or 0.0) + float(line.get("x2") or 0.0)) / 2.0,
            y_mil=(float(line.get("y1") or 0.0) + float(line.get("y2") or 0.0)) / 2.0,
            net=str(line.get("net") or ""),
            layer=int(line.get("layer") or 0) or None,
        )

    for arc in snapshot.arcs:
        primitive_id = str(arc.get("id", ""))
        if not primitive_id:
            continue
        index[primitive_id] = _primitive_entry(
            primitive_type="ARC",
            primitive_id=primitive_id,
            x_mil=(float(arc.get("x1") or 0.0) + float(arc.get("x2") or 0.0)) / 2.0,
            y_mil=(float(arc.get("y1") or 0.0) + float(arc.get("y2") or 0.0)) / 2.0,
            net=str(arc.get("net") or ""),
            layer=int(arc.get("layer") or 0) or None,
        )

    for pour in snapshot.pours:
        primitive_id = str(pour.get("id", ""))
        if not primitive_id:
            continue
        polygons, _ = pour_polygons(pour)
        if not polygons:
            polygons = source_to_polygons(pour.get("outline"))
        if not polygons:
            continue
        x_min, y_min, x_max, y_max = polygon_bbox(polygons[0])
        index[primitive_id] = _primitive_entry(
            primitive_type="POUR",
            primitive_id=primitive_id,
            x_mil=((x_min + x_max) / 2.0) / 0.0254,
            y_mil=((y_min + y_max) / 2.0) / 0.0254,
            net=str(pour.get("net") or ""),
            layer=int(pour.get("layer") or 0) or None,
        )

    for via in snapshot.vias:
        primitive_id = str(via.get("id", ""))
        if not primitive_id:
            continue
        index[primitive_id] = _primitive_entry(
            primitive_type="VIA",
            primitive_id=primitive_id,
            x_mil=float(via.get("x") or 0.0),
            y_mil=float(via.get("y") or 0.0),
            net=str(via.get("net") or ""),
            layer=int(via.get("layer") or 0) or None,
        )

    # Components are useful for port context, but pads/lines/pours/vias win
    # when an ID happens to collide.
    for component in snapshot.components:
        primitive_id = str(component.get("id", ""))
        if not primitive_id or primitive_id in index:
            continue
        index[primitive_id] = _primitive_entry(
            primitive_type="COMPONENT",
            primitive_id=primitive_id,
            x_mil=float(component.get("x") or 0.0),
            y_mil=float(component.get("y") or 0.0),
            net=str(component.get("net") or ""),
            layer=int(component.get("layer") or 0) or None,
        )
    return index


def build_geometry_digest(
    snapshot: DesignSnapshot,
    findings: list[dict[str, Any]],
    summary: dict[str, Any],
    config: Any,
) -> dict[str, Any]:
    """Create a compact, deterministic geometry payload for LLM reasoning."""

    llm_cfg = dict(getattr(config, "llm", {}) or {})
    max_pads = int(llm_cfg.get("geometry_max_pads", 120))
    max_lines = int(llm_cfg.get("geometry_max_lines", 240))
    max_pours = int(llm_cfg.get("geometry_max_pours", 40))
    max_vias = int(llm_cfg.get("geometry_max_vias", 160))
    max_findings = int(llm_cfg.get("geometry_max_rule_findings", 40))

    pads = [
        {
            "id": str(pad.get("id", "")),
            "number": str(pad.get("number", "")),
            "net": str(pad.get("net") or ""),
            "layer": int(pad.get("layer") or 0),
            "x_mm": _mm(float(pad.get("x") or 0.0)),
            "y_mm": _mm(float(pad.get("y") or 0.0)),
            "width_mm": _mm(float(pad.get("width") or 0.0)),
            "height_mm": _mm(float(pad.get("height") or 0.0)),
            "pad_type": str(pad.get("pad_type") or ""),
        }
        for pad in snapshot.pads
        if pad.get("id")
    ]
    lines = [
        {
            "id": str(line.get("id", "")),
            "net": str(line.get("net") or ""),
            "layer": int(line.get("layer") or 0),
            "x1_mm": _mm(float(line.get("x1") or 0.0)),
            "y1_mm": _mm(float(line.get("y1") or 0.0)),
            "x2_mm": _mm(float(line.get("x2") or 0.0)),
            "y2_mm": _mm(float(line.get("y2") or 0.0)),
            "width_mm": _mm(float(line.get("width") or 0.0)),
        }
        for line in snapshot.lines
        if line.get("id")
    ]
    arcs = [
        {
            "id": str(arc.get("id", "")),
            "net": str(arc.get("net") or ""),
            "layer": int(arc.get("layer") or 0),
            "x1_mm": _mm(float(arc.get("x1") or 0.0)),
            "y1_mm": _mm(float(arc.get("y1") or 0.0)),
            "x2_mm": _mm(float(arc.get("x2") or 0.0)),
            "y2_mm": _mm(float(arc.get("y2") or 0.0)),
            "width_mm": _mm(float(arc.get("width") or 0.0)),
            "angle_deg": arc.get("angle"),
        }
        for arc in snapshot.arcs
        if arc.get("id")
    ]
    pours = []
    for pour in snapshot.pours:
        polygons, real_fill = pour_polygons(pour)
        bbox = polygon_bbox(polygons[0]) if polygons else None
        pours.append(
            {
                "id": str(pour.get("id", "")),
                "net": str(pour.get("net") or ""),
                "layer": int(pour.get("layer") or 0),
                "priority": int(pour.get("priority") or 0),
                "has_real_fill": bool(real_fill),
                "bbox_mm": [_round(value) for value in bbox] if bbox else None,
            }
        )
    vias = [
        {
            "id": str(via.get("id", "")),
            "net": str(via.get("net") or ""),
            "x_mm": _mm(float(via.get("x") or 0.0)),
            "y_mm": _mm(float(via.get("y") or 0.0)),
            "diameter_mm": _mm(float(via.get("diameter") or 0.0)),
        }
        for via in snapshot.vias
        if via.get("id")
    ]

    net_items = []
    board_profile = getattr(config, "board_profile", {}) or {}
    rules = getattr(config, "rules", {}) or {}
    for name in sorted(snapshot.net_names):
        net_items.append({"name": name, "roles": sorted(net_roles(name, board_profile, rules))})

    compact_findings = [
        {
            "rule_id": str(item.get("rule_id", "")),
            "severity": str(item.get("severity", "")),
            "score": item.get("score"),
            "nets": list(item.get("nets") or []),
            "coordinates": list(item.get("coordinates") or []),
            "primitive_ids": list(item.get("primitive_ids") or []),
            "reason": str(item.get("reason", "")),
            "recommendation": str(item.get("recommendation", "")),
        }
        for item in findings[:max_findings]
    ]

    limited_pads, truncated_pads = _limit(pads, max_pads)
    limited_lines, truncated_lines = _limit(lines, max_lines)
    limited_arcs, truncated_arcs = _limit(arcs, max_lines)
    limited_pours, truncated_pours = _limit(pours, max_pours)
    limited_vias, truncated_vias = _limit(vias, max_vias)
    bbox = board_bbox_mm(snapshot)
    copper_layers = [
        {"id": int(layer["id"]), "name": str(layer.get("name", "")), "type": str(layer.get("type", ""))}
        for layer in snapshot.copper_layers()
    ]
    drc = snapshot.drc or {}
    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "board": {
            "bbox_mm": [_round(value) for value in bbox] if bbox else None,
            "copper_layers": copper_layers,
        },
        "counts": snapshot.counts(),
        "nets": net_items,
        "pads": limited_pads,
        "lines": limited_lines,
        "arcs": limited_arcs,
        "pours": limited_pours,
        "vias": limited_vias,
        "drc": {
            "state": drc.get("state"),
            "total_count": drc.get("totalCount"),
            "violation_count": len(drc.get("violations") or []),
        },
        "rule_summary": summary,
        "rule_findings": compact_findings,
        "truncated": {
            "pads": truncated_pads,
            "lines": truncated_lines,
            "arcs": truncated_arcs,
            "pours": truncated_pours,
            "vias": truncated_vias,
            "rule_findings": max(0, len(findings) - max_findings),
        },
        "limits": {
            "max_pads": max_pads,
            "max_lines": max_lines,
            "max_arcs": max_lines,
            "max_pours": max_pours,
            "max_vias": max_vias,
            "max_rule_findings": max_findings,
        },
    }


def evidence_for_primitives(
    primitive_ids: list[str],
    primitive_index: dict[str, dict[str, Any]],
) -> tuple[list[str], list[dict[str, Any]], list[str], list[int]]:
    """Return valid IDs, coordinates, nets and layers for LLM citations."""

    valid_ids: list[str] = []
    coordinates: list[dict[str, Any]] = []
    nets: list[str] = []
    layers: list[int] = []
    seen_coordinates: set[tuple[float, float]] = set()
    for raw_id in primitive_ids:
        primitive_id = str(raw_id)
        evidence = primitive_index.get(primitive_id)
        if not evidence:
            continue
        if primitive_id not in valid_ids:
            valid_ids.append(primitive_id)
        key = (round(float(evidence["x_mil"]), 2), round(float(evidence["y_mil"]), 2))
        if key not in seen_coordinates:
            seen_coordinates.add(key)
            coordinates.append({"x": key[0], "y": key[1], "unit": "mil"})
        net = str(evidence.get("net") or "")
        if net and net not in nets:
            nets.append(net)
        layer = evidence.get("layer")
        if layer is not None and int(layer) not in layers:
            layers.append(int(layer))
    return valid_ids, coordinates, nets, layers
