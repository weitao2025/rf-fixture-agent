from __future__ import annotations

import pytest

from rf_fixture_agent.errors import ProjectValidationError
from rf_fixture_agent.loader.normalizer import normalize_snapshot
from rf_fixture_agent.rules import dfm_basic
from rf_fixture_agent.safety.project_guard import validate_project_sources
from tests.conftest import make_snapshot


def _slot_pad(width: float, height: float, hole_w: float, hole_h: float) -> dict:
    return {
        "id": "slot_pad",
        "number": "2",
        "net": "GND",
        "layer": 12,
        "x": 1000,
        "y": 1000,
        "width": width,
        "height": height,
        "rotation": 0,
        "shape_type": "OVAL",
        "pad_type": "NORMAL",
        "plated": True,
        "hole_type": "SLOT",
        "hole_diameter": hole_w,
        "hole_height": hole_h,
    }


def test_normalizer_repairs_oval_slot_pad_width_in_mm():
    snapshot = make_snapshot()
    # Runtime returned width in mm (1.2) and height in mil (70.9) for a pad
    # whose source definition is 47.244 x 70.866 mil with a 31.496 x 47.244 slot.
    snapshot.pads = [_slot_pad(1.2, 70.9, 31.496, 47.244)]
    payload = normalize_snapshot(snapshot, project_file="unit.eprj3")
    pad = payload["pads"][0]
    assert pad["width_mil"] == pytest.approx(47.24, abs=0.05)
    assert pad["height_mil"] == pytest.approx(70.9, abs=0.05)
    assert pad["width_mm"] == pytest.approx(1.2, abs=0.01)


def test_normalizer_leaves_impossible_slot_ratio_alone():
    snapshot = make_snapshot()
    # H610 G2-like: 47 x 47 mil pad on a 47 x 96 mil slot.  Converting either
    # side would produce an absurd 39x aspect ratio, so the data stays as-is.
    snapshot.pads = [_slot_pad(47.0, 47.0, 47.0, 96.0)]
    payload = normalize_snapshot(snapshot, project_file="unit.eprj3")
    pad = payload["pads"][0]
    assert pad["width_mil"] == pytest.approx(47.0, abs=0.01)
    assert pad["height_mil"] == pytest.approx(47.0, abs=0.01)


def test_dfm_skips_netless_mounting_hole_ring(config):
    snapshot = make_snapshot()
    snapshot.pads = [
        {
            "id": "MH1",
            "number": "1",
            "net": "",
            "layer": 12,
            "x": 1000,
            "y": 1000,
            "width": 126.0,
            "height": 126.0,
            "rotation": 0,
            "shape_type": "ELLIPSE",
            "pad_type": "NORMAL",
            "plated": True,
            "hole_type": "ROUND",
            "hole_diameter": 126.0,
            "hole_height": 126.0,
        }
    ]
    findings = dfm_basic.evaluate(snapshot, config)
    assert not any("通孔焊盘最小环宽" in item.reason for item in findings)


def test_dfm_edge_margin_tolerates_micron_rounding(config):
    snapshot = make_snapshot()
    snapshot.arcs = []
    width_mil = 4.0
    half_mm = width_mil * 0.0254 / 2.0
    ok_y_mil = (0.0508 + 0.2997) / 0.0254  # 0.2997 mm margin: within 1 um of 0.30
    snapshot.lines = [
        {
            "id": "near_edge",
            "net": "GSM_TX",
            "layer": 1,
            "x1": 1000.0,
            "y1": ok_y_mil,
            "x2": 2000.0,
            "y2": ok_y_mil,
            "width": width_mil,
            "locked": False,
        }
    ]
    findings = dfm_basic.evaluate(snapshot, config)
    assert not any("near_edge" in item.primitive_ids for item in findings)

    bad_y_mil = (half_mm + 0.29) / 0.0254  # 0.29 mm margin: genuinely below 0.30
    snapshot.lines[0]["y1"] = bad_y_mil
    snapshot.lines[0]["y2"] = bad_y_mil
    findings = dfm_basic.evaluate(snapshot, config)
    assert any("near_edge" in item.primitive_ids for item in findings)


class _FailingCli:
    def __init__(self, editor_version: str = "4.1.128.eafc08c8"):
        self._editor_version = editor_version

    def doctor_info(self):
        return {"connected": True, "bridgeVersion": self._editor_version}

    def validate_file(self, path, *, lenient: bool = False, max_problems: int = 100):
        return {
            "ok": True,
            "value": {
                "ok": False,
                "summary": {"error": 3 if lenient else 5, "warning": 0, "info": 0, "byCode": {}},
                "problems": [],
            },
        }


def _legacy_project(tmp_path, edit_version: str):
    root = tmp_path / "legacy"
    (root / "pcb").mkdir(parents=True)
    entry = root / "main.eprj3"
    entry.write_text("{}", encoding="utf-8")
    (root / "pcb" / "PCB1.epcb2").write_text(
        '{"type":"DOCHEAD"}||{"editVersion":"' + edit_version + '"}\n',
        encoding="utf-8",
    )
    return entry


