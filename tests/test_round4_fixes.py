from __future__ import annotations

import pytest

from rf_fixture_agent.assess.data_quality import snapshot_data_gaps
from rf_fixture_agent.loader.normalizer import normalize_snapshot
from rf_fixture_agent.rules import dfm_basic, probe
from rf_fixture_agent.rules.base import board_bbox_mm, net_roles, port_objects
from tests.conftest import make_snapshot


def _pad(number: str, net: str, *, pad_type: str = "NORMAL", width: int = 60, height: int = 60) -> dict:
    return {
        "id": number,
        "number": number,
        "net": net,
        "layer": 1,
        "x": 1000,
        "y": 1000,
        "width": width,
        "height": height,
        "rotation": 0,
        "pad_type": pad_type,
        "parent_component_id": None,
    }


def test_normalizer_repairs_ellipse_pad_width_in_mm():
    """ESP32-S3 style runtime quirk: ELLIPSE width in mm, height in mil."""

    snapshot = make_snapshot()
    snapshot.pads = [
        {
            "id": "p2",
            "number": "2",
            "net": "GND",
            "layer": 12,
            "x": 1000,
            "y": 1000,
            "width": 1.75,
            "height": 68.9,
            "rotation": 0,
            "shape_type": "ELLIPSE",
            "pad_type": "NORMAL",
            "plated": True,
            "hole_type": "ROUND",
            "hole_diameter": 44.09449,
            "hole_height": 44.09449,
        },
        {
            "id": "p3",
            "number": "3",
            "net": "GND",
            "layer": 12,
            "x": 1200,
            "y": 1000,
            "width": 66.9,
            "height": 66.9,
            "rotation": 0,
            "shape_type": "ELLIPSE",
            "pad_type": "NORMAL",
            "plated": True,
            "hole_type": "ROUND",
            "hole_diameter": 43.308,
            "hole_height": 43.308,
        },
    ]
    payload = normalize_snapshot(snapshot, project_file="unit.eprj3")
    repaired = next(item for item in payload["pads"] if item["id"] == "p2")
    assert repaired["width_mil"] == pytest.approx(68.9, abs=0.05)
    assert repaired["width_mm"] == pytest.approx(1.75, abs=0.01)
    assert repaired["height_mm"] == pytest.approx(1.75, abs=0.01)
    untouched = next(item for item in payload["pads"] if item["id"] == "p3")
    assert untouched["width_mil"] == pytest.approx(66.9, abs=0.01)


def test_port_objects_ignores_j_pads_on_non_rf_nets(config):
    snapshot = make_snapshot()
    snapshot.pads = [
        _pad("J1", "GSM_TX"),  # configured port + RF net
        _pad("J7", "SPI_SCK"),  # generic header pin on a digital net
        _pad("J8", "HARM_MEAS"),  # bare J pad on an RF net
    ]
    labels = {port["label"] for port in port_objects(snapshot, config)}
    assert "J1" in labels
    assert "J8" in labels
    assert "J7" not in labels


def test_probe_rule_ignores_non_rf_undeclared_test_pads(config):
    snapshot = make_snapshot()
    snapshot.pads = [
        _pad("TP9", "VBAT", pad_type="TEST"),  # digital/power test pad, not declared
        _pad("TP2", "VBAT", pad_type="TEST"),  # declared in the default profile
    ]
    snapshot.lines = []
    findings = probe.evaluate(snapshot, config)
    pads = {item.metrics["pad_number"] for item in findings}
    assert "TP9" not in pads
    assert "TP2" in pads


def test_vss_is_recognized_as_ground(config):
    snapshot = make_snapshot()
    snapshot.nets = [{"name": "VSS"}, {"name": "SPI_SCK"}]
    snapshot.pads = [_pad("U1.1", "VSS")]
    snapshot.lines = []
    snapshot.arcs = []
    snapshot.polylines = []
    snapshot.pours = []
    snapshot.vias = []
    codes = {gap["code"] for gap in snapshot_data_gaps(snapshot)}
    assert "MISSING_GROUND_NET" not in codes
    assert "ground" in net_roles("VSS", {}, config.rules)


def test_profile_can_exclude_regex_inferred_role(config):
    profile = {"nets": {"ANT": {"exclude_roles": ["rf"]}}}
    assert "rf" in net_roles("ANT", {}, config.rules)
    assert "rf" not in net_roles("ANT", profile, config.rules)


def test_default_fixture_profile_not_applied_to_foreign_projects(config):
    gsm = config.for_project("sample/gsm_harmonic_fixture/gsm_harmonic_fixture.eprj3")
    assert gsm.board_profile["board_name"] == "GSM_HARMONIC_FIXTURE"
    foreign = config.for_project("elsewhere/random_board.eprj3")
    assert foreign.board_profile == {}


