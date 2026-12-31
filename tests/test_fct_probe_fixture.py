from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from rf_fixture_agent.actions.planner import ActionPlanner
from rf_fixture_agent.assess.risk_assessor import RiskAssessor
from rf_fixture_agent.demo.fixture_builder import (
    FCT_PROJECT_NAME,
    build_fct_pcb_source,
    build_fct_project,
)
from rf_fixture_agent.domain.models import DesignSnapshot
from rf_fixture_agent.intent.nl_parser import NaturalLanguageParser
from rf_fixture_agent.rules.impedance import _microstrip_z0


def _records(source: str):
    for line in source.splitlines():
        if "||" not in line:
            continue
        left, rest = line.split("||", 1)
        meta = json.loads(left)
        if isinstance(meta.get("id"), str) and meta["id"].startswith("["):
            meta["id"] = json.loads(meta["id"])
        body_text = rest.rsplit("|", 1)[0]
        yield meta, json.loads(body_text)


def _fct_snapshot() -> DesignSnapshot:
    """Reconstruct the generated FCT board as a DesignSnapshot without EDA.

    This mirrors the fields consumed by the rule engine (mil coordinates) and
    is deliberately derived from the same builder source used by the CLI, so a
    geometry drift in the sample is visible in tests.
    """

    layers: list[dict] = []
    stackup_rows: list[dict] = []
    nets: list[dict] = []
    pads: list[dict] = []
    lines: list[dict] = []
    pours: list[dict] = []
    vias: list[dict] = []
    board_outline: list[list[dict[str, float]]] = []

    for meta, body in _records(build_fct_pcb_source()):
        record_type = meta["type"]
        if record_type == "LAYER":
            layer_id = int(body["layerId"])
            if layer_id in {1, 2, 15, 16}:
                layers.append(
                    {
                        "id": layer_id,
                        "name": body["layerName"],
                        "type": "SIGNAL",
                        "kind": "copper",
                    }
                )
        elif record_type == "LAYER_PHYS":
            layer_id = int(meta["id"][1])
            permittivity = body.get("permittivity")
            stackup_rows.append(
                {
                    "layer_id": layer_id,
                    "kind": "copper" if permittivity is None else "dielectric",
                    "thickness": body["thickness"],
                    "permittivity": permittivity,
                    "z_index": body["zIndex"],
                }
            )
        elif record_type == "NET":
            nets.append({"name": str(meta["id"][1])})
        elif record_type == "PAD":
            pads.append(
                {
                    "id": meta["id"],
                    "number": body["num"],
                    "net": body["netName"],
                    "layer": body["layerId"],
                    "x": body["centerX"],
                    "y": body["centerY"],
                    "width": body["defaultPad"]["width"],
                    "height": body["defaultPad"]["height"],
                    "rotation": body.get("padAngle") or 0,
                    "pad_type": body["padType"],
                    "parent_component_id": None,
                }
            )
        elif record_type == "LINE":
            if body["layerId"] not in {1, 2, 15, 16}:
                continue
            lines.append(
                {
                    "id": meta["id"],
                    "net": body["netName"],
                    "layer": body["layerId"],
                    "x1": body["startX"],
                    "y1": body["startY"],
                    "x2": body["endX"],
                    "y2": body["endY"],
                    "width": body["width"],
                    "locked": body.get("locked", False),
                }
            )
        elif record_type == "POUR":
            pours.append(
                {
                    "id": meta["id"],
                    "net": body["netName"],
                    "layer": body["layerId"],
                    "name": body["name"],
                    "priority": body["order"],
                    "outline": body["path"],
                }
            )
        elif record_type == "VIA":
            vias.append(
                {
                    "id": meta["id"],
                    "net": body["netName"],
                    "x": body["centerX"],
                    "y": body["centerY"],
                    "hole_diameter": body["holeDiameter"],
                    "diameter": body["viaDiameter"],
                }
            )
        elif record_type == "POLY" and body.get("polyType") == "BOARD_OUTLINE":
            path = body["path"]
            x, y, width, height = path[1], path[2], path[3], path[4]
            board_outline = [[
                {"x": float(x), "y": float(y)},
                {"x": float(x + width), "y": float(y)},
                {"x": float(x + width), "y": float(y + height)},
                {"x": float(x), "y": float(y + height)},
            ]]

    return DesignSnapshot(
        project={"name": FCT_PROJECT_NAME, "friendlyName": FCT_PROJECT_NAME},
        pcb={"uuid": "fct-test", "name": "PCB1"},
        layers=layers,
        stackup={"unit": "mil", "layers": stackup_rows},
        nets=nets,
        pads=pads,
        lines=lines,
        pours=pours,
        vias=vias,
        board_outline=board_outline,
        extraction_meta={"cli_version": "test", "session_id": "test-session"},
    )


