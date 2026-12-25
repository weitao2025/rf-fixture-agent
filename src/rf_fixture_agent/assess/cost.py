from __future__ import annotations

from typing import Any

from ..domain.models import DesignSnapshot, RiskFinding


COST_LEVELS = ("LOW", "MEDIUM", "HIGH", "UNVERIFIED", "UNASSESSED")


def _field(finding: RiskFinding | dict[str, Any], name: str, default: Any = None) -> Any:
    if isinstance(finding, dict):
        return finding.get(name, default)
    return getattr(finding, name, default)


def _cost(
    level: str,
    manufacturing: str,
    probe: str,
    other_rf_channels: str,
    summary: str,
    *,
    basis: str = "基于规则类型的工程经验估算，非加工报价或电磁仿真",
) -> dict[str, Any]:
    return {
        "cost_level": level,
        "manufacturing": manufacturing,
        "probe": probe,
        "other_rf_channels": other_rf_channels,
        "summary": summary,
        "estimation_basis": basis,
    }


_RULE_COSTS: dict[str, dict[str, Any]] = {
    "impedance_50ohm": _cost(
        "MEDIUM",
        "修改走线宽度会改变蚀刻/阻焊补偿窗口；目标线宽接近工艺上下限时需板厂确认。",
        "一般无直接探针影响；若改宽段连着测试点，需复核探针落点、焊盘和相邻探针空间。",
        "同一叠层上的其他射频通道需同步复核 50Ω 线宽与耦合间距，可能牵连多条走线。",
        "局部改线宽即可落地，但会牵动同层射频通道的阻抗一致性，属于中等代价。",
    ),
    "impedance_discontinuity": _cost(
        "MEDIUM",
        "线宽突变需要用锥形/阶梯过渡重画局部走线；RF 换层需补回流过孔，可能增加钻孔与局部重布。",
        "过渡段或回流过孔若靠近测试点，会压缩探针落点空间，需同步复核探针避让。",
        "过渡段和回流过孔会改变本通道及共享参考面的寄生参数，其他射频通道需同步复核。",
        "属于局部重布+补孔的组合修改，中等代价；更高置信度需在后续落地验证阶段用场求解器或 TDR 复核过渡段。",
    ),
    "harmonic_coupling": _cost(
        "MEDIUM",
        "拉开间距或增加屏蔽铜皮通常需要重布局部走线，可能增加过孔和铜皮加工。",
        "屏蔽铜皮或过孔若靠近测试点，会压缩探针落点空间，需要同步调整探针避让。",
        "屏蔽措施会改变共享参考面与寄生电容，必须复核其他射频通道的阻抗与隔离。",
        "属于局部重布+屏蔽的组合修改，中等代价，需全通道复核。",
    ),
    "rf_power_parallel_coupling": _cost(
        "MEDIUM",
        "拉开电源/RF 间距或增设 GND 屏蔽，可能需要局部重布和补过孔，DRC 需重跑。",
        "屏蔽铜皮靠近测试点时会影响探针可达性，应保留探针避让区。",
        "新增 GND 铜皮会改变共享参考面，其他射频通道的阻抗和耦合需同步复核。",
        "可通过局部重布或屏蔽解决，中等加工代价，不应自动挪动端口。",
    ),
    "rf_port_ground_continuity": _cost(
        "LOW",
        "补 GND 过孔/局部覆铜属于常规工序，一般不增加层数或特殊工艺。",
        "端口附近增加过孔可能阻挡探针，需保留环形探针避让区。",
        "共享地网络连通性改善通常有利于所有通道，但局部参考面变化仍需复核阻抗。",
        "局部补地成本低，是最优先考虑的工程化修复方向之一。",
    ),
    "test_point_clearance": _cost(
        "LOW",
        "移动测试点或调整焊盘属于局部几何修改，通常不改变叠层和工艺。",
        "直接影响探针行程、落点和夹具对位，必须同步更新测试程序与探针坐标。",
        "若测试点移出端口隔离区则无影响；若移动到其他 RF 通道附近，需复核耦合。",
        "改动局部、成本低，但探针程序与夹具需要同步更新。",
    ),
    "rf_high_current_crosstalk": _cost(
        "HIGH",
        "加宽或重布大电流走线涉及载流、温升、铜厚和热焊盘，可能触发层叠或结构变更。",
        "一般无直接探针影响；若大电流走线靠近测试点，需同步复核探针安全间距。",
        "重布大电流路径可能穿越其他射频通道，必须全通道复核串扰与回流。",
        "涉及载流与热设计，修改代价高，必须工程师评审后执行。",
    ),
    "test_port_isolation": _cost(
        "HIGH",
        "移动连接器/端口或增加屏蔽墙会牵动板框、结构件和装配，属于高风险改版。",
        "端口移动会改变探针和夹具对位，需要重新校准测试程序。",
        "屏蔽和共享地改变会影响所有端口对之间的隔离，需重新评估全端口矩阵。",
        "高代价改版，优先考虑屏蔽/吸波等不改端口的方案。",
    ),
    "probe_interference": _cost(
        "LOW",
        "缩短探针支线、补局部地焊盘/地过孔属于局部小改，通常无特殊工艺。",
        "直接改善探针接入和寄生，是最直接的探针可测性修复。",
        "局部地焊盘若过近可能改变 RF 线阻抗，需复核本通道及相邻通道。",
        "局部低成本修改，优先验证探针接触与阻抗影响。",
    ),
    "dfm_basic": _cost(
        "MEDIUM",
        "按具体 DFM 项可能是线宽、焊盘、过孔环宽或板边距修改，涉及板厂工艺能力确认。",
        "测试点直径和位置变化会直接影响探针接触面积、压力和相邻探针空间。",
        "线宽/焊盘变化可能改变 RF 通道阻抗与耦合，需按实际图元复核。",
        "DFM 修复项跨度大，默认中等代价，需按具体指标拆分确认。",
    ),
}


