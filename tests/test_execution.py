from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest

from rf_fixture_agent.domain.models import ActionSpec, ChangePlan, DesignSnapshot
from rf_fixture_agent.eda.snapshot_diff import diff_snapshots
from rf_fixture_agent.errors import IntentError, ReadbackMismatchError
from rf_fixture_agent.execution import ExecutionOptions, RevisionExecutor, coerce_actions
from rf_fixture_agent.execution.verifier import verify_action_effect
from rf_fixture_agent.intent.nl_models import ParseResult, ParsedAction, PromptCheck


def _intent_payload() -> dict:
    return {
        "status": "ok",
        "instruction": "把 GSM_TX 顶层走线从 12 mil 加宽到 20 mil",
        "prompt_check": {"ok": True},
        "actions": [
            {
                "action_type": "change_trace_width",
                "target_net": "GSM_TX",
                "target_component": None,
                "target_coordinates": None,
                "parameters": {
                    "layer": 1,
                    "expected_width_mil": 12,
                    "target_width_mil": 20,
                },
                "source_text": "把 GSM_TX 顶层走线从 12 mil 加宽到 20 mil",
                "status": "ready",
                "missing_fields": [],
            }
        ],
        "questions": [],
        "warnings": [],
    }


def test_coerce_actions_accepts_intent_json():
    specs, instruction = coerce_actions(_intent_payload())
    assert instruction.startswith("把 GSM_TX")
    assert len(specs) == 1
    assert specs[0].op == "change_trace_width"
    assert specs[0].params == {
        "net": "GSM_TX",
        "layer": 1,
        "expected_width_mil": 12,
        "target_width_mil": 20,
    }


def test_coerce_actions_accepts_parse_result_and_change_plan():
    parsed = ParseResult(
        status="ok",
        instruction="在 J1 右侧 4 mm 增加直径 2 mm 测试点，放到顶层",
        prompt_check=PromptCheck(ok=True),
        actions=[
            ParsedAction(
                action_type="add_test_point",
                target_net="GSM_TX",
                target_component="J1",
                target_coordinates={"direction": "right", "offset_mm": 4.0},
                parameters={"diameter_mm": 2.0, "layer": 1, "pad_type": "TEST"},
                status="ready",
            )
        ],
    )
    specs, instruction = coerce_actions(parsed)
    assert instruction.startswith("在 J1")
    assert specs[0].op == "add_test_point"
    assert specs[0].params["diameter_mm"] == 2.0

    plan = ChangePlan(instruction="plan", actions=specs)
    specs2, instruction2 = coerce_actions(plan)
    assert instruction2 == "plan"
    assert specs2[0].params == specs[0].params


def test_coerce_actions_accepts_dict_list_and_cleans_null():
    specs, _ = coerce_actions(
        [
            {
                "op": "add_test_point",
                "params": {
                    "net": "GSM_TX",
                    "layer": 1,
                    "x_mm": None,
                    "y_mm": None,
                    "diameter_mm": 2.0,
                },
            },
            ActionSpec("change_trace_width", {"net": "GSM_TX", "layer": 1, "target_width_mil": 20}),
        ]
    )
    assert "x_mm" not in specs[0].params
    assert "y_mm" not in specs[0].params
    assert specs[1].op == "change_trace_width"


def test_coerce_actions_rejects_clarification_result():
    payload = _intent_payload()
    payload["status"] = "needs_clarification"
    payload["questions"] = [{"code": "MISSING_PARAMETER", "field": "layer", "message": "请给出图层"}]
    with pytest.raises(IntentError):
        coerce_actions(payload)


def test_cli_registers_apply_and_execute_aliases():
    from rf_fixture_agent.cli import build_parser

    parser = build_parser()
    args = parser.parse_args(["apply", "--project", "demo.eprj3", "--plan", "plan.json"])
    assert args.command == "apply"
    alias = parser.parse_args(["execute", "--project", "demo.eprj3", "--plan", "plan.json"])
    assert alias.command == "execute"


