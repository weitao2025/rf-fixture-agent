from __future__ import annotations

import pytest

from rf_fixture_agent.actions.planner import ActionPlanner
from rf_fixture_agent.domain.models import ActionSpec, ChangePlan, DesignSnapshot
from rf_fixture_agent.errors import ParameterValidationError, PrecheckError
from rf_fixture_agent.intent.parser import RuleIntentParser
from rf_fixture_agent.intent.validator import validate_plan


def test_parse_add_test_point(snapshot: DesignSnapshot, config):
    parser = RuleIntentParser()
    plan = parser.parse(
        "在 J1 的 GSM_TX 网络附近、连接器右侧 4 mm 处新增一个直径 2 mm 的测试点，放到顶层。",
        snapshot,
        config.board_profile,
    )
    assert len(plan.actions) == 1
    action = plan.actions[0]
    assert action.op == "add_test_point"
    assert action.params["net"] == "GSM_TX"
    assert action.params["anchor"] == "J1"
    assert action.params["offset_mm"] == pytest.approx(4.0)
    assert action.params["diameter_mm"] == pytest.approx(2.0)
    assert action.params["layer"] == 1


def test_parse_change_trace_width(snapshot: DesignSnapshot, config):
    parser = RuleIntentParser()
    plan = parser.parse(
        "把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。",
        snapshot,
        config.board_profile,
    )
    action = plan.actions[0]
    assert action.op == "change_trace_width"
    assert action.params["expected_width_mil"] == pytest.approx(12.0)
    assert action.params["target_width_mil"] == pytest.approx(20.0)


def test_parse_isolation_copper(snapshot: DesignSnapshot, config):
    parser = RuleIntentParser()
    plan = parser.parse(
        "在 GSM_TX 和 VBAT 平行段之间增加一块宽度 3 mm 的 GND 隔离铜皮，放在顶层，优先级 5。",
        snapshot,
        config.board_profile,
    )
    action = plan.actions[0]
    assert action.op == "add_isolation_copper"
    assert action.params["net_a"] == "GSM_TX"
    assert action.params["net_b"] == "VBAT"
    assert action.params["ground_net"] == "GND"
    assert action.params["width_mm"] == pytest.approx(3.0)
    assert action.params["priority"] == 5


def test_parse_adjust_port_layout(snapshot: DesignSnapshot, config):
    parser = RuleIntentParser()
    plan = parser.parse(
        "将 J1 向板内平移 2 mm，保持现有简单直线连接。",
        snapshot,
        config.board_profile,
    )
    action = plan.actions[0]
    assert action.op == "adjust_port_layout"
    assert action.params["target"] == "J1"
    assert action.params["direction"] == "inward"
    assert action.params["offset_mm"] == pytest.approx(2.0)


def test_planner_builds_four_action_types(snapshot: DesignSnapshot, config):
    parser = RuleIntentParser()
    planner = ActionPlanner(config, config.board_profile)
    instructions = [
        "在 J1 的 GSM_TX 网络附近、连接器右侧 4 mm 处新增一个直径 2 mm 的测试点，放到顶层。",
        "把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。",
        "在 GSM_TX 和 VBAT 平行段之间增加一块宽度 3 mm 的 GND 隔离铜皮，放在顶层，优先级 5。",
        "将 J1 向板内平移 2 mm，保持现有简单直线连接。",
    ]
    actions = [planner.build(parser.parse(text, snapshot, config.board_profile), snapshot)[0] for text in instructions]
    assert [item["op"] for item in actions] == [
        "add_test_point",
        "change_trace_width",
        "add_isolation_copper",
        "adjust_port_layout",
    ]
    assert actions[0]["params"]["diameter"] == pytest.approx(78.74015748, rel=1e-5)
    assert actions[1]["params"]["target_width"] == pytest.approx(20.0)
    assert actions[2]["params"]["height"] == pytest.approx(118.11023622, rel=1e-6)
    assert actions[3]["params"]["target_type"] == "PAD"


def test_validator_rejects_unknown_net(snapshot: DesignSnapshot, config):
    plan = ChangePlan(
        instruction="bad",
        actions=[ActionSpec("change_trace_width", {"net": "NOT_A_NET", "target_width_mil": 20})],
    )
    with pytest.raises(ParameterValidationError):
        validate_plan(plan, snapshot, config)


def test_validator_rejects_out_of_range_width(snapshot: DesignSnapshot, config):
    plan = ChangePlan(
        instruction="bad",
        actions=[ActionSpec("change_trace_width", {"net": "GSM_TX", "target_width_mil": 500})],
    )
    with pytest.raises(ParameterValidationError):
        validate_plan(plan, snapshot, config)


def test_parser_rejects_unsupported_instruction(snapshot: DesignSnapshot, config):
    parser = RuleIntentParser()
    with pytest.raises(Exception) as error:
        parser.parse("自动完成整板布局布线并优化所有阻抗。", snapshot, config.board_profile)
    assert "INTENT" in error.value.__class__.__name__.upper() or "Intent" in error.value.__class__.__name__


def test_planner_rejects_width_change_that_violates_clearance(snapshot: DesignSnapshot, config):
    snapshot.lines = [
        {"id": "rf1", "net": "GSM_TX", "layer": 1, "x1": 0, "y1": 1000, "x2": 2000, "y2": 1000, "width": 12},
        {"id": "pwr1", "net": "VBAT", "layer": 1, "x1": 0, "y1": 1010, "x2": 2000, "y2": 1010, "width": 12},
    ]
    snapshot.pads = []
    plan = ChangePlan(
        instruction="widening conflict",
        actions=[ActionSpec("change_trace_width", {"net": "GSM_TX", "layer": 1, "target_width_mil": 60})],
    )
    planner = ActionPlanner(config, config.board_profile)
    with pytest.raises(PrecheckError, match="间距安全约束"):
        planner.build(plan, snapshot)
