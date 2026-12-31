from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any

from .geometry import Segment
from .units import mil_to_mm


@dataclass
class DesignSnapshot:
    project: dict[str, Any] = field(default_factory=dict)
    pcb: dict[str, Any] = field(default_factory=dict)
    layers: list[dict[str, Any]] = field(default_factory=list)
    stackup: dict[str, Any] = field(default_factory=dict)
    components: list[dict[str, Any]] = field(default_factory=list)
    pads: list[dict[str, Any]] = field(default_factory=list)
    nets: list[dict[str, Any]] = field(default_factory=list)
    lines: list[dict[str, Any]] = field(default_factory=list)
    arcs: list[dict[str, Any]] = field(default_factory=list)
    polylines: list[dict[str, Any]] = field(default_factory=list)
    pours: list[dict[str, Any]] = field(default_factory=list)
    poured: list[dict[str, Any]] = field(default_factory=list)
    vias: list[dict[str, Any]] = field(default_factory=list)
    board_outline: list[list[dict[str, float]]] = field(default_factory=list)
    drc: dict[str, Any] = field(default_factory=dict)
    extraction_meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DesignSnapshot":
        return cls(
            project=dict(data.get("project") or {}),
            pcb=dict(data.get("pcb") or {}),
            layers=list(data.get("layers") or []),
            stackup=dict(data.get("stackup") or {}),
            components=list(data.get("components") or []),
            pads=list(data.get("pads") or []),
            nets=list(data.get("nets") or []),
            lines=list(data.get("lines") or []),
            arcs=list(data.get("arcs") or []),
            polylines=list(data.get("polylines") or []),
            pours=list(data.get("pours") or []),
            poured=list(data.get("poured") or []),
            vias=list(data.get("vias") or []),
            board_outline=list(data.get("board_outline") or []),
            drc=dict(data.get("drc") or {}),
            extraction_meta=dict(data.get("extraction_meta") or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def net_names(self) -> set[str]:
        names = {str(n.get("name", "")) for n in self.nets}
        for collection in (self.pads, self.lines, self.arcs, self.pours, self.vias):
            names.update(str(item.get("net", "")) for item in collection if item.get("net"))
        return {name for name in names if name}

    def layer_map(self) -> dict[int, dict[str, Any]]:
        return {int(layer["id"]): layer for layer in self.layers}

    def copper_layers(self) -> list[dict[str, Any]]:
        """Return copper layers from either a raw or a normalized snapshot.

        Normalized loader JSON carries an explicit ``kind``/``is_copper``
        field.  The raw EDA snapshot only exposes ``type`` (``SIGNAL`` for
        every signal/inner copper layer, ids 1/2 and 15..46) plus the
        built-in layer ids, so the same id ranges the loader normalizer uses
        are applied here as a fallback.
        """

        copper: list[dict[str, Any]] = []
        for layer in self.layers:
            if "is_copper" in layer:
                if layer.get("is_copper"):
                    copper.append(layer)
                continue
            kind = layer.get("kind")
            if kind is not None:
                if str(kind).strip().lower() == "copper":
                    copper.append(layer)
                continue
            layer_type = str(layer.get("type") or "").strip().upper()
            if layer_type in {"COPPER", "PLANE", "TOP", "BOTTOM", "INNER"}:
                copper.append(layer)
                continue
            try:
                layer_id = int(layer.get("id")) if layer.get("id") is not None else None
            except (TypeError, ValueError):
                layer_id = None
            if layer_id in {1, 2} or (layer_id is not None and 15 <= layer_id <= 44):
                copper.append(layer)
        return copper

    @property
    def board_bbox_mil(self) -> tuple[float, float, float, float] | None:
        points: list[tuple[float, float]] = []
        for polygon in self.board_outline:
            points.extend((float(p["x"]), float(p["y"])) for p in polygon)
        if not points:
            for pad in self.pads:
                points.append((float(pad["x"]), float(pad["y"])))
        if not points:
            return None
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        return min(xs), min(ys), max(xs), max(ys)

    def trace_segments_mm(self) -> list[dict[str, Any]]:
        segments: list[dict[str, Any]] = []
        for line in self.lines:
            segments.append({
                "id": line["id"],
                "type": "LINE",
                "net": line.get("net", ""),
                "layer": int(line.get("layer", 1)),
                "width_mm": mil_to_mm(float(line.get("width", 0))),
                "segment": (
                    mil_to_mm(float(line["x1"])),
                    mil_to_mm(float(line["y1"])),
                    mil_to_mm(float(line["x2"])),
                    mil_to_mm(float(line["y2"])),
                ),
            })
        for arc in self.arcs:
            segments.append({
                "id": arc["id"],
                "type": "ARC",
                "net": arc.get("net", ""),
                "layer": int(arc.get("layer", 1)),
                "width_mm": mil_to_mm(float(arc.get("width", 0))),
                "segment": (
                    mil_to_mm(float(arc["x1"])),
                    mil_to_mm(float(arc["y1"])),
                    mil_to_mm(float(arc["x2"])),
                    mil_to_mm(float(arc["y2"])),
                ),
                "arc_angle": arc.get("angle"),
            })
        return segments

    def fingerprint(self) -> str:
        payload = json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def counts(self) -> dict[str, int]:
        return {
            "layers": len(self.layers),
            "nets": len(self.nets),
            "components": len(self.components),
            "pads": len(self.pads),
            "lines": len(self.lines),
            "arcs": len(self.arcs),
            "polylines": len(self.polylines),
            "pours": len(self.pours),
            "vias": len(self.vias),
        }


@dataclass
class ActionSpec:
    op: str
    params: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"op": self.op, "params": self.params}


@dataclass
class ChangePlan:
    instruction: str
    actions: list[ActionSpec]
    base_snapshot_id: str = ""
    dry_run: bool = False
    constraints: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "instruction": self.instruction,
            "base_snapshot_id": self.base_snapshot_id,
            "dry_run": self.dry_run,
            "constraints": self.constraints,
            "actions": [a.to_dict() for a in self.actions],
        }


