from __future__ import annotations

import csv
from pathlib import Path

from rf_fixture_agent.report.csv_export import risk_csv_rows, write_risk_csv


def _assessment_payload() -> dict:
    return {
        "findings": [
            {
                "rule_id": "impedance_50ohm",
                "severity": "HIGH",
                "score": 72.5,
                "confidence": "A",
                "nets": ["GSM_TX"],
                "layer_ids": [1],
                "coordinates": [{"x": 1200.0, "y": 1250.0, "unit": "mil"}],
                "primitive_ids": ["l_gsm"],
                "reason": "50Ω 阻抗偏离：估算 61.2 Ω。",
                "recommendation": "按叠层重新计算线宽，并用 TDR 复核。",
                "cost_assessment": {
                    "cost_level": "MEDIUM",
                    "summary": "局部改线宽即可落地。",
                },
            }
        ],
        "llm_advisory": {
            "risks": [
                {
                    "rule_id": "rf_power_parallel_coupling",
                    "severity": "MEDIUM",
                    "score": 50.0,
                    "confidence": "B",
                    "nets": ["PA_OUT", "VBAT"],
                    "layer_ids": [1],
                    "coordinates": [{"x": 900.0, "y": 1150.0, "unit": "mil"}],
                    "primitive_ids": ["l_pa", "l_vbat"],
                    "reason": "AI 辅助判断：平行段存在电源耦合风险。",
                    "recommendation": "拉开间距并增加地屏蔽。",
                    "source": "llm_geometry_reasoning",
                }
            ]
        },
    }


def test_risk_csv_rows_flattens_fixed_and_llm_risks():
    rows = risk_csv_rows(_assessment_payload())
    assert len(rows) == 2
    assert rows[0]["rule_id"] == "impedance_50ohm"
    assert rows[0]["source"] == "fixed_rule"
    assert rows[0]["coordinates_mil"] == "(1200.00, 1250.00) mil"
    assert rows[1]["source"] == "llm_geometry_reasoning"
    assert rows[1]["nets"] == "PA_OUT / VBAT"


def test_risk_csv_rows_accepts_bare_risk_list():
    rows = risk_csv_rows(
        [
            {
                "rule_id": "harmonic_coupling",
                "severity": "LOW",
                "reason": "谐波耦合线索",
                "recommendation": "增加隔离",
            }
        ]
    )
    assert len(rows) == 1
    assert rows[0]["rule_id"] == "harmonic_coupling"


def test_write_risk_csv_uses_utf8_bom_and_keeps_chinese(tmp_path: Path):
    target = tmp_path / "risks.csv"
    result = write_risk_csv(target, _assessment_payload(), project_file="demo.eprj3")
    assert result["status"] == "ok"
    assert result["rows"] == 2
    raw = target.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    with target.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert list(rows[0]) [0] == "index"
    assert rows[0]["reason"].startswith("50Ω 阻抗偏离")
    assert rows[1]["recommendation"] == "拉开间距并增加地屏蔽。"


def test_write_risk_csv_creates_parent_directory(tmp_path: Path):
    target = tmp_path / "nested" / "out" / "risks.csv"
    result = write_risk_csv(target, {"findings": []})
    assert result["rows"] == 0
    assert target.is_file()