def test_fct_builder_writes_project_and_four_layer_stackup(tmp_path: Path):
    entry = build_fct_project(tmp_path, overwrite=True)
    assert entry.is_file()
    assert entry.name == f"{FCT_PROJECT_NAME}.eprj3"
    assert (entry.parent / "pcb" / "PCB1.epcb2").is_file()

    records = list(_records(build_fct_pcb_source()))
    layer_ids = [
        int(meta["id"][1])
        for meta, _ in records
        if meta["type"] == "LAYER_PHYS" and meta["id"][1] in {1, 2, 15, 16}
    ]
    assert layer_ids == [1, 15, 16, 2]

    thickness_mm = []
    for meta, body in records:
        if meta["type"] != "LAYER_PHYS":
            continue
        if meta["id"][1] not in {1, 2, 15, 16, 361, 362, 363}:
            continue
        thickness_mm.append(round(float(body["thickness"]) * 0.0254, 4))
    assert thickness_mm == [0.035, 0.2, 0.035, 1.06, 0.035, 0.2, 0.035]
    assert round(sum(thickness_mm), 4) == 1.6


def test_fct_microstrip_impedance_matches_documented_target():
    eight_mil = _microstrip_z0(8.0 * 0.0254, 0.2, 4.2, 0.035)
    fourteen_mil = _microstrip_z0(14.0 * 0.0254, 0.2, 4.2, 0.035)
    assert eight_mil == pytest.approx(65.15, abs=0.1)
    assert fourteen_mil == pytest.approx(49.84, abs=0.2)


def test_project_profile_selection_keeps_gsm_default(config):
    gsm = config.for_project(
        "sample/gsm_harmonic_fixture/gsm_harmonic_fixture.eprj3"
    )
    fct = config.for_project(
        f"sample/{FCT_PROJECT_NAME}/{FCT_PROJECT_NAME}.eprj3"
    )
    assert gsm.board_profile["board_name"] == "GSM_HARMONIC_FIXTURE"
    assert fct.board_profile["board_name"] == "FCT_RF_PROBE_FIXTURE_4L"


def test_fct_rule_engine_hits_all_preembedded_risks(config):
    fct_config = config.for_project(f"sample/{FCT_PROJECT_NAME}/{FCT_PROJECT_NAME}.eprj3")
    snapshot = _fct_snapshot()
    result = RiskAssessor(fct_config).evaluate_rules(snapshot)
    rule_ids = {item["rule_id"] for item in result["findings"]}
    assert {
        "impedance_50ohm",
        "ground_return_continuity",
        "test_point_clearance",
        "probe_interference",
        "harmonic_coupling",
    } <= rule_ids
    assert result["rule_errors"] == []

    impedance = [item for item in result["findings"] if item["rule_id"] == "impedance_50ohm"]
    assert {item["nets"][0] for item in impedance} == {"RF_TX", "RF_HARM"}
    assert all(item["metrics"]["target_width_mil"] == pytest.approx(13.9, abs=0.2) for item in impedance)


