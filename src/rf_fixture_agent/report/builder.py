from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..assess.data_quality import snapshot_data_gaps
from ..assess.cost import default_cost_assessment
from ..domain.models import DesignSnapshot
from .svg import render_board_svg


def _compact(value: Any, limit: int = 140) -> str:
    if value is None:
        return "—"
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _describe_record(record: dict[str, Any] | None, primitive_type: str | None) -> str:
    """Render a compact engineering summary instead of truncated raw JSON."""

    if not record:
        return "—"
    kind = str(primitive_type or "").upper()
    if kind == "PAD":
        diameter = max(float(record.get("width") or 0), float(record.get("height") or 0))
        return (
            f"PAD {record.get('number', record.get('id', ''))} | {record.get('net', '')} | "
            f"L{record.get('layer', '')} | ({float(record.get('x') or 0):.2f}, "
            f"{float(record.get('y') or 0):.2f}) mil | D={diameter:.2f} mil"
        )
    if kind == "LINE":
        return (
            f"LINE {record.get('net', '')} | L{record.get('layer', '')} | "
            f"{float(record.get('width') or 0):.2f} mil | "
            f"({float(record.get('x1') or 0):.2f},{float(record.get('y1') or 0):.2f}) → "
            f"({float(record.get('x2') or 0):.2f},{float(record.get('y2') or 0):.2f})"
        )
    if kind == "POUR":
        outline = record.get("outline")
        size = ""
        if isinstance(outline, list) and len(outline) >= 5 and str(outline[0]).upper() == "R":
            width_mil = float(outline[3] or 0)
            height_mil = float(outline[4] or 0)
            size = (
                f"{width_mil:.2f}×{height_mil:.2f} mil "
                f"({width_mil * 0.0254:.2f}×{height_mil * 0.0254:.2f} mm) | "
            )
        requested_priority = record.get("requested_priority")
        priority_text = f"priority={record.get('priority', '')}"
        if requested_priority is not None:
            priority_text += f" (requested {requested_priority})"
        return (
            f"POUR {record.get('name', record.get('id', ''))} | {record.get('net', '')} | "
            f"L{record.get('layer', '')} | {size}{priority_text}"
        )
    if kind == "VIA":
        return (
            f"VIA {record.get('net', '')} | ({float(record.get('x') or 0):.2f}, "
            f"{float(record.get('y') or 0):.2f}) mil"
        )
    if kind == "COMPONENT":
        return (
            f"COMPONENT {record.get('designator', record.get('id', ''))} | "
            f"({float(record.get('x') or 0):.2f}, {float(record.get('y') or 0):.2f}) mil"
        )
    return _compact(record)