@dataclass
class RiskFinding:
    rule_id: str
    severity: str
    score: float
    coordinates: list[dict[str, Any]]
    primitive_ids: list[str]
    nets: list[str]
    layer_ids: list[int]
    metrics: dict[str, Any]
    reason: str
    recommendation: str
    confidence: str = "B"
    basis_label: str = "【硬规则】"
    uncertainty: str = "固定规则阈值判定，结果可离线复现；需工程师复核物理准确性。"
    cost_assessment: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ChangeRecord:
    op: str
    primitive_type: str
    primitive_id: str
    before: Any
    after: Any
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AssessmentResult:
    findings: list[RiskFinding]
    generated_at: str
    summary: dict[str, Any] = field(default_factory=dict)
    llm_advisory: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        fixed_risks = []
        for finding in self.findings:
            item = finding.to_dict()
            item["source"] = item.get("source") or "fixed_rule"
            item["basis_label"] = "【硬规则】"
            if not item.get("uncertainty"):
                item["uncertainty"] = {
                    "A": "固定规则基于真实工程快照与显式阈值计算，可离线复现；物理准确性仍受一阶公式与几何近似限制。",
                    "B": "固定规则基于真实工程快照，但部分输入为近似或存在数据缺口，建议工程师复核。",
                    "C": "数据不足或关键几何为估算，结论置信度低；不得据此判定工程合格。",
                }.get(str(item.get("confidence", "B")).upper(), "固定规则阈值判定，结果可离线复现；需工程师复核。")
            if not item.get("cost_assessment"):
                item["cost_assessment"] = {
                    "cost_level": "UNASSESSED",
                    "manufacturing": "待工程师按具体修改方案评估。",
                    "probe": "待工程师按探针规格评估。",
                    "other_rf_channels": "待工程师按通道耦合与叠层评估。",
                    "summary": "外部输入未附带修改代价，不能视为已评估。",
                    "estimation_basis": "未评估",
                }
            fixed_risks.append(item)
        llm_risks = []
        for item in ((self.llm_advisory or {}).get("risks") or []):
            if isinstance(item, dict):
                risk = dict(item)
                risk["source"] = risk.get("source") or "llm_geometry_reasoning"
                risk["basis_label"] = "【AI推理】"
                if not risk.get("uncertainty"):
                    risk["uncertainty"] = {
                        "A": "低不确定性：几何摘要较完整，但仍是启发式推理，未进行电磁场求解。",
                    "B": "中不确定性：几何摘要或规则上下文存在缺口，结论需工程师复核；未进行电磁场求解。",
                    "C": "高不确定性：关键数据不足，仅作为排查线索，不能作为判定依据；未进行电磁场求解。",
                    }.get(str(risk.get("confidence", "B")).upper(), "AI 推理仅基于几何摘要，未做场求解，需工程师复核。")
                if not risk.get("cost_assessment"):
                    risk["cost_assessment"] = {
                        "cost_level": "UNVERIFIED",
                        "manufacturing": "AI 建议未绑定具体 EDA 动作，加工影响需人工确认。",
                        "probe": "AI 建议未绑定具体探针位置，探针影响需人工确认。",
                        "other_rf_channels": "AI 建议未量化对其他射频通道的影响，需人工复核。",
                        "summary": "AI 推理建议的修改代价未经验证，禁止直接执行。",
                        "estimation_basis": "AI 辅助，非确定性计算",
                    }
                llm_risks.append(risk)
        summary = dict(self.summary)
        summary.setdefault("rule_conflicts", [])
        summary.setdefault("rule_conflict_count", len(summary.get("rule_conflicts") or []))
        summary.setdefault(
            "basis_counts",
            {"fixed_rule": len(fixed_risks), "llm_reasoning": len(llm_risks)},
        )
        return {
            "generated_at": self.generated_at,
            "summary": summary,
            "findings": fixed_risks,
            "risk_list": fixed_risks + llm_risks,
            "llm_advisory": self.llm_advisory,
        }