def test_legacy_pcb_tolerated_for_read_only(tmp_path):
    entry = _legacy_project(tmp_path, "3.2.184")
    with pytest.raises(ProjectValidationError):
        validate_project_sources(entry, _FailingCli())
    records = validate_project_sources(entry, _FailingCli(), allow_legacy_pcb=True)
    assert records[0]["tolerated"] is True
    assert records[0]["document_editor_version"] == "3.2.184"
    assert records[0]["current_editor_version"] == "4.1.128"


def test_other_minor_version_pcb_tolerated_for_read_only(tmp_path):
    entry = _legacy_project(tmp_path, "4.1.123")
    records = validate_project_sources(entry, _FailingCli(), allow_legacy_pcb=True)
    assert records[0]["tolerated"] is True
    assert records[0]["document_editor_version"] == "4.1.123"


def test_current_pcb_still_hard_fails_with_legacy_flag(tmp_path):
    entry = _legacy_project(tmp_path, "4.1.128")
    with pytest.raises(ProjectValidationError):
        validate_project_sources(entry, _FailingCli(), allow_legacy_pcb=True)


def test_dfm_via_ring_aggregates_per_via_findings(config):
    snapshot = make_snapshot()
    snapshot.vias = [
        {"id": f"v{i}", "net": "GND", "x": 1000 + i * 100, "y": 1000, "diameter": 14.0, "hole_diameter": 10.0}
        for i in range(3)
    ]
    findings = [
        item for item in dfm_basic.evaluate(snapshot, config)
        if "过孔最小环宽" in item.reason
    ]
    assert len(findings) == 1
    assert findings[0].metrics["count"] == 3
    assert findings[0].metrics["worst_mm"] == pytest.approx((14 - 10) / 2 * 0.0254, abs=1e-4)


class _FakeSession:
    def __init__(self, cli, entry):
        self.entry = entry

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_loader_retries_once_after_timeout(tmp_path, config):
    from rf_fixture_agent.errors import CliCommandError
    from rf_fixture_agent.loader.project_loader import LoadOptions, ProjectLoader

    entry = tmp_path / "demo" / "demo.eprj3"
    entry.parent.mkdir()
    entry.write_text("{}", encoding="utf-8")
    calls = {"n": 0}

    class FlakyExtractor:
        def extract(self, session, entry_arg, *, include_drc):
            calls["n"] += 1
            if calls["n"] == 1:
                raise CliCommandError("CLI 调用超时", details={"timeout_s": 300})
            return "snapshot-ok"

    loader = ProjectLoader(
        object(),
        config.js_dir,
        extractor=FlakyExtractor(),
        session_factory=_FakeSession,
    )
    snapshot = loader._open_snapshot(entry, LoadOptions(isolate_source=False))
    assert snapshot == "snapshot-ok"
    assert calls["n"] == 2


class _SchemaGapCli(_FailingCli):
    """Validator that reports only third-party schema-gap codes in strict mode."""

    def validate_file(self, path, *, lenient: bool = False, max_problems: int = 100):
        return {
            "ok": True,
            "value": {
                "ok": False,
                "summary": {
                    "error": 1 if lenient else 36,
                    "warning": 36 if lenient else 1,
                    "info": 1,
                    "byCode": {
                        "REF_DANGLING": 1,
                        "COMPANION_MISSING": 1,
                        "REF_UNVERIFIABLE": 1,
                        "SCHEMA_REQUIRED": 35,
                    },
                },
                "problems": [],
            },
        }


def test_third_party_schema_gap_pcb_tolerated_for_read_only(tmp_path):
    entry = _legacy_project(tmp_path, "4.1.128")
    records = validate_project_sources(entry, _SchemaGapCli(), allow_legacy_pcb=True)
    assert records[0]["tolerated"] is True
    assert set(records[0]["strict_error_codes"]) <= {
        "SCHEMA_REQUIRED",
        "REF_DANGLING",
        "COMPANION_MISSING",
        "REF_UNVERIFIABLE",
    }
    assert "第三方工具生成" in records[0]["tolerated_reason"]


class _FatalCodeCli(_FailingCli):
    """Validator that reports a structurally fatal code in strict mode."""

    def validate_file(self, path, *, lenient: bool = False, max_problems: int = 100):
        return {
            "ok": True,
            "value": {
                "ok": False,
                "summary": {
                    "error": 2,
                    "warning": 0,
                    "info": 0,
                    "byCode": {"SCHEMA_REQUIRED": 1, "TRUNCATED_RECORD": 1},
                },
                "problems": [],
            },
        }


def test_fatal_pcb_error_code_still_hard_fails_for_read_only(tmp_path):
    entry = _legacy_project(tmp_path, "4.1.128")
    with pytest.raises(ProjectValidationError):
        validate_project_sources(entry, _FatalCodeCli(), allow_legacy_pcb=True)
