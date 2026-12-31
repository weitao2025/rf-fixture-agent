from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .generator import normalize_assessment


CSV_COLUMNS = (
    "index",
    "rule_id",
    "severity",
    "score",
    "confidence",
    "source",
    "basis_label",
    "nets",
    "layer_ids",
    "coordinates_mil",
    "primitive_ids",
    "reason",
    "recommendation",
    "uncertainty",
    "cost_level",
    "cost_summary",
)


def _coordinates_text(coordinates: Any) -> str:
    if not isinstance(coordinates, list):
        return ""
    parts: list[str] = []
    for coordinate in coordinates:
        if not isinstance(coordinate, dict):
            continue
        x_value = coordinate.get("x")
        y_value = coordinate.get("y")
        if x_value is None or y_value is None:
            continue
        parts.append(f"({float(x_value):.2f}, {float(y_value):.2f}) mil")
    return "; ".join(parts)


def _source_label(item: dict[str, Any]) -> str:
    """Collapse normalizer labels back into the two exported risk origins.

    ``normalize_assessment`` rewrites unknown origins to ``external`` for the
    HTML report, which would make fixed-rule and LLM rows indistinguishable in
    the CSV.  The basis label is authoritative here.
    """

    source = str(item.get("source") or "").strip()
    basis = str(item.get("basis_label") or "")
    if source.startswith("llm") or "AI推理" in basis:
        return "llm_geometry_reasoning"
    return "fixed_rule"


def risk_csv_rows(payload: dict[str, Any] | list[Any]) -> list[dict[str, Any]]:
    """Flatten a risk assessment payload into Excel-friendly rows.

    Accepts the same shapes as the HTML report generator: ``risk_assessment.json``,
    ``risk`` command output, or a bare risk-list array.  Fixed-rule findings and
    LLM advisory risks are both exported, with ``source``/``basis_label`` kept so
    an engineer can filter them in Excel.
    """

    assessment = normalize_assessment(payload)
    items: list[dict[str, Any]] = list(assessment.get("findings") or [])
    items.extend((assessment.get("llm_advisory") or {}).get("risks") or [])
    rows: list[dict[str, Any]] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        cost = dict(item.get("cost_assessment") or {})
        rows.append(
            {
                "index": index,
                "rule_id": str(item.get("rule_id") or ""),
                "severity": str(item.get("severity") or "INFO"),
                "score": item.get("score"),
                "confidence": str(item.get("confidence") or ""),
                "source": _source_label(item),
                "basis_label": str(item.get("basis_label") or ""),
                "nets": " / ".join(str(value) for value in (item.get("nets") or [])),
                "layer_ids": " / ".join(str(value) for value in (item.get("layer_ids") or [])),
                "coordinates_mil": _coordinates_text(item.get("coordinates")),
                "primitive_ids": " / ".join(str(value) for value in (item.get("primitive_ids") or [])),
                "reason": str(item.get("reason") or item.get("explanation") or ""),
                "recommendation": str(item.get("recommendation") or ""),
                "uncertainty": str(item.get("uncertainty") or ""),
                "cost_level": str(cost.get("cost_level") or ""),
                "cost_summary": str(cost.get("summary") or ""),
            }
        )
    return rows


def write_risk_csv(
    output_path: str | Path,
    payload: dict[str, Any] | list[Any],
    *,
    project_file: str = "",
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Write risk rows as UTF-8-with-BOM CSV so Excel shows Chinese correctly.

    Plain UTF-8 CSV opened by Excel on a Chinese Windows machine is the same
    class of encoding bug as the garbled log output; the BOM makes Excel pick
    UTF-8 instead of the ANSI code page.
    """

    rows = risk_csv_rows(payload)
    target = Path(output_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(CSV_COLUMNS), extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        temporary.replace(target)
    finally:
        if temporary.exists():
            try:
                temporary.unlink()
            except OSError:
                pass
    return {
        "status": "ok",
        "output": str(target),
        "project_file": str(project_file or ""),
        "rows": len(rows),
        "encoding": "utf-8-sig",
        "generated_at": generated_at or datetime.now(timezone.utc).isoformat(),
    }