def test_fct_combined_instruction_parses_and_plans_four_ready_actions(config):
    fct_config = config.for_project(f"sample/{FCT_PROJECT_NAME}/{FCT_PROJECT_NAME}.eprj3")
    assert fct_config.board_profile["board_name"] == "FCT_RF_PROBE_FIXTURE_4L"
    snapshot = _fct_snapshot()
    instruction = (
        "把 RF_TX 顶层走线宽度从 8 mil 改成 14 mil；"
        "在 TP1 右侧 2 mm 处新增一个直径 1.5 mm 的 RF_TX 测试点，放到顶层；"
        "在 RF_TX 和 VBAT 的平行段之间增加宽度 3 mm 的 GND 隔离地铜皮，放到顶层，优先级 5；"
        "将 J1 向板内平移 2 mm，保持现有简单直线连接。"
    )
    parsed = NaturalLanguageParser().parse(
        instruction,
        snapshot=snapshot,
        board_profile=fct_config.board_profile,
        rules=fct_config.rules,
    )
    assert parsed.status == "ok"
    assert [action.action_type for action in parsed.actions] == [
        "change_trace_width",
        "add_test_point",
        "add_isolation_copper",
        "adjust_port_layout",
    ]
    assert all(action.status == "ready" for action in parsed.actions)
    assert parsed.actions[3].target_net == "RF_TX"

    actions = ActionPlanner(fct_config, fct_config.board_profile).build(
        parsed.to_change_plan(), snapshot
    )
    assert [item["op"] for item in actions] == [
        "adjust_port_layout",
        "change_trace_width",
        "add_test_point",
        "add_isolation_copper",
    ]
    width = next(item for item in actions if item["op"] == "change_trace_width")
    assert width["params"]["target_width"] == pytest.approx(14.0)
    test_point = next(item for item in actions if item["op"] == "add_test_point")
    assert test_point["params"]["pad_number"] == "TP4"
    assert test_point["params"]["diameter"] == pytest.approx(59.055, abs=1e-3)
    isolation = next(item for item in actions if item["op"] == "add_isolation_copper")
    assert isolation["params"]["height"] == pytest.approx(118.110, abs=0.01)
    move = next(item for item in actions if item["op"] == "adjust_port_layout")
    assert move["params"]["line_updates"][0]["net"] == "RF_TX"
    assert move["params"]["line_updates"][0]["old_x"] == pytest.approx(200.0)


def test_fct_silkscreen_and_keepout_are_manual_check_only(config):
    fct_config = config.for_project(f"sample/{FCT_PROJECT_NAME}/{FCT_PROJECT_NAME}.eprj3")
    snapshot = _fct_snapshot()
    result = RiskAssessor(fct_config).evaluate_rules(snapshot)
    haystack = json.dumps(result, ensure_ascii=False)
    source = build_fct_pcb_source()
    assert "SILK_RF_TX" in source
    assert "KEEPOUT_RF" in source
    assert "SILK_RF_TX" not in haystack
    assert "KEEPOUT_RF" not in haystack


@pytest.mark.skipif(
    os.environ.get("RF_FIXTURE_AGENT_RUN_CLI_TESTS") != "1",
    reason="set RF_FIXTURE_AGENT_RUN_CLI_TESTS=1 to run the real lceda-pro FCT demo",
)
def test_real_cli_fct_combined_revision(project_root: Path, tmp_path: Path, config):
    from rf_fixture_agent.cli import FCT_DEMO_INSTRUCTION
    from rf_fixture_agent.orchestrator import RfFixtureAgent

    entry = build_fct_project(tmp_path / "sample", overwrite=True)
    fct_config = config.for_project(entry)
    result = RfFixtureAgent(fct_config).revise(entry, FCT_DEMO_INSTRUCTION, use_llm=False)
    assert result.status == "success", result.error
    assert result.report_path and Path(result.report_path).is_file()
    manifest = json.loads(
        (Path(result.run_dir) / "run_manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["verification"]["status"] == "pass"
    assert manifest["drc_compare"]["status"] == "pass"
    assert manifest["source_hash_before"] == manifest["source_hash_after"]
    before_snapshot = json.loads(
        (Path(result.run_dir) / "01_before" / "design_snapshot.json").read_text(encoding="utf-8")
    )
    stackup_rows = before_snapshot["stackup"]["layers"]
    physical_ids = {1, 2, 15, 16, 361, 362, 363}
    physical_rows = [
        row for row in stackup_rows if row.get("layerId") in physical_ids
    ]
    assert {row["layerId"] for row in physical_rows if row.get("kind") == "copper"} == {
        1,
        2,
        15,
        16,
    }
    assert len([row for row in physical_rows if row.get("kind") == "dielectric"]) == 3
    assert sum(float(row["thickness"]) for row in physical_rows) * 0.0254 == pytest.approx(
        1.60, abs=0.01
    )
    diff = json.loads(
        (Path(result.run_dir) / "03_after" / "change_log.json").read_text(encoding="utf-8")
    )
    ops = [record["op"] for record in diff["change_records"]]
    assert {
        "change_trace_width",
        "add_test_point",
        "add_isolation_copper",
        "adjust_port_layout",
    } <= set(ops)
    after_risks = json.loads(
        (Path(result.run_dir) / "03_after" / "risk_assessment.json").read_text(encoding="utf-8")
    )
    impedance_after = [
        finding
        for finding in after_risks["risk_list"]
        if finding["rule_id"] == "impedance_50ohm"
    ]
    assert not any("RF_TX" in finding["nets"] for finding in impedance_after)
    assert any("RF_HARM" in finding["nets"] for finding in impedance_after)
