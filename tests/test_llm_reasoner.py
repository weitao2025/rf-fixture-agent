from __future__ import annotations

import json
from types import SimpleNamespace

from rf_fixture_agent.assess import llm_reasoner
from rf_fixture_agent.domain.models import DesignSnapshot
from rf_fixture_agent.rules.engine import RuleEngine


def _llm_config(config, *, enabled: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        rules=config.rules,
        board_profile=config.board_profile,
        llm={
            "enabled": enabled,
            "base_url": "https://api.example.test/v1",
            "model": "test-model",
            "api_key_env": "TEST_LLM_API_KEY",
            "timeout_s": 5,
            "max_geometry_risks": 12,
            "max_extra_hypotheses": 3,
        },
    )


class _FakeResponse:
    def __init__(self, content: str):
        self._content = content

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self) -> bytes:
        return self._content.encode("utf-8")


def test_llm_geometry_reasoner_validates_ids_and_disclaimer(snapshot: DesignSnapshot, config, monkeypatch):
    llm_config = _llm_config(config)
    findings = RuleEngine(config).evaluate(snapshot)["findings"]
    content = json.dumps(
        {
            "risks": [
                {
                    "category": "rf_power_parallel",
                    "severity": "HIGH",
                    "confidence": "B",
                    "explanation": "PA_OUT 与 VBAT 的平行距离很小，存在电源耦合风险。",
                    "recommendation": "拉开间距并增加连续地屏蔽。",
                    "primitive_ids": ["l_gsm", "l_vbat", "NOT_A_REAL_ID"],
                },
                {
                    "category": "test_point_clearance",
                    "severity": "CRITICAL",
                    "confidence": "A",
                    "explanation": "伪造图元应被丢弃。",
                    "recommendation": "不应出现在结果中。",
                    "primitive_ids": ["NOT_A_REAL_ID"],
                },
            ],
            "notes": ["建议人工复核端口地回流。"],
        },
        ensure_ascii=False,
    )
    monkeypatch.setenv("TEST_LLM_API_KEY", "secret")
    monkeypatch.setattr(
        llm_reasoner.urllib.request,
        "urlopen",
        lambda request, timeout=60: _FakeResponse(
            json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False)
        ),
    )
    advisory = llm_reasoner.reason_about_geometry(snapshot, findings, {}, llm_config)
    assert advisory is not None
    assert advisory["enabled"] is True
    assert advisory["disclaimer"] == "本评估为辅助参考，不等同 SI/PI 仿真。"
    assert len(advisory["risks"]) == 1
    risk = advisory["risks"][0]
    assert risk["rule_id"] == "rf_power_parallel_coupling"
    assert risk["severity"] == "HIGH"
    assert risk["primitive_ids"] == ["l_gsm", "l_vbat"]
    assert risk["coordinates"]
    assert risk["reason"] == risk["explanation"]
    assert risk["recommendation"]


def test_llm_geometry_reasoner_disabled_returns_none(snapshot: DesignSnapshot, config):
    advisory = llm_reasoner.reason_about_geometry(
        snapshot,
        RuleEngine(config).evaluate(snapshot)["findings"],
        {},
        _llm_config(config, enabled=False),
    )
    assert advisory is None


def test_llm_geometry_reasoner_missing_key_is_non_blocking(snapshot: DesignSnapshot, config, monkeypatch):
    monkeypatch.delenv("TEST_LLM_API_KEY", raising=False)
    advisory = llm_reasoner.reason_about_geometry(
        snapshot,
        RuleEngine(config).evaluate(snapshot)["findings"],
        {},
        _llm_config(config),
    )
    assert advisory is not None
    assert advisory["enabled"] is False
    assert advisory["risks"] == []
    assert "API Key" in advisory["error"]
    assert advisory["disclaimer"] == "本评估为辅助参考，不等同 SI/PI 仿真。"


def test_risk_assessor_merges_llm_risk_into_risk_list(snapshot: DesignSnapshot, config, monkeypatch):
    from rf_fixture_agent.assess import risk_assessor
    from rf_fixture_agent.assess.risk_assessor import RiskAssessor

    def fake_reason(snapshot_arg, findings, summary, config_arg):
        return {
            "enabled": True,
            "engine": "llm_geometry_reasoning",
            "risks": [
                {
                    "rule_id": "rf_power_parallel_coupling",
                    "severity": "HIGH",
                    "score": 70.0,
                    "coordinates": [{"x": 1000.0, "y": 1200.0, "unit": "mil"}],
                    "primitive_ids": ["l_gsm"],
                    "nets": ["GSM_TX"],
                    "layer_ids": [1],
                    "metrics": {"source": "llm_geometry_reasoning"},
                    "reason": "LLM 辅助风险",
                    "recommendation": "增加间距",
                    "confidence": "B",
                    "explanation": "LLM 辅助风险",
                    "source": "llm_geometry_reasoning",
                }
            ],
            "notes": [],
            "disclaimer": "本评估为辅助参考，不等同 SI/PI 仿真。",
        }

    monkeypatch.setattr(risk_assessor, "reason_about_geometry", fake_reason)
    payload = RiskAssessor(config).assess(snapshot).to_dict()
    assert payload["summary"]["llm_risk_count"] == 1
    assert any(item.get("source") == "llm_geometry_reasoning" for item in payload["risk_list"])
    assert payload["llm_advisory"]["disclaimer"] == "本评估为辅助参考，不等同 SI/PI 仿真。"
