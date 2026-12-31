from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..assess.data_quality import has_minimum_pcb_data, snapshot_data_gaps
from ..domain.models import DesignSnapshot
from .builder import build_html


REPORT_DISCLAIMER = (
    "本评估为辅助参考，不等同 SI/PI 仿真。"
    "仅辅助评估，不能替代射频仿真或实验室测量。"
    "仿真与 TDR 实测属于后续落地验证环节，不属于当前交付范围。"
)

_SEVERITY_SCORE = {
    "INFO": 10.0,
    "LOW": 30.0,
    "MEDIUM": 50.0,
    "HIGH": 70.0,
    "CRITICAL": 90.0,
}


def _read_json(path: str | Path) -> Any:
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _to_mil(value: float, unit: str) -> float:
    if str(unit).lower() == "mm":
        return float(value) / 0.0254
    return float(value)


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number


def _as_optional_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int_list(values: Any) -> list[int]:
    result: list[int] = []
    if not isinstance(values, (list, tuple)):
        return result
    for value in values:
        try:
            result.append(int(value))
        except (TypeError, ValueError):
            continue
    return result


def coordinate_to_mil(coordinate: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize risk coordinates to the report's mil convention."""

    if not isinstance(coordinate, dict):
        return None
    try:
        if "x_mm" in coordinate or "y_mm" in coordinate:
            x_value = _as_optional_float(coordinate.get("x_mm"))
            y_value = _as_optional_float(coordinate.get("y_mm"))
            if x_value is None or y_value is None:
                return None
            x = x_value / 0.0254
            y = y_value / 0.0254
        else:
            x_value = coordinate.get("x", coordinate.get("x_mil"))
            y_value = coordinate.get("y", coordinate.get("y_mil"))
            if x_value is None or y_value is None:
                return None
            x_number = _as_optional_float(x_value)
            y_number = _as_optional_float(y_value)
            if x_number is None or y_number is None:
                return None
            unit = str(coordinate.get("unit") or "mil")
            x = _to_mil(x_number, unit)
            y = _to_mil(y_number, unit)
    except (TypeError, ValueError):
        return None
    return {"x": round(x, 3), "y": round(y, 3), "unit": "mil"}


def _normalize_risk(item: dict[str, Any], index: int) -> dict[str, Any]:
    raw_coordinates = item.get("coordinates") or []
    if isinstance(raw_coordinates, dict):
        raw_coordinates = [raw_coordinates]
    coordinates = [
        converted
        for coordinate in raw_coordinates
        if (converted := coordinate_to_mil(coordinate)) is not None
    ]
    if not coordinates and ("x" in item or "x_mil" in item):
        converted = coordinate_to_mil(item)
        if converted:
            coordinates = [converted]
    severity = str(item.get("severity") or "INFO").strip().upper()
    if severity not in _SEVERITY_SCORE:
        severity = "INFO"
    score = item.get("score")
    score_value = (
        _as_float(score, _SEVERITY_SCORE[severity])
        if score is not None
        else _SEVERITY_SCORE[severity]
    )
    source = str(item.get("source") or "external")
    basis_label = "【AI推理】" if _is_llm_item(item) else str(item.get("basis_label") or "【硬规则】")
    return {
        "rule_id": str(item.get("rule_id") or item.get("category") or f"risk_{index}"),
        "severity": severity,
        "score": round(score_value, 1),
        "coordinates": coordinates,
        "primitive_ids": list(item.get("primitive_ids") or []) if isinstance(item.get("primitive_ids"), (list, tuple)) else [],
        "nets": list(item.get("nets") or []) if isinstance(item.get("nets"), (list, tuple)) else [],
        "layer_ids": _as_int_list(item.get("layer_ids")),
        "metrics": dict(item.get("metrics") or {}) if isinstance(item.get("metrics"), dict) else {},
        "reason": str(item.get("reason") or item.get("explanation") or ""),
        "explanation": str(item.get("explanation") or ""),
        "recommendation": str(item.get("recommendation") or ""),
        "confidence": str(item.get("confidence") or "B").upper(),
        "source": source,
        "basis_label": basis_label,
        "uncertainty": str(item.get("uncertainty") or ""),
        "cost_assessment": dict(item.get("cost_assessment") or {}),
    }


def _is_llm_item(item: dict[str, Any]) -> bool:
    source = str(item.get("source") or "").lower()
    label = str(item.get("basis_label") or "")
    return source in {"llm_geometry_reasoning", "llm", "llm_reasoning"} or "AI推理" in label


def _summary_for(items: list[dict[str, Any]]) -> dict[str, Any]:
    severity_counts = Counter(str(item.get("severity") or "INFO") for item in items)
    rule_counts = Counter(str(item.get("rule_id") or "unknown") for item in items)
    highest = next(
        (level for level in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO") if severity_counts.get(level)),
        "NONE",
    )
    return {
        "total": len(items),
        "severity_counts": {
            level: severity_counts.get(level, 0)
            for level in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO")
        },
        "rule_counts": dict(sorted(rule_counts.items())),
        "highest_severity": highest,
        "highest_score": max((float(item.get("score") or 0.0) for item in items), default=0.0),
        "rule_conflicts": [],
        "rule_conflict_count": 0,
        "basis_counts": {
            "fixed_rule": sum(1 for item in items if item.get("basis_label") == "【硬规则】"),
            "llm_reasoning": sum(1 for item in items if item.get("basis_label") == "【AI推理】"),
        },
    }


def normalize_assessment(payload: Any) -> dict[str, Any]:
    """Normalize risk-list JSON or risk_assessment JSON into report input."""

    if isinstance(payload, list):
        raw_findings = payload
        raw_risk_list: list[dict[str, Any]] = []
        raw_summary: dict[str, Any] | None = None
        llm_advisory: dict[str, Any] | None = None
    elif isinstance(payload, dict):
        raw_findings = list(payload.get("findings") or [])
        raw_risk_list = list(payload.get("risk_list") or [])
        raw_summary = dict(payload.get("summary") or {}) or None
        llm_advisory = payload.get("llm_advisory")
    else:
        raise ValueError("风险列表必须是 JSON 数组或对象")

    llm_risks: list[dict[str, Any]] = []
    if not raw_findings and raw_risk_list:
        for index, item in enumerate(raw_risk_list, start=1):
            if not isinstance(item, dict):
                continue
            if _is_llm_item(item):
                llm_risks.append(_normalize_risk(item, index))
            else:
                raw_findings.append(item)
    elif raw_findings and raw_risk_list:
        for index, item in enumerate(raw_risk_list, start=1):
            if isinstance(item, dict) and _is_llm_item(item):
                llm_risks.append(_normalize_risk(item, index))

    findings = [_normalize_risk(item, index) for index, item in enumerate(raw_findings, start=1)]
    if llm_risks and not llm_advisory:
        llm_advisory = {
            "enabled": True,
            "engine": "llm_geometry_reasoning",
            "risks": llm_risks,
            "notes": [],
            "disclaimer": REPORT_DISCLAIMER,
        }
    elif llm_advisory and llm_advisory.get("risks"):
        llm_advisory = dict(llm_advisory)
        llm_advisory["risks"] = [
            _normalize_risk(item, index)
            for index, item in enumerate(llm_advisory.get("risks") or [], start=1)
        ]
    summary = raw_summary or _summary_for(findings)
    # Ensure all template fields exist even when the caller supplied a partial summary.
    for key, value in _summary_for(findings).items():
        summary.setdefault(key, value)
    summary.setdefault("rule_conflicts", [])
    summary.setdefault("rule_conflict_count", len(summary.get("rule_conflicts") or []))
    summary.setdefault(
        "basis_counts",
        {
            "fixed_rule": sum(1 for item in findings if item.get("basis_label") == "【硬规则】"),
            "llm_reasoning": sum(
                1
                for item in ((llm_advisory or {}).get("risks") or [])
                if item.get("basis_label") == "【AI推理】"
            ),
        },
    )
    return {
        "summary": summary,
        "findings": findings,
        "llm_advisory": llm_advisory,
    }


def normalize_changes(payload: Any) -> dict[str, Any]:
    """Accept change_log.json, a bare record array, or a before/after diff."""

    if payload is None:
        return {"change_records": []}
    if isinstance(payload, list):
        records = payload
    elif isinstance(payload, dict):
        records = payload.get("change_records") or payload.get("changes")
        if records is None:
            records = []
            for key in ("added", "modified", "removed"):
                for item in payload.get(key) or []:
                    if isinstance(item, dict):
                        record = dict(item)
                        record.setdefault("primitive_type", str(record.get("primitive_type") or ""))
                        records.append(record)
    else:
        raise ValueError("变更记录必须是 JSON 数组或对象")
    return {"change_records": [record for record in records if isinstance(record, dict)]}


def _mil_value(item: dict[str, Any], mil_key: str, mm_key: str) -> float:
    if mil_key in item and item[mil_key] is not None:
        return float(item[mil_key])
    value = float(item.get(mm_key) or 0.0)
    return value / 0.0254


def _snapshot_from_loader(payload: dict[str, Any]) -> DesignSnapshot:
    tracks = payload.get("tracks") or {}
    pads = []
    for pad in payload.get("pads") or []:
        pads.append(
            {
                "id": str(pad.get("id")),
                "number": str(pad.get("number") or ""),
                "net": str(pad.get("net") or ""),
                "layer": int(pad.get("layer") or 1),
                "x": _mil_value(pad, "x_mil", "x_mm"),
                "y": _mil_value(pad, "y_mil", "y_mm"),
                "rotation": float(pad.get("rotation_deg") or 0.0),
                "width": _mil_value(pad, "width_mil", "width_mm"),
                "height": _mil_value(pad, "height_mil", "height_mm"),
                "pad_type": str(pad.get("pad_type") or "NORMAL"),
                "parent_component_id": pad.get("parent_component_id"),
            }
        )
    lines = []
    for line in tracks.get("lines") or []:
        lines.append(
            {
                "id": str(line.get("id")),
                "net": str(line.get("net") or ""),
                "layer": int(line.get("layer") or 1),
                "x1": _mil_value(line, "x1_mil", "x1_mm"),
                "y1": _mil_value(line, "y1_mil", "y1_mm"),
                "x2": _mil_value(line, "x2_mil", "x2_mm"),
                "y2": _mil_value(line, "y2_mil", "y2_mm"),
                "width": _mil_value(line, "width_mil", "width_mm"),
            }
        )
    arcs = []
    for arc in tracks.get("arcs") or []:
        arcs.append(
            {
                "id": str(arc.get("id")),
                "net": str(arc.get("net") or ""),
                "layer": int(arc.get("layer") or 1),
                "x1": _mil_value(arc, "x1_mil", "x1_mm"),
                "y1": _mil_value(arc, "y1_mil", "y1_mm"),
                "x2": _mil_value(arc, "x2_mil", "x2_mm"),
                "y2": _mil_value(arc, "y2_mil", "y2_mm"),
                "width": _mil_value(arc, "width_mil", "width_mm"),
                "angle": arc.get("angle"),
            }
        )
    vias = []
    for via in payload.get("vias") or []:
        vias.append(
            {
                "id": str(via.get("id")),
                "net": str(via.get("net") or ""),
                "x": _mil_value(via, "x_mil", "x_mm"),
                "y": _mil_value(via, "y_mil", "y_mm"),
                "diameter": _mil_value(via, "diameter_mil", "diameter_mm"),
                "hole_diameter": _mil_value(via, "hole_diameter_mil", "hole_diameter_mm"),
            }
        )
    board_outline = []
    for polygon in (payload.get("board") or {}).get("outline_polygons") or []:
        points = polygon.get("points_mil") or []
        board_outline.append(
            [{"x": float(point.get("x_mil") or 0.0), "y": float(point.get("y_mil") or 0.0)} for point in points]
        )
    return DesignSnapshot(
        project=dict(payload.get("project") or {}),
        pcb=dict(payload.get("pcb") or {}),
        layers=list(payload.get("layers") or []),
        stackup=dict(payload.get("stackup") or {}),
        components=list(payload.get("components") or []),
        pads=pads,
        nets=list(payload.get("nets") or []),
        lines=lines,
        arcs=arcs,
        polylines=list((tracks.get("polylines") or [])),
        pours=list(payload.get("pours") or []),
        vias=vias,
        board_outline=board_outline,
        drc=dict(payload.get("drc") or {}),
        extraction_meta=dict(payload.get("meta") or {}),
    )


def load_snapshot_file(path: str | Path) -> DesignSnapshot:
    """Load either a run design_snapshot.json or a parse/load JSON."""

    payload = _read_json(path)
    if isinstance(payload, dict) and isinstance(payload.get("snapshot"), dict):
        payload = payload["snapshot"]
    if not isinstance(payload, dict):
        raise ValueError("快照 JSON 必须是对象")
    if payload.get("schema") == "rf-fixture-agent/project-loader" or "tracks" in payload:
        return _snapshot_from_loader(payload)
    return DesignSnapshot.from_dict(payload)


def generate_report(
    *,
    snapshot_path: str | Path,
    risks_path: str | Path,
    changes_path: str | Path | None,
    output_path: str | Path,
    title: str | None = None,
    project_name: str | None = None,
    rules: dict[str, Any] | None = None,
    rule_version: str = "external-report",
) -> dict[str, Any]:
    """Generate an HTML report from a real snapshot, risk list and change log."""

    snapshot = load_snapshot_file(snapshot_path)
    if not has_minimum_pcb_data(snapshot):
        raise ValueError(
            "快照缺少最小 PCB 数据（图层/网络/几何），"
            "拒绝生成可能误导的“0 风险”报告"
        )
    risk_payload = _read_json(risks_path)
    assessment = normalize_assessment(risk_payload)
    changes = normalize_changes(_read_json(changes_path) if changes_path else None)
    generated_at = datetime.now(timezone.utc).isoformat()
    actual_rules = rules or {"disclaimer": REPORT_DISCLAIMER}
    target = Path(output_path).expanduser().resolve()
    data_gaps = snapshot_data_gaps(snapshot)
    html = build_html(
        title=title or "射频测试工装板 AI 改版与隔离风险评估报告",
        project_name=project_name
        or str((snapshot.project or {}).get("friendlyName") or target.stem),
        project_file=str(Path(snapshot_path).resolve()),
        before=snapshot,
        after=snapshot,
        assessment=assessment,
        diff=changes,
        manifest={"rule_version": rule_version},
        generated_at=generated_at,
        rules=actual_rules,
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8-sig", newline="\n") as handle:
        handle.write(html)
    return {
        "status": "ok",
        "output": str(target),
        "project_name": str((snapshot.project or {}).get("friendlyName") or target.stem),
        "finding_count": len(assessment["findings"]),
        "llm_risk_count": len((assessment.get("llm_advisory") or {}).get("risks") or []),
        "change_count": len(changes["change_records"]),
        "data_complete": not data_gaps,
        "data_gap_count": len(data_gaps),
        "rule_conflict_count": len(assessment["summary"].get("rule_conflicts") or []),
        "basis_counts": assessment["summary"].get("basis_counts"),
        "snapshot_counts": snapshot.counts(),
    }
