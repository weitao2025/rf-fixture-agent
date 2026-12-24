from __future__ import annotations

import pytest

from rf_fixture_agent.errors import IntentError
from rf_fixture_agent.orchestrator import RfFixtureAgent


# 动作可识别、但缺少网络槽位：这正是 LLM 消歧该介入的失败点。
AMBIGUOUS_INSTRUCTION = "把顶层走线宽度从 12 mil 改成 0.7 mm"
COMPLETE_INSTRUCTION = "把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。"


def test_deterministic_parse_does_not_call_llm(config, snapshot, monkeypatch):
    import rf_fixture_agent.orchestrator as orchestrator_module

    def _fail(*args, **kwargs):
        raise AssertionError("确定性解析成功时不应调用 LLM")

    monkeypatch.setattr(orchestrator_module, "resolve_intent_hints", _fail)
    agent = RfFixtureAgent(config)
    plan, intent_llm = agent._plan_with_optional_llm(
        COMPLETE_INSTRUCTION,
        snapshot,
        True,
    )
    assert plan.actions[0].params["net"] == "GSM_TX"
    assert intent_llm["enabled"] is False
    assert "未调用 LLM" in intent_llm["note"]


def test_llm_hint_resolves_ambiguous_net_after_deterministic_failure(
    config, snapshot, monkeypatch
):
    import rf_fixture_agent.orchestrator as orchestrator_module

    monkeypatch.setattr(
        orchestrator_module,
        "resolve_intent_hints",
        lambda *args, **kwargs: {
            "enabled": True,
            "model": "test-model",
            "hints": {"target_net": "GSM_TX"},
            "confidence": "B",
            "evidence": "指令提到射频主通道",
        },
    )
    agent = RfFixtureAgent(config)
    plan, intent_llm = agent._plan_with_optional_llm(
        AMBIGUOUS_INSTRUCTION,
        snapshot,
        True,
    )
    assert plan.actions[0].params["net"] == "GSM_TX"
    assert plan.actions[0].params["target_width_mil"] == pytest.approx(
        27.559055, rel=1e-6
    )
    assert intent_llm["hints"] == {"target_net": "GSM_TX"}


def test_hallucinated_hint_is_rejected_by_strict_parser(config, snapshot, monkeypatch):
    import rf_fixture_agent.orchestrator as orchestrator_module

    monkeypatch.setattr(
        orchestrator_module,
        "resolve_intent_hints",
        lambda *args, **kwargs: {
            "enabled": True,
            "hints": {"target_net": "NOT_A_NET"},
        },
    )
    agent = RfFixtureAgent(config)
    with pytest.raises(IntentError):
        agent._plan_with_optional_llm(AMBIGUOUS_INSTRUCTION, snapshot, True)


def test_llm_disabled_never_calls_resolver(config, snapshot, monkeypatch):
    import rf_fixture_agent.orchestrator as orchestrator_module

    def _fail(*args, **kwargs):
        raise AssertionError("LLM 关闭时不应调用消歧接口")

    monkeypatch.setattr(orchestrator_module, "resolve_intent_hints", _fail)
    agent = RfFixtureAgent(config)
    with pytest.raises(IntentError):
        agent._plan_with_optional_llm(AMBIGUOUS_INSTRUCTION, snapshot, False)