def test_adjust_port_layout_is_supported_by_apply_executor():
    from rf_fixture_agent.execution.executor import SUPPORTED_EXECUTION_OPS

    assert "adjust_port_layout" in SUPPORTED_EXECUTION_OPS


def test_verify_add_test_point_pass_and_missing(snapshot: DesignSnapshot):
    before = copy.deepcopy(snapshot)
    after = copy.deepcopy(before)
    after.pads.append(
        {
            "id": "TP_NEW",
            "number": "TP3",
            "net": "GSM_TX",
            "layer": 1,
            "x": 1968.5,
            "y": 1250.0,
            "width": 78.74,
            "height": 78.74,
            "rotation": 0,
            "pad_type": "TEST",
            "parent_component_id": None,
        }
    )
    action = {
        "op": "add_test_point",
        "params": {
            "net": "GSM_TX",
            "layer": 1,
            "x": 1968.5,
            "y": 1250.0,
            "diameter": 78.74,
        },
    }
    result = verify_action_effect(action, before, after, diff_snapshots(before, after))
    assert result["status"] == "pass"
    assert result["checks"][0]["pad_id"] == "TP_NEW"

    with pytest.raises(ReadbackMismatchError):
        verify_action_effect(action, before, copy.deepcopy(before), diff_snapshots(before, before))


def test_verify_trace_width_pass_and_residual_old_width(snapshot: DesignSnapshot):
    before = copy.deepcopy(snapshot)
    after = copy.deepcopy(before)
    after.lines[0]["width"] = 20.0
    action = {
        "op": "change_trace_width",
        "params": {
            "net": "GSM_TX",
            "layer": 1,
            "target_width": 20.0,
            "primitives": [{"id": "l_gsm", "type": "LINE", "before_width": 12.0}],
        },
    }
    result = verify_action_effect(action, before, after, diff_snapshots(before, after))
    assert result["status"] == "pass"
    assert result["checks"][0]["target_width"] == 20.0

    residual = copy.deepcopy(after)
    residual.lines.append(
        {
            "id": "l_gsm_2",
            "net": "GSM_TX",
            "layer": 1,
            "x1": 3200,
            "y1": 1250,
            "x2": 3400,
            "y2": 1250,
            "width": 12.0,
        }
    )
    with pytest.raises(ReadbackMismatchError):
        verify_action_effect(action, before, residual, diff_snapshots(before, residual))


def test_verify_isolation_copper_pass_and_wrong_bounds(snapshot: DesignSnapshot):
    before = copy.deepcopy(snapshot)
    after = copy.deepcopy(before)
    after.pours.append(
        {
            "id": "pour_iso",
            "net": "GND",
            "layer": 1,
            "name": "ISO_GSM_TX_VBAT",
            "priority": 5,
            "width": 8,
            "outline": ["R", 400.0, 1090.95, 2600.0, 118.11, 0, 0],
            "fills": [],
        }
    )
    action = {
        "op": "add_isolation_copper",
        "params": {
            "net": "GND",
            "layer": 1,
            "x": 400.0,
            "y": 1090.95,
            "width": 2600.0,
            "height": 118.11,
            "priority": 5,
        },
    }
    result = verify_action_effect(action, before, after, diff_snapshots(before, after))
    assert result["status"] == "pass"
    assert result["checks"][0]["pour_id"] == "pour_iso"
    assert result["checks"][0]["priority_effective"] == 5

    normalized = copy.deepcopy(after)
    normalized.pours[-1]["priority"] = 2
    normalized_result = verify_action_effect(action, before, normalized, diff_snapshots(before, normalized))
    assert normalized_result["checks"][0]["priority_warning"] == "priority_adjusted_by_editor"

    wrong = copy.deepcopy(after)
    wrong.pours[-1]["outline"] = ["R", 500.0, 1090.95, 2600.0, 118.11, 0, 0]
    with pytest.raises(ReadbackMismatchError):
        verify_action_effect(action, before, wrong, diff_snapshots(before, wrong))


