from __future__ import annotations

import json
import sys
from pathlib import Path

from rf_fixture_gui.cli_bridge import (
    CliBridge,
    CliError,
    extract_last_json_object,
)
from rf_fixture_gui.settings import GuiSettings, load_settings, save_settings
from rf_fixture_gui.view_models import (
    change_rows,
    risk_rows,
    summarize_snapshot,
)


def test_extract_last_json_object_ignores_log_lines():
    output = """warning: opening project
{"status": "ok", "value": {"nested": true}}
another log line
{"status": "success", "run_id": "run-1"}
"""
    assert extract_last_json_object(output) == {
        "status": "success",
        "run_id": "run-1",
    }


def test_extract_last_json_object_returns_none_without_json():
    assert extract_last_json_object("plain text only") is None


def test_cli_bridge_builds_root_argument(tmp_path: Path):
    bridge = CliBridge(tmp_path, GuiSettings())
    command = bridge._command(["doctor"])
    assert "--root" in command
    assert str(tmp_path) in command
    assert command[-1] == "doctor"


def test_cli_bridge_preview_reads_snapshot_and_risk(tmp_path: Path, monkeypatch):
    bridge = CliBridge(tmp_path, GuiSettings())
    monkeypatch.setattr(bridge, "parse_project", lambda *args, **kwargs: {"nets": []})
    monkeypatch.setattr(
        bridge,
        "risk_scan",
        lambda *args, **kwargs: {"risk_list": [{"severity": "HIGH"}]},
    )
    result = bridge.preview_project(tmp_path / "demo.eprj3")
    assert result["snapshot"] == {"nets": []}
    assert result["assessment"]["risk_list"][0]["severity"] == "HIGH"


def test_cli_bridge_revision_reads_real_artifacts(tmp_path: Path, monkeypatch):
    run_dir = tmp_path / "run"
    (run_dir / "03_after").mkdir(parents=True)
    (run_dir / "03_after" / "change_log.json").write_text(
        json.dumps({"change_records": [{"op": "add_test_point"}]}),
        encoding="utf-8",
    )
    (run_dir / "03_after" / "risk_assessment.json").write_text(
        json.dumps({"risk_list": []}),
        encoding="utf-8",
    )
    (run_dir / "run_manifest.json").write_text(
        json.dumps({"verification": {"status": "pass"}}),
        encoding="utf-8",
    )
    bridge = CliBridge(tmp_path, GuiSettings())
    monkeypatch.setattr(
        bridge,
        "run_checked",
        lambda *args, **kwargs: {
            "status": "success",
            "run_id": "run-1",
            "run_dir": str(run_dir),
            "report_path": str(run_dir / "report.html"),
            "modified_project": str(tmp_path / "out.eprj3"),
        },
    )
    result = bridge.run_revision(tmp_path / "demo.eprj3", "增加测试点")
    assert result["result"]["status"] == "success"
    assert result["change_log"]["change_records"][0]["op"] == "add_test_point"
    assert result["manifest"]["verification"]["status"] == "pass"


def test_gui_settings_round_trip_and_api_key_policy(tmp_path: Path):
    target = tmp_path / "gui_settings.json"
    settings = GuiSettings(
        lceda_pro_path="C:/EDA/lceda-pro.exe",
        llm_enabled=True,
        llm_api_key="secret",
        save_api_key=False,
    )
    save_settings(settings, target)
    saved = json.loads(target.read_text(encoding="utf-8"))
    assert saved["lceda_pro_path"] == "C:/EDA/lceda-pro.exe"
    assert saved["llm_api_key"] == ""
    loaded = load_settings(target)
    assert loaded.llm_enabled is True

    settings.save_api_key = True
    save_settings(settings, target)
    assert load_settings(target).llm_api_key == "secret"


def test_summarize_snapshot_extracts_stackup_and_nets():
    snapshot = {
        "meta": {"project_name": "demo", "project_file": "demo.eprj3", "entry_validation": {"pcb_count": 1}},
        "counts": {"layers": 2, "copper_layers": 2},
        "stackup": {
            "total_thickness_mm": 1.6,
            "layers": [
                {
                    "layer_name": "Top Layer",
                    "layer_type": "TOP",
                    "kind": "copper",
                    "thickness_mm": 0.035,
                    "permittivity": 0,
                },
                {
                    "layer_name": "Dielectric1",
                    "layer_type": "SUBSTRATE",
                    "kind": "dielectric",
                    "material": "FR4",
                    "thickness_mm": 1.5,
                    "permittivity": 4.5,
                },
            ],
        },
        "nets": [
            {"name": "GND", "pad_count": 2, "track_count": 1, "pour_count": 1, "track_length_mm": 10.0}
        ],
    }
    summary = summarize_snapshot(snapshot)
    assert summary["project_name"] == "demo"
    assert len(summary["stackup_rows"]) == 2
    assert summary["stackup_rows"][1]["material"] == "FR4"
    assert summary["nets"][0]["name"] == "GND"


def test_risk_rows_and_change_rows_are_gui_ready():
    risks = risk_rows(
        {
            "risk_list": [
                {
                    "severity": "HIGH",
                    "rule_id": "rf_power_parallel_coupling",
                    "nets": ["GSM_TX", "VBAT"],
                    "coordinates": [{"x": 10, "y": 20, "unit": "mil"}],
                    "reason": "距离过近",
                    "recommendation": "拉开距离",
                },
                {
                    "severity": "CRITICAL",
                    "rule_id": "impedance_50ohm",
                    "reason": "阻抗偏离",
                },
            ]
        }
    )
    assert risks[0]["severity"] == "CRITICAL"
    assert risks[1]["coordinates"] == "(10.0, 20.0) mil"

    changes = change_rows(
        {
            "change_records": [
                {
                    "op": "change_trace_width",
                    "primitive_type": "LINE",
                    "primitive_id": "l1",
                    "before": {"width": 12, "x1": 0, "y1": 0, "x2": 10, "y2": 0},
                    "after": {"width": 20, "x1": 0, "y1": 0, "x2": 10, "y2": 0},
                }
            ]
        },
        {"verification": {"status": "pass"}, "drc_compare": {"status": "pass"}},
    )
    assert changes[0]["compliant"] == "通过"
    assert "12.00 → 20.00" in changes[0]["content"]


def test_validate_environment_rejects_missing_js(tmp_path: Path):
    bridge = CliBridge(tmp_path, GuiSettings(js_dir=str(tmp_path / "missing-js")))
    try:
        bridge.validate_environment()
    except CliError as exc:
        assert exc.code == "JS_DIR_INVALID"
    else:
        raise AssertionError("expected JS_DIR_INVALID")


def test_environment_includes_gui_overrides(tmp_path: Path):
    executable = tmp_path / "lceda-pro.exe"
    executable.write_bytes(b"")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "extract_snapshot.js").write_text("", encoding="utf-8")
    (scripts / "apply_action.js").write_text("", encoding="utf-8")
    bridge = CliBridge(
        tmp_path,
        GuiSettings(
            lceda_pro_path=str(executable),
            js_dir=str(scripts),
            llm_enabled=True,
            llm_base_url="http://localhost:8000/v1",
            llm_model="test-model",
            llm_api_key="test-key",
        ),
    )
    environment = bridge._environment()
    assert environment["RF_FIXTURE_AGENT_EDA_EXECUTABLE"] == str(executable.resolve())
    assert environment["RF_FIXTURE_AGENT_JS_DIR"] == str(scripts.resolve())
    assert environment["RF_FIXTURE_AGENT_LLM_ENABLED"] == "1"
    assert environment["OPENAI_API_KEY"] == "test-key"
