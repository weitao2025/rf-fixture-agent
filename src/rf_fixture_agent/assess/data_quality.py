from __future__ import annotations

from typing import Any

from ..domain.models import DesignSnapshot
from ..rules.base import stackup_is_usable


_GROUND_NET_NAMES = {"GND", "AGND", "PGND", "DGND", "EARTH", "SHIELD", "VSS"}


def snapshot_data_gaps(snapshot: DesignSnapshot) -> list[dict[str, Any]]:
    """Return explicit data gaps that must not be interpreted as zero risk."""

    gaps: list[dict[str, Any]] = []
    def gap(code: str, message: str) -> dict[str, Any]:
        return {
            "code": code,
            "message": message,
            "basis_label": "【硬规则】",
            "uncertainty": "基于真实快照字段存在性检查；缺失项不能被解释为无风险。",
        }

    if not snapshot.layers:
        gaps.append(gap("MISSING_LAYERS", "未读取到图层信息。"))
    if not snapshot.net_names:
        gaps.append(gap("MISSING_NETS", "未读取到网络信息。"))
    if not snapshot.pads:
        gaps.append(gap("MISSING_PADS", "未读取到焊盘/测试点信息。"))
    if not snapshot.lines and not snapshot.arcs and not snapshot.polylines:
        gaps.append(gap("MISSING_TRACKS", "未读取到走线、圆弧或折线信息。"))
    ground_nets = [name for name in snapshot.net_names if name.upper() in _GROUND_NET_NAMES]
    if not ground_nets:
        gaps.append(
            gap(
                "MISSING_GROUND_NET",
                "未识别到 GND/AGND/PGND 等接地网络，回流与端口地连续性无法评估。",
            )
        )
    elif not any(
        str(item.get("net", "")).upper() in {name.upper() for name in ground_nets}
        for collection in (snapshot.pours, snapshot.pads, snapshot.lines, snapshot.vias)
        for item in collection
    ):
        gaps.append(
            gap(
                "MISSING_GROUND_GEOMETRY",
                "存在接地网络但未读取到 GND 覆铜、焊盘、走线或过孔，地回流分析不可用。",
            )
        )
    if not snapshot.board_outline:
        gaps.append(gap("MISSING_BOARD_OUTLINE", "未读取到板框轮廓，坐标边界校验不可用。"))
    if not stackup_is_usable(snapshot):
        gaps.append(
            gap("MISSING_STACKUP", "叠层缺少铜层、介质厚度或介电常数，50Ω/参考平面分析不可用。")
        )
    return gaps


def has_minimum_pcb_data(snapshot: DesignSnapshot) -> bool:
    """Whether the snapshot contains enough geometry to avoid a false clean report."""

    return bool(
        snapshot.layers
        and snapshot.net_names
        and (snapshot.pads or snapshot.lines or snapshot.arcs or snapshot.pours)
    )
