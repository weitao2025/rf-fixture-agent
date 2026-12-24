from __future__ import annotations

import csv
import json
from pathlib import Path

from rf_fixture_agent.cli import main


def _risk_payload() -> dict:
    return {
        "project_file": "sample/gsm_harmonic_fixture/gsm_harmonic_fixture.eprj3",
        "findings": [
            {
                "rule_id": "impedance_discontinuity",
                "severity": "HIGH",
                "score": 76.0,
                "confidence": "A",
                "nets": ["GSM_TX"],
                "layer_ids": [1],
                "coordinates": [{"x": 1500.0, "y": 1250.0, "unit": "mil"}],
                "primitive_ids": ["rf_wide", "rf_narrow"],
                "reason": "GSM_TX 线宽突变，宽度比 3.33。",
                "recommendation": "采用锥形过渡并用 TDR 复核。",
                "cost_assessment": {"cost_level": "MEDIUM", "summary": "局部重布。"},
            }
        ],
        "llm_advisory": {
            "risks": [
                {
                    "rule_id": "harmonic_coupling",
                    "severity": "MEDIUM",
                    "confidence": "B",
                    "nets": ["GSM_TX", "HARM_MEAS"],
                    "reason": "AI 辅助线索。",
                    "recommendation": "增加隔离。",
                    "source": "llm_geometry_reasoning",
                }
            ]
        },
    }


def test_export_risk_csv_cli_writes_excel_friendly_file(tmp_path: Path, capsys):
    risks = tmp_path / "risk_assessment.json"
    risks.write_text(json.dumps(_risk_payload(), ensure_ascii=False), encoding="utf-8")
    output = tmp_path / "nested" / "risks.csv"

    assert main(["export-risk-csv", "--risks", str(risks), "--output", str(output)]) == 0

    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "ok"
    assert result["rows"] == 2
    assert result["project_file"].endswith("gsm_harmonic_fixture.eprj3")
    assert output.read_bytes().startswith(b"\xef\xbb\xbf")
    with output.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["rule_id"] for row in rows] == [
        "impedance_discontinuity",
        "harmonic_coupling",
    ]
    assert [row["source"] for row in rows] == ["fixed_rule", "llm_geometry_reasoning"]
    assert "线宽突变" in rows[0]["reason"]


def test_export_risk_csv_cli_rejects_missing_file(tmp_path: Path, capsys):
    output = tmp_path / "risks.csv"
    code = main(
        [
            "export-risk-csv",
            "--risks",
            str(tmp_path / "missing.json"),
            "--output",
            str(output),
        ]
    )

    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "PARAM_INVALID"
    assert not output.exists()


def test_export_risk_csv_cli_accepts_utf8_bom_json(tmp_path: Path, capsys):
    """PowerShell/Notepad 写出的风险 JSON 带 BOM，不能被误判为损坏文件。"""

    risks = tmp_path / "risk_bom.json"
    risks.write_text(
        json.dumps(_risk_payload(), ensure_ascii=False),
        encoding="utf-8-sig",
    )
    assert risks.read_bytes().startswith(b"\xef\xbb\xbf")
    output = tmp_path / "risks.csv"

    assert main(["export-risk-csv", "--risks", str(risks), "--output", str(output)]) == 0

    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "ok"
    assert result["rows"] == 2
    with output.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["rule_id"] == "impedance_discontinuity"
