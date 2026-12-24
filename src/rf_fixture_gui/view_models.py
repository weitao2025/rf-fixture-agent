from __future__ import annotations

from typing import Any


SEVERITY_LABELS = {
    "CRITICAL": "严重",
    "HIGH": "高",
    "MEDIUM": "中",
    "LOW": "低",
    "INFO": "提示",
}

SEVERITY_ORDER = {
    "CRITICAL": 0,
    "HIGH": 1,
    "MEDIUM": 2,
    "LOW": 3,
    "INFO": 4,
}


def severity_label(value: Any) -> str:
    key = str(value or "").upper()
    return SEVERITY_LABELS.get(key, key or "未分级")


def severity_rank(value: Any) -> int:
    return SEVERITY_ORDER.get(str(value or "").upper(), 99)


def format_coordinate_list(coordinates: Any) -> str:
    if not isinstance(coordinates, list):
        return "—"
    parts: list[str] = []
    for coordinate in coordinates[:3]:
        if not isinstance(coordinate, dict):
            continue
        x_value = coordinate.get("x")
        y_value = coordinate.get("y")
        unit = coordinate.get("unit") or "mil"
        if x_value is None or y_value is None:
            continue
        parts.append(f"({float(x_value):.1f}, {float(y_value):.1f}) {unit}")
    return "；".join(parts) if parts else "—"


def summarize_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Build display-only summaries from the CLI ``parse`` payload."""

    meta = dict(snapshot.get("meta") or {})
    project_name = str(
        meta.get("project_name")
        or (snapshot.get("project") or {}).get("friendlyName")
        or (snapshot.get("project") or {}).get("name")
        or "未命名工程"
    )
    stackup = dict(snapshot.get("stackup") or {})
    stackup_rows: list[dict[str, str]] = []
    for layer in stackup.get("layers") or []:
        if not isinstance(layer, dict):
            continue
        kind = str(layer.get("kind") or "")
        if kind not in {"copper", "dielectric"}:
            continue
        thickness = layer.get("thickness_mm")
        permittivity = layer.get("permittivity")
        stackup_rows.append(
            {
                "name": str(layer.get("layer_name") or ""),
                "type": str(layer.get("layer_type") or kind),
                "material": str(layer.get("material") or "—"),
                "thickness_mm": f"{float(thickness):.4f}" if thickness is not None else "—",
                "permittivity": f"{float(permittivity):.2f}" if permittivity else "—",
            }
        )
    nets: list[dict[str, Any]] = []
    for net in snapshot.get("nets") or []:
        if isinstance(net, dict):
            nets.append(
                {
                    "name": str(net.get("name") or ""),
                    "pads": int(net.get("pad_count") or 0),
                    "tracks": int(net.get("track_count") or 0),
                    "pours": int(net.get("pour_count") or 0),
                    "length_mm": net.get("track_length_mm"),
                }
            )
    nets.sort(key=lambda item: (-item["pads"], -item["tracks"], item["name"]))
    counts = dict(snapshot.get("counts") or {})
    total_thickness = stackup.get("total_thickness_mm")
    return {
        "project_name": project_name,
        "project_file": str(meta.get("project_file") or ""),
        "pcb_count": int(meta.get("entry_validation", {}).get("pcb_count") or 0),
        "layer_count": int(counts.get("layers") or len(snapshot.get("layers") or [])),
        "copper_layer_count": int(counts.get("copper_layers") or 0),
        "total_thickness_mm": f"{float(total_thickness):.4f}" if total_thickness is not None else "—",
        "stackup_rows": stackup_rows,
        "nets": nets,
        "counts": counts,
        "warnings": list(snapshot.get("warnings") or []),
    }


def risk_rows(assessment: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalise the CLI risk payload for a preview table."""

    raw_items = assessment.get("risk_list")
    if not isinstance(raw_items, list):
        raw_items = assessment.get("findings")
    if not isinstance(raw_items, list):
        return []
    rows: list[dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "severity": str(item.get("severity") or "INFO").upper(),
                "severity_label": severity_label(item.get("severity")),
                "rule_id": str(item.get("rule_id") or item.get("category") or ""),
                "nets": ", ".join(str(value) for value in (item.get("nets") or [])),
                "coordinates": format_coordinate_list(item.get("coordinates")),
                "reason": str(item.get("reason") or item.get("explanation") or ""),
                "recommendation": str(item.get("recommendation") or ""),
                "basis_label": str(item.get("basis_label") or "【硬规则】"),
                "source": str(item.get("source") or "fixed_rule"),
            }
        )
    rows.sort(key=lambda row: (severity_rank(row["severity"]), row["rule_id"]))
    return rows