def build_html(
    *,
    title: str,
    project_name: str,
    project_file: str,
    before: DesignSnapshot,
    after: DesignSnapshot,
    assessment: dict[str, Any],
    diff: dict[str, Any],
    manifest: dict[str, Any],
    generated_at: str,
    rules: dict[str, Any],
) -> str:
    template_dir = Path(__file__).parent / "templates"
    env = Environment(
        loader=FileSystemLoader(str(template_dir)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template("report.html.j2")
    findings = list(assessment.get("findings") or [])
    llm_risks = list((assessment.get("llm_advisory") or {}).get("risks") or [])
    display_findings = []
    board_risks = []
    for index, finding in enumerate(findings, start=1):
        if not isinstance(finding, dict):
            continue
        item = dict(finding)
        item.setdefault("source", "fixed_rule")
        item["basis_label"] = "【硬规则】"
        if not item.get("uncertainty"):
            item["uncertainty"] = "固定规则阈值判定，结果可离线复现；需工程师复核物理准确性。"
        if not item.get("cost_assessment"):
            item["cost_assessment"] = default_cost_assessment(item.get("source", "fixed_rule"))
        display_findings.append(item)
        board_risks.append({**item, "marker_label": str(index)})
    display_llm_risks = []
    for index, risk in enumerate(llm_risks, start=1):
        if not isinstance(risk, dict):
            continue
        item = dict(risk)
        item["source"] = "llm_geometry_reasoning"
        item["basis_label"] = "【AI推理】"
        if not item.get("uncertainty"):
            item["uncertainty"] = "AI 推理仅基于几何摘要，未做场求解，结论需工程师复核。"
        if not item.get("cost_assessment"):
            item["cost_assessment"] = default_cost_assessment("llm_geometry_reasoning")
        display_llm_risks.append(item)
        board_risks.append({**item, "marker_label": f"L{index}"})
    llm_advisory = assessment.get("llm_advisory")
    if isinstance(llm_advisory, dict):
        llm_advisory = {**llm_advisory, "risks": display_llm_risks}
    changes = []
    requested_pours: dict[str, dict[str, Any]] = {}
    for action in manifest.get("concrete_actions") or []:
        if not isinstance(action, dict) or action.get("op") != "add_isolation_copper":
            continue
        params = action.get("params") or {}
        name = str(params.get("name") or "")
        if name:
            requested_pours[name] = params
    for record in diff.get("change_records") or []:
        primitive_type = record.get("primitive_type")
        if primitive_type == "POUR" and record.get("after"):
            after_record = dict(record["after"])
            requested = requested_pours.get(str(after_record.get("name") or ""))
            if requested:
                after_record["requested_priority"] = requested.get("priority")
            record = {**record, "after": after_record}
        changes.append(
            {
                "op": record.get("op"),
                "primitive_type": primitive_type,
                "primitive_id": record.get("primitive_id"),
                "before_compact": _describe_record(record.get("before"), primitive_type),
                "after_compact": _describe_record(record.get("after"), primitive_type),
            }
        )
    summary = dict(assessment.get("summary") or {})
    summary.setdefault("total", len(display_findings) + len(display_llm_risks))
    if not summary.get("highest_severity"):
        severity_order = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO")
        severity_values = [
            str(item.get("severity") or "INFO").upper()
            for item in [*display_findings, *display_llm_risks]
        ]
        summary["highest_severity"] = next(
            (level for level in severity_order if level in severity_values),
            "NONE",
        )
    if summary.get("highest_score") is None:
        summary["highest_score"] = max(
            (float(item.get("score") or 0.0) for item in [*display_findings, *display_llm_risks]),
            default=0.0,
        )
    summary.setdefault(
        "basis_counts",
        {
            "fixed_rule": len(display_findings),
            "llm_reasoning": len(display_llm_risks),
        },
    )
    rule_conflicts = [
        item for item in (summary.get("rule_conflicts") or []) if isinstance(item, dict)
    ]
    data_gaps = snapshot_data_gaps(after)
    if not data_gaps and isinstance(summary.get("data_gaps"), list):
        data_gaps = list(summary["data_gaps"])
    counts = after.counts()
    before_meta = before.extraction_meta or {}
    after_meta = after.extraction_meta or {}
    return template.render(
        title=title,
        project_name=project_name,
        project_file=project_file,
        generated_at=generated_at,
        summary=summary,
        findings=display_findings,
        rule_conflicts=rule_conflicts,
        changes=changes,
        counts=counts,
        board_svg=render_board_svg(after, board_risks),
        before_hash=before_meta.get("project_hash", ""),
        after_hash=after_meta.get("project_hash", ""),
        cli_version=after_meta.get("cli_version") or before_meta.get("cli_version") or "",
        session_id=after_meta.get("session_id") or before_meta.get("session_id") or "",
        drc_before=(before.drc or {}).get("totalCount"),
        drc_after=(after.drc or {}).get("totalCount"),
        data_gaps=data_gaps,
        llm_advisory=llm_advisory,
        disclaimer=rules.get("disclaimer")
        or "本评估为辅助参考，不等同 SI/PI 仿真。仅辅助评估，不能替代射频仿真或实验室测量。仿真与 TDR 实测属于后续落地验证环节，不属于当前交付范围。",
        rule_version=str(manifest.get("rule_version", "rules-v1")),
    )


def write_report(
    output_path: str | Path,
    *,
    title: str,
    project_name: str,
    project_file: str,
    before: DesignSnapshot,
    after: DesignSnapshot,
    assessment: dict[str, Any],
    diff: dict[str, Any],
    manifest: dict[str, Any],
    generated_at: str,
    rules: dict[str, Any],
) -> Path:
    html = build_html(
        title=title,
        project_name=project_name,
        project_file=project_file,
        before=before,
        after=after,
        assessment=assessment,
        diff=diff,
        manifest=manifest,
        generated_at=generated_at,
        rules=rules,
    )
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8-sig", newline="\n") as handle:
        handle.write(html)
    return target