def estimate_change_cost(
    finding: RiskFinding | dict[str, Any],
    snapshot: DesignSnapshot,
    config: Any,
) -> dict[str, Any]:
    """Estimate engineering change cost for one risk recommendation.

    The estimate is intentionally conservative and rule-based.  It is not a
    fabrication quotation or an electromagnetic simulation result.  The three
    required dimensions are manufacturing, probe accessibility and impact on
    other RF channels.
    """

    rule_id = str(_field(finding, "rule_id", ""))
    metrics = dict(_field(finding, "metrics", {}) or {})
    template = dict(_RULE_COSTS.get(rule_id) or _cost(
        "MEDIUM",
        "按具体修改方案确认加工影响。",
        "按具体探针位置确认可测性影响。",
        "按共享参考面和通道耦合确认其他射频通道影响。",
        "未登记规则，按通用中等代价估算，需工程师复核。",
    ))

    if rule_id == "dfm_basic":
        if "width_mil" in metrics:
            template = _cost(
                "MEDIUM",
                "修改走线宽度需确认板厂最小/最大线宽与蚀刻补偿。",
                "一般不直接影响探针；若测试点连接该走线则需复核焊盘与落点。",
                "同层其他 RF 通道的阻抗与间距需同步复核。",
                "线宽类 DFM 修复为中等代价，需板厂与射频工程师共同确认。",
            )
        elif "pad_diameter_mm" in metrics:
            template = _cost(
                "LOW",
                "调整测试焊盘直径属于局部开窗/钢网变更，通常无特殊工艺。",
                "直接改变探针接触面积和相邻探针空间，必须同步更新探针程序。",
                "大焊盘可能增加寄生电容并对邻近 RF 通道产生轻微影响。",
                "焊盘类 DFM 修复局部且低成本，但探针程序需同步更新。",
            )
        elif "annular_ring_mm" in metrics:
            template = _cost(
                "MEDIUM",
                "调整过孔盘/钻孔会改变钻孔与环宽，需板厂确认最小钻孔和孔环能力。",
                "过孔环宽变化一般不直接改变探针落点，但附近过孔密度会影响探针避让。",
                "过孔与参考面变化会影响 RF 回流和阻抗，需复核相关通道。",
                "过孔类 DFM 修复涉及钻孔能力，属中等代价。",
            )
        elif "edge_margin_mm" in metrics:
            template = _cost(
                "MEDIUM",
                "板边距不足可能需要调整板框或移动焊盘/走线，涉及结构件与拼板。",
                "靠近板边的测试点会影响夹具夹持和探针可达性，需同步复核。",
                "板框调整会影响所有通道的参考地与结构装配，需全板复核。",
                "板边距修复可能牵动结构，属中等偏高风险。",
            )

    # Add concrete context when the rule exposes a computable target.
    target_width = metrics.get("target_width_mil")
    if rule_id == "impedance_50ohm" and target_width is not None:
        try:
            target_value = float(target_width)
        except (TypeError, ValueError):
            target_value = None
        if target_value is not None:
            template["summary"] = (
                f"目标线宽约 {target_value:.1f} mil；该修改为局部加工变更，"
                "但同层其他 RF 通道需同步复核阻抗一致性。"
            )
            template["target_width_mil"] = round(target_value, 2)

    template["cost_level"] = str(template.get("cost_level", "MEDIUM")).upper()
    template["estimation_basis"] = str(
        template.get("estimation_basis")
        or "基于规则类型的工程经验估算，非加工报价或电磁仿真"
    )
    template["disclaimer"] = "修改代价为工程经验估算，实际以板厂工艺、探针规格和结构评审为准。"
    return template


def default_cost_assessment(source: str = "fixed_rule") -> dict[str, Any]:
    """Return a safe placeholder when no cost estimate is available."""

    if source == "llm_geometry_reasoning":
        return _cost(
            "UNVERIFIED",
            "AI 建议未绑定具体 EDA 动作，加工影响需人工确认。",
            "AI 建议未绑定具体探针位置，探针影响需人工确认。",
            "AI 建议未量化对其他射频通道的影响，需人工复核。",
            "AI 推理建议的修改代价未经验证，禁止直接执行。",
            basis="AI 辅助，非确定性计算",
        )
    return _cost(
        "UNASSESSED",
        "待工程师按具体修改方案评估。",
        "待工程师按探针规格评估。",
        "待工程师按通道耦合与叠层评估。",
        "外部输入未附带修改代价，不能视为已评估。",
        basis="未评估",
    )
