from __future__ import annotations

from pathlib import Path
import math
from typing import Any

from ..domain.models import DesignSnapshot
from ..eda.cli import LcedaCli
from ..eda.extractor import SnapshotExtractor
from ..eda.session import LcedaSession
from ..eda.snapshot_diff import structural_guard
from ..errors import DrcRegressionError, ReadbackMismatchError


def reopen_and_extract(
    cli: LcedaCli,
    entry_file: str | Path,
    js_dir: str | Path,
    *,
    include_drc: bool = True,
) -> DesignSnapshot:
    extractor = SnapshotExtractor(cli, js_dir)
    with LcedaSession(cli, entry_file) as session:
        return extractor.extract(session, entry_file, include_drc=include_drc)


def compare_drc(before: DesignSnapshot, after: DesignSnapshot, config: Any) -> dict[str, Any]:
    before_total = before.drc.get("totalCount")
    after_total = after.drc.get("totalCount")
    tolerance = int(config.app.safety.get("drc_new_violation_tolerance", 0))
    result = {
        "before_total": before_total,
        "after_total": after_total,
        "tolerance": tolerance,
        "before_state": before.drc.get("state"),
        "after_state": after.drc.get("state"),
        "new_violations": [],
        "status": "pass",
    }
    if before_total is not None and after_total is not None and int(after_total) > int(before_total) + tolerance:
        result["status"] = "fail"
        result["new_violations"] = after.drc.get("violations", [])[:50]
        raise DrcRegressionError(
            f"改版后 DRC 违规数量增加: {before_total} -> {after_total}",
            details=result,
        )
    return result


def verify_diff(
    before: DesignSnapshot,
    after: DesignSnapshot,
    diff: dict[str, Any],
    *,
    allowed_primitive_types: set[str] | None = None,
) -> dict[str, Any]:
    allowed = allowed_primitive_types or {"PAD", "LINE", "POUR", "VIA"}
    warnings = structural_guard(before, after, diff)
    # The EDA line-width modify API can split straight tracks into multiple
    # primitives at pad/track intersections and renumber neighbouring
    # primitives.  Treat that as an allowed re-segmentation only when the
    # total length per net/layer is preserved within 10%.  Comparing totals
    # by group (instead of each removed line against every added line) also
    # covers a whole bus that is split into several new primitives.
    removed = list(diff.get("removed") or [])
    added = list(diff.get("added") or [])
    accepted_removed_ids: set[str] = set()
    removed_groups: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for item in removed:
        if str(item.get("primitive_type")) != "LINE":
            continue
        old = item.get("before") or {}
        key = (str(old.get("net")), int(old.get("layer") or 0))
        removed_groups.setdefault(key, []).append(item)
    added_groups: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for item in added:
        if str(item.get("primitive_type")) != "LINE":
            continue
        row = item.get("after") or {}
        key = (str(row.get("net")), int(row.get("layer") or 0))
        added_groups.setdefault(key, []).append(item)
    for key, items in removed_groups.items():
        old_length = sum(
            math.hypot(
                float((item.get("before") or {}).get("x2", 0)) - float((item.get("before") or {}).get("x1", 0)),
                float((item.get("before") or {}).get("y2", 0)) - float((item.get("before") or {}).get("y1", 0)),
            )
            for item in items
        )
        new_length = sum(
            math.hypot(
                float((item.get("after") or {}).get("x2", 0)) - float((item.get("after") or {}).get("x1", 0)),
                float((item.get("after") or {}).get("y2", 0)) - float((item.get("after") or {}).get("y1", 0)),
            )
            for item in added_groups.get(key, [])
        )
        if old_length > 0 and new_length > 0 and 0.90 <= new_length / old_length <= 1.10:
            for item in items:
                accepted_removed_ids.add(str(item.get("primitive_id")))
    unexpected_removed = [
        item for item in removed if str(item.get("primitive_id")) not in accepted_removed_ids
    ]
    unexpected = []
    for item in diff.get("added", []) + diff.get("modified", []):
        if str(item.get("primitive_type")) not in allowed:
            unexpected.append(item)
    hard_warnings = [w for w in warnings if "器件数量" in w or "网络集合" in w or "板框" in w]
    if hard_warnings:
        raise ReadbackMismatchError("回读差分出现非预期结构变化", details={"warnings": warnings, "diff": diff})
    if unexpected_removed:
        raise ReadbackMismatchError(
            "回读差分出现非预期图元删除",
            details={"removed": unexpected_removed[:10], "diff": diff},
        )
    if unexpected:
        raise ReadbackMismatchError(
            "回读差分出现不允许的图元类型",
            details={"unexpected": unexpected[:10]},
        )
    return {
        "status": "pass",
        "warnings": warnings,
        "diff_counts": diff.get("counts", {}),
        "accepted_line_resegmentation": sorted(accepted_removed_ids),
    }