def test_verify_adjust_port_layout_pad_pass_and_mismatch(snapshot: DesignSnapshot):
    before = copy.deepcopy(snapshot)
    after = copy.deepcopy(before)
    target = next(pad for pad in after.pads if pad["id"] == "J1")
    target["x"] = 250.0
    line = next(item for item in after.lines if item["id"] == "l_gsm")
    line["x1"] = 250.0
    action = {
        "op": "adjust_port_layout",
        "params": {
            "target_type": "PAD",
            "target_id": "J1",
            "x": 250.0,
            "y": 1250.0,
            "rotation": 0.0,
            "line_updates": [{"id": "l_gsm", "endpoint": "start", "x": 250.0, "y": 1250.0}],
        },
    }
    result = verify_action_effect(action, before, after, diff_snapshots(before, after))
    assert result["status"] == "pass"
    assert result["checks"][0]["name"] == "adjust_port_layout"
    assert result["checks"][0]["line_updates"][0]["line_id"] == "l_gsm"

    wrong = copy.deepcopy(after)
    wrong.pads = [dict(pad) for pad in after.pads]
    next(pad for pad in wrong.pads if pad["id"] == "J1")["x"] = 260.0
    with pytest.raises(ReadbackMismatchError):
        verify_action_effect(action, before, wrong, diff_snapshots(before, wrong))


def test_verify_adjust_port_layout_component_pass(snapshot: DesignSnapshot):
    before = copy.deepcopy(snapshot)
    before.components = [
        {
            "id": "comp_j1",
            "designator": "J1",
            "x": 200.0,
            "y": 1250.0,
            "rotation": 0.0,
            "layer": 1,
        }
    ]
    after = copy.deepcopy(before)
    after.components[0]["y"] = 1300.0
    action = {
        "op": "adjust_port_layout",
        "params": {
            "target_type": "COMPONENT",
            "target_id": "comp_j1",
            "x": 200.0,
            "y": 1300.0,
            "rotation": 0.0,
            "line_updates": [],
        },
    }
    result = verify_action_effect(action, before, after, diff_snapshots(before, after))
    assert result["status"] == "pass"
    assert result["checks"][0]["target_type"] == "COMPONENT"


