from __future__ import annotations

from typing import Any, Iterable

from ..domain.models import ChangeRecord, DesignSnapshot


PRIMITIVE_FIELDS: dict[str, tuple[str, ...]] = {
    "PAD": ("net", "layer", "x", "y", "rotation", "width", "height", "pad_type"),
    "LINE": ("net", "layer", "x1", "y1", "x2", "y2", "width"),
    "ARC": ("net", "layer", "x1", "y1", "x2", "y2", "width", "angle"),
    "POUR": ("net", "layer", "name", "priority", "width", "outline"),
    "VIA": ("net", "x", "y", "hole_diameter", "diameter"),
    "COMPONENT": ("designator", "x", "y", "rotation", "layer"),
}


def _rows(snapshot: DesignSnapshot) -> dict[str, list[dict[str, Any]]]:
    return {
        "PAD": snapshot.pads,
        "LINE": snapshot.lines,
        "ARC": snapshot.arcs,
        "POUR": snapshot.pours,
        "VIA": snapshot.vias,
        "COMPONENT": snapshot.components,
    }


def _index(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        primitive_id = str(row.get("id") or "")
        if primitive_id:
            result[primitive_id] = row
    return result


def _changed_fields(before: dict[str, Any], after: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    changes: dict[str, Any] = {}
    for field in fields:
        old = before.get(field)
        new = after.get(field)
        if old != new:
            changes[field] = {"before": old, "after": new}
    return changes


def _infer_op(primitive_type: str, before: dict[str, Any] | None, after: dict[str, Any] | None, changes: dict[str, Any]) -> str:
    if primitive_type == "PAD" and before is None:
        return "add_test_point"
    if primitive_type == "POUR" and before is None:
        return "add_isolation_copper"
    if primitive_type == "LINE" and changes and set(changes) == {"width"}:
        return "change_trace_width"
    if primitive_type in {"PAD", "COMPONENT"} and ("x" in changes or "y" in changes or "rotation" in changes):
        return "adjust_port_layout"
    return "modify_primitive"


def diff_snapshots(before: DesignSnapshot, after: DesignSnapshot) -> dict[str, Any]:
    """Build a real before/after diff from two CLI-extracted snapshots.

    The change log is intentionally derived from the two snapshots instead of
    trusting the mutation script's return values.
    """

    before_rows = _rows(before)
    after_rows = _rows(after)
    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    modified: list[dict[str, Any]] = []
    records: list[ChangeRecord] = []

    for primitive_type in before_rows:
        old_index = _index(before_rows[primitive_type])
        new_index = _index(after_rows[primitive_type])
        for primitive_id in sorted(set(new_index) - set(old_index)):
            row = new_index[primitive_id]
            item = {
                "primitive_type": primitive_type,
                "primitive_id": primitive_id,
                "op": _infer_op(primitive_type, None, row, {}),
                "before": None,
                "after": row,
            }
            added.append(item)
            records.append(
                ChangeRecord(
                    op=item["op"],
                    primitive_type=primitive_type,
                    primitive_id=primitive_id,
                    before=None,
                    after=row,
                    evidence={"source": "snapshot_diff", "kind": "added"},
                )
            )
        for primitive_id in sorted(set(old_index) - set(new_index)):
            row = old_index[primitive_id]
            item = {
                "primitive_type": primitive_type,
                "primitive_id": primitive_id,
                "op": "remove_primitive",
                "before": row,
                "after": None,
            }
            removed.append(item)
            records.append(
                ChangeRecord(
                    op="remove_primitive",
                    primitive_type=primitive_type,
                    primitive_id=primitive_id,
                    before=row,
                    after=None,
                    evidence={"source": "snapshot_diff", "kind": "removed"},
                )
            )
        for primitive_id in sorted(set(old_index) & set(new_index)):
            old_row = old_index[primitive_id]
            new_row = new_index[primitive_id]
            fields = PRIMITIVE_FIELDS.get(primitive_type, tuple())
            changes = _changed_fields(old_row, new_row, fields)
            if not changes:
                continue
            item = {
                "primitive_type": primitive_type,
                "primitive_id": primitive_id,
                "op": _infer_op(primitive_type, old_row, new_row, changes),
                "before": old_row,
                "after": new_row,
                "changes": changes,
            }
            modified.append(item)
            records.append(
                ChangeRecord(
                    op=item["op"],
                    primitive_type=primitive_type,
                    primitive_id=primitive_id,
                    before=old_row,
                    after=new_row,
                    evidence={"source": "snapshot_diff", "kind": "modified", "changes": changes},
                )
            )

    return {
        "added": added,
        "removed": removed,
        "modified": modified,
        "change_records": [record.to_dict() for record in records],
        "counts": {
            "added": len(added),
            "removed": len(removed),
            "modified": len(modified),
        },
    }


def structural_guard(before: DesignSnapshot, after: DesignSnapshot, diff: dict[str, Any]) -> list[str]:
    """Return warnings for structural changes that should never happen."""

    warnings: list[str] = []
    if len(before.components) != len(after.components):
        warnings.append(
            f"器件数量发生变化: {len(before.components)} -> {len(after.components)}"
        )
    before_nets = {n.get("name") for n in before.nets if n.get("name")}
    after_nets = {n.get("name") for n in after.nets if n.get("name")}
    if before_nets != after_nets:
        warnings.append(f"网络集合发生变化: {sorted(before_nets)} -> {sorted(after_nets)}")
    if len(before.board_outline) != len(after.board_outline):
        warnings.append(
            f"板框轮廓数量发生变化: {len(before.board_outline)} -> {len(after.board_outline)}"
        )
    if diff.get("removed"):
        warnings.append(f"检测到 {len(diff['removed'])} 个图元被删除")
    return warnings