def test_no_board_outline_skips_edge_checks_and_reports_gap(config):
    snapshot = make_snapshot()
    snapshot.board_outline = []
    assert board_bbox_mm(snapshot) is None
    findings = dfm_basic.evaluate(snapshot, config)
    assert not any("到板边" in item.reason for item in findings)
    codes = {gap["code"] for gap in snapshot_data_gaps(snapshot)}
    assert "MISSING_BOARD_OUTLINE" in codes


def test_extract_project_copy_retries_once_after_timeout(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import rf_fixture_agent.eda.extractor as extractor_module
    from rf_fixture_agent.errors import CliCommandError

    entry = tmp_path / "proj" / "demo.eprj3"
    entry.parent.mkdir()
    entry.write_text("{}", encoding="utf-8")

    calls = {"n": 0}

    class FakeSession:
        def __init__(self, cli, work_entry):
            self.work_entry = work_entry

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class FlakyExtractor:
        def extract(self, session, work_entry, *, include_drc):
            calls["n"] += 1
            if calls["n"] == 1:
                raise CliCommandError("CLI 调用超时", details={"timeout_s": 300})
            return "snapshot-ok"

    agent = SimpleNamespace(cli=object(), extractor=FlakyExtractor())
    monkeypatch.setattr(extractor_module, "LcedaSession", FakeSession)
    result = extractor_module.extract_project_copy(
        agent, entry, include_drc=False, temp_prefix="t-"
    )
    assert result == "snapshot-ok"
    assert calls["n"] == 2


def test_extract_project_copy_does_not_retry_other_errors(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import rf_fixture_agent.eda.extractor as extractor_module
    from rf_fixture_agent.errors import CliCommandError

    entry = tmp_path / "proj" / "demo.eprj3"
    entry.parent.mkdir()
    entry.write_text("{}", encoding="utf-8")

    calls = {"n": 0}

    class FailSession:
        def __init__(self, cli, work_entry):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class BrokenExtractor:
        def extract(self, session, work_entry, *, include_drc):
            calls["n"] += 1
            raise CliCommandError("CLI 返回非零退出码", details={"exit_code": 2})

    agent = SimpleNamespace(cli=object(), extractor=BrokenExtractor())
    monkeypatch.setattr(extractor_module, "LcedaSession", FailSession)
    with pytest.raises(CliCommandError):
        extractor_module.extract_project_copy(
            agent, entry, include_drc=False, temp_prefix="t-"
        )
    assert calls["n"] == 1


def test_extract_project_copy_retries_once_after_timeout(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import rf_fixture_agent.eda.extractor as extractor_module
    from rf_fixture_agent.errors import CliCommandError

    entry = tmp_path / "proj" / "demo.eprj3"
    entry.parent.mkdir()
    entry.write_text("{}", encoding="utf-8")

    calls = {"n": 0}

    class FakeSession:
        def __init__(self, cli, work_entry):
            self.work_entry = work_entry

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class FlakyExtractor:
        def extract(self, session, work_entry, *, include_drc):
            calls["n"] += 1
            if calls["n"] == 1:
                raise CliCommandError("CLI 调用超时", details={"timeout_s": 300})
            return "snapshot-ok"

    agent = SimpleNamespace(cli=object(), extractor=FlakyExtractor())
    monkeypatch.setattr(extractor_module, "LcedaSession", FakeSession)
    result = extractor_module.extract_project_copy(
        agent, entry, include_drc=False, temp_prefix="t-"
    )
    assert result == "snapshot-ok"
    assert calls["n"] == 2


def test_extract_project_copy_does_not_retry_other_errors(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import rf_fixture_agent.eda.extractor as extractor_module
    from rf_fixture_agent.errors import CliCommandError

    entry = tmp_path / "proj" / "demo.eprj3"
    entry.parent.mkdir()
    entry.write_text("{}", encoding="utf-8")

    calls = {"n": 0}

    class FailSession:
        def __init__(self, cli, work_entry):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class BrokenExtractor:
        def extract(self, session, work_entry, *, include_drc):
            calls["n"] += 1
            raise CliCommandError("CLI 返回非零退出码", details={"exit_code": 2})

    agent = SimpleNamespace(cli=object(), extractor=BrokenExtractor())
    monkeypatch.setattr(extractor_module, "LcedaSession", FailSession)
    with pytest.raises(CliCommandError):
        extractor_module.extract_project_copy(
            agent, entry, include_drc=False, temp_prefix="t-"
        )
    assert calls["n"] == 1