def _make_fake_project(tmp_path: Path) -> Path:
    project_root = tmp_path / "fixture_src"
    entry = project_root / "fixture_src.eprj3"
    (project_root / "pcb").mkdir(parents=True)
    (project_root / "pcb" / "PCB1.epcb2").write_text("PCB-DOC\n", encoding="utf-8")
    entry.write_text(
        json.dumps(
            {
                "name": "fixture_src",
                "format": "folder",
                "profile": {"pcbs": {"pcb-1": {"uuid": "pcb-1", "title": "PCB1"}}},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return entry


def _build_after_snapshots(baseline: DesignSnapshot) -> list[DesignSnapshot]:
    first = copy.deepcopy(baseline)
    first.pads.append(
        {
            "id": "TP_NEW",
            "number": "TP3",
            "net": "GSM_TX",
            "layer": 1,
            "x": 1968.5,
            "y": 1250.0,
            "width": 78.74,
            "height": 78.74,
            "rotation": 0,
            "pad_type": "TEST",
            "parent_component_id": None,
        }
    )
    second = copy.deepcopy(first)
    second.lines[0]["width"] = 20.0
    third = copy.deepcopy(second)
    third.pours.append(
        {
            "id": "pour_iso",
            "net": "GND",
            "layer": 1,
            "name": "ISO_GSM_TX_VBAT",
            "priority": 5,
            "width": 8,
            "outline": ["R", 400.0, 1090.95, 2600.0, 118.11, 0, 0],
            "fills": [],
        }
    )
    return [first, second, third]


class _FakeApplyExecutor(RevisionExecutor):
    def __init__(self, config, snapshots: list[DesignSnapshot], expected_actions: int):
        super().__init__(config)
        self._snapshots = list(snapshots)
        self.expected_actions = expected_actions
        self.apply_calls = 0
        self.extract_calls = 0

    def _apply_one(self, entry: Path, concrete: dict, options: ExecutionOptions) -> dict:
        self.apply_calls += 1
        pcb = entry.parent / "pcb" / "PCB1.epcb2"
        pcb.write_text(pcb.read_text(encoding="utf-8") + f"CHANGE-{self.apply_calls}\n", encoding="utf-8")
        return {"value": {"ok": True, "saved": True, "results": [{"op": concrete["op"]}]}}

    def _extract_snapshot(self, entry: Path, *, include_drc: bool) -> DesignSnapshot:
        self.extract_calls += 1
        return self._snapshots.pop(0)


def test_executor_runs_actions_with_per_action_readback(tmp_path, config, snapshot, monkeypatch):
    entry = _make_fake_project(tmp_path)
    baseline = copy.deepcopy(snapshot)
    executor = _FakeApplyExecutor(config, [baseline, *_build_after_snapshots(baseline)], expected_actions=3)
    validation_calls: list[str] = []

    def fake_validation(path, cli, **kwargs):
        validation_calls.append(str(path))
        return [{"file": str(path), "strict": {"ok": True, "summary": {"error": 0}}}]

    monkeypatch.setattr("rf_fixture_agent.execution.executor.validate_project_sources", fake_validation)
    result = executor.execute(
        entry,
        [
            ActionSpec(
                "add_test_point",
                {"net": "GSM_TX", "layer": 1, "x_mm": 50.0, "y_mm": 31.75, "diameter_mm": 2.0},
            ),
            ActionSpec(
                "change_trace_width",
                {"net": "GSM_TX", "layer": 1, "expected_width_mil": 12.0, "target_width_mil": 20.0},
            ),
            ActionSpec(
                "add_isolation_copper",
                {"net_a": "GSM_TX", "net_b": "VBAT", "ground_net": "GND", "width_mm": 3.0, "layer": 1, "priority": 5},
            ),
        ],
        options=ExecutionOptions(
            work_root=tmp_path / "runs",
            output_dir=tmp_path / "out",
            include_drc=True,
        ),
    )

    assert result.status == "success"
    assert executor.apply_calls == 3
    assert executor.extract_calls == 4
    assert all(record.status == "success" for record in result.actions)
    assert all(record.verification["readback"]["method"] == "fresh_cli_session_snapshot" for record in result.actions)
    assert result.output_project is not None
    assert Path(result.output_project).is_file()
    assert Path(result.run_dir, "03_after", "output_validation.json").is_file()
    for index in range(3):
        assert Path(result.run_dir, "03_after", f"action_{index}_snapshot.json").is_file()
        assert Path(result.run_dir, "03_after", f"action_{index}_verification.json").is_file()
        assert Path(result.run_dir, "03_after", f"action_{index}_format_validation.json").is_file()
    assert len(validation_calls) >= 6
    output_validation = json.loads(
        Path(result.run_dir, "03_after", "output_validation.json").read_text(encoding="utf-8")
    )
    assert output_validation["content_matches_work_copy"] is True
    assert output_validation["published_to_output_dir"] is True
    assert output_validation["work_hash"] == output_validation["output_hash"]


def test_executor_rejects_readback_mismatch_without_publishing(tmp_path, config, snapshot, monkeypatch):
    entry = _make_fake_project(tmp_path)
    baseline = copy.deepcopy(snapshot)
    executor = _FakeApplyExecutor(config, [baseline, copy.deepcopy(baseline)], expected_actions=1)
    monkeypatch.setattr(
        "rf_fixture_agent.execution.executor.validate_project_sources",
        lambda path, cli, **kwargs: [{"file": str(path), "strict": {"ok": True, "summary": {"error": 0}}}],
    )

    result = executor.execute(
        entry,
        [
            ActionSpec(
                "add_test_point",
                {"net": "GSM_TX", "layer": 1, "x_mm": 50.0, "y_mm": 31.75, "diameter_mm": 2.0},
            )
        ],
        options=ExecutionOptions(work_root=tmp_path / "runs", output_dir=tmp_path / "out"),
    )

    assert result.status == "failed"
    assert result.output_project is None
    assert result.actions[0].status == "failed"
    assert result.error["code"] == "READBACK_MISMATCH"
    assert not (tmp_path / "out").exists()
    assert len(list(tmp_path.rglob("run_manifest.json"))) == 1


def test_executor_runs_adjust_port_layout_with_readback(tmp_path, config, snapshot, monkeypatch):
    entry = _make_fake_project(tmp_path)
    baseline = copy.deepcopy(snapshot)
    after = copy.deepcopy(baseline)
    next(pad for pad in after.pads if pad["id"] == "J1")["x"] = 250.0
    next(line for line in after.lines if line["id"] == "l_gsm")["x1"] = 250.0
    executor = _FakeApplyExecutor(config, [baseline, after], expected_actions=1)
    monkeypatch.setattr(
        "rf_fixture_agent.execution.executor.validate_project_sources",
        lambda path, cli, **kwargs: [{"file": str(path), "strict": {"ok": True, "summary": {"error": 0}}}],
    )

    result = executor.execute(
        entry,
        [
            ActionSpec(
                "adjust_port_layout",
                {"target": "J1", "dx_mm": 1.27, "dy_mm": 0.0, "rotation_deg": 0.0},
            )
        ],
        options=ExecutionOptions(work_root=tmp_path / "runs", output_dir=tmp_path / "out"),
    )

    assert result.status == "success", result.error
    assert result.actions[0].verification["checks"][0]["name"] == "adjust_port_layout"
    assert result.actions[0].verification["checks"][0]["line_updates"][0]["line_id"] == "l_gsm"
    assert Path(result.output_project).is_file()


@pytest.mark.skipif(
    os.environ.get("RF_FIXTURE_AGENT_RUN_CLI_TESTS") != "1",
    reason="set RF_FIXTURE_AGENT_RUN_CLI_TESTS=1 to run the real lceda-pro execution test",
)
def test_real_cli_executes_three_actions_with_readback(project_root: Path, tmp_path: Path, config):
    entry = (
        project_root
        / "sample"
        / "gsm_harmonic_fixture"
        / "gsm_harmonic_fixture.eprj3"
    )
    result = RevisionExecutor(config).execute(
        entry,
        [
            ActionSpec(
                "add_test_point",
                {
                    "net": "GSM_TX",
                    "layer": 1,
                    "anchor": "J1",
                    "direction": "right",
                    "offset_mm": 4.0,
                    "diameter_mm": 2.0,
                },
            ),
            ActionSpec(
                "add_isolation_copper",
                {
                    "net_a": "GSM_TX",
                    "net_b": "VBAT",
                    "ground_net": "GND",
                    "width_mm": 3.0,
                    "layer": 1,
                    "priority": 5,
                },
            ),
            ActionSpec(
                "change_trace_width",
                {
                    "net": "GSM_TX",
                    "layer": 1,
                    "expected_width_mil": 12.0,
                    "target_width_mil": 27.559055,
                },
            ),
        ],
        options=ExecutionOptions(
            work_root=tmp_path / "runs",
            output_dir=tmp_path / "out",
            overwrite_output=True,
        ),
    )
    assert result.status == "success", result.error
    assert len(result.actions) == 3
    assert all(action.verification["readback"]["method"] == "fresh_cli_session_snapshot" for action in result.actions)
    assert result.verification["drc_compare"]["status"] == "pass"
    assert Path(result.output_project).is_file()