def _record_coordinate(record: dict[str, Any] | None) -> str:
    if not record:
        return "—"
    if record.get("x") is not None and record.get("y") is not None:
        return f"({float(record['x']):.1f}, {float(record['y']):.1f}) mil"
    if all(record.get(key) is not None for key in ("x1", "y1", "x2", "y2")):
        return (
            f"({float(record['x1']):.1f},{float(record['y1']):.1f}) → "
            f"({float(record['x2']):.1f},{float(record['y2']):.1f}) mil"
        )
    outline = record.get("outline")
    if isinstance(outline, list) and outline:
        first = outline[0]
        if isinstance(first, dict) and first.get("x") is not None:
            return f"({float(first['x']):.1f}, {float(first['y']):.1f}) mil 起"
    return "—"


def describe_change(record: dict[str, Any]) -> str:
    op = str(record.get("op") or "")
    primitive_type = str(record.get("primitive_type") or "")
    before = record.get("before") if isinstance(record.get("before"), dict) else None
    after = record.get("after") if isinstance(record.get("after"), dict) else None
    target = after or before or {}
    if op == "add_test_point":
        diameter = max(float(target.get("width") or 0), float(target.get("height") or 0))
        return (
            f"新增测试点 {target.get('id', '')} / 网络 {target.get('net', '—')} / "
            f"L{target.get('layer', '—')} / 直径 {diameter:.2f} mil"
        )
    if op == "add_isolation_copper":
        return (
            f"新增隔离地铜皮 {target.get('id', '')} / 网络 {target.get('net', '—')} / "
            f"L{target.get('layer', '—')}"
        )
    if op == "change_trace_width":
        old_width = (before or {}).get("width")
        new_width = (after or {}).get("width")
        suffix = (
            f"线宽 {float(old_width):.2f} → {float(new_width):.2f} mil"
            if old_width is not None and new_width is not None
            else "线宽已调整"
        )
        return f"{primitive_type} {target.get('id', '')} {suffix} / 网络 {target.get('net', '—')}"
    if op == "adjust_port_layout":
        old_position = _record_coordinate(before)
        new_position = _record_coordinate(after)
        return f"{primitive_type} {target.get('id', '')} 位置 {old_position} → {new_position}"
    if op == "remove_primitive":
        return f"移除 {primitive_type} {target.get('id', '')}（可能为 EDA 自动重分段）"
    if op == "modify_primitive":
        if primitive_type == "LINE" and before is None and after is not None:
            width = float(after.get("width") or 0)
            return (
                f"新增线段 {after.get('id', '')} / 网络 {after.get('net', '—')} / "
                f"线宽 {width:.2f} mil（重分段）"
            )
        return f"修改 {primitive_type} {target.get('id', '')}"
    return f"{op or '修改'} {primitive_type} {target.get('id', '')}".strip()


def change_rows(
    change_log: dict[str, Any],
    manifest: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Convert snapshot diff records into the GUI change table."""

    records = change_log.get("change_records") if isinstance(change_log, dict) else None
    if not isinstance(records, list):
        records = []
    verification = dict((manifest or {}).get("verification") or {})
    drc_compare = dict((manifest or {}).get("drc_compare") or {})
    compliant = (
        str(verification.get("status") or "") == "pass"
        and str(drc_compare.get("status") or "skipped") in {"pass", "skipped"}
    )
    rows: list[dict[str, Any]] = []
    for index, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            continue
        before = record.get("before") if isinstance(record.get("before"), dict) else None
        after = record.get("after") if isinstance(record.get("after"), dict) else None
        target = after or before or {}
        location = _record_coordinate(target)
        if not location or location == "—":
            location = _record_coordinate(before)
        rows.append(
            {
                "index": index,
                "location": location,
                "content": describe_change(record),
                "compliant": "通过" if compliant else "需复核",
                "op": str(record.get("op") or ""),
                "primitive_type": str(record.get("primitive_type") or ""),
                "primitive_id": str(record.get("primitive_id") or ""),
            }
        )
    return rows
