from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from rf_fixture_agent.domain.models import DesignSnapshot
from rf_fixture_agent.eda.extractor import remap_snapshot_source
from rf_fixture_agent.errors import (
    ProjectInvalidError,
    ProjectNotFoundError,
    ProjectOpenError,
)
from rf_fixture_agent.loader import LoadOptions, ProjectLoader, SCHEMA_ID
from rf_fixture_agent.loader.normalizer import normalize_snapshot


def _write_project(tmp_path: Path, *, include_pcb: bool = True) -> Path:
    root = tmp_path / "demo_project"
    (root / "pcb").mkdir(parents=True)
    if include_pcb:
        (root / "pcb" / "PCB1.epcb2").write_text('{"DOCHEAD":"PCB"}', encoding="utf-8")
    entry = root / "demo_project.eprj3"
    entry.write_text(
        json.dumps(
            {
                "name": "demo_project",
                "format": "folder",
                "pcb_count": 1,
                "profile": {
                    "boards": {"b1": {"uuid": "b1", "title": "Board1", "zIndex": 1}},
                    "pcbs": {
                        "a1": {
                            "uuid": "a1",
                            "title": "PCB1",
                            "board": "b1",
                            "parent_uuid": "",
                            "source": "",
                            "version": "1",
                            "updateTime": 1,
                        }
                    },
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return entry


class FakeCli:
    def __init__(self, *, strict_errors: int = 0, lenient_errors: int = 0):
        self.strict_errors = strict_errors
        self.lenient_errors = lenient_errors
        self.validate_calls: list[tuple[str, bool]] = []

    def validate_file(self, path: str | Path, *, lenient: bool = False, max_problems: int = 100):
        self.validate_calls.append((str(path), lenient))
        errors = self.lenient_errors if lenient else self.strict_errors
        return {
            "ok": True,
            "value": {
                "ok": errors == 0,
                "summary": {"error": errors, "warning": 0, "info": 0, "byCode": {}},
                "problems": [],
            },
        }


class FakeSession:
    def __init__(self, cli, project_file):
        self.cli = cli
        self.project_file = project_file
        self.session_id = "fake-session"

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeExtractor:
    def __init__(self, snapshot: DesignSnapshot):
        self.snapshot = snapshot
        self.calls: list[tuple[str, bool]] = []

    def extract(self, session, project_file, *, include_drc=True):
        self.calls.append((str(project_file), include_drc))
        return self.snapshot


class RaisingExtractor:
    def __init__(self, message: str):
        self.message = message

    def extract(self, session, project_file, *, include_drc=True):
        raise ProjectOpenError(self.message, details={"response": {"error": self.message}})


def _loader_with_fakes(tmp_path: Path, snapshot: DesignSnapshot, cli: FakeCli | None = None):
    fake_cli = cli or FakeCli()
    extractor = FakeExtractor(snapshot)
    loader = ProjectLoader(
        fake_cli,
        tmp_path / "js",
        extractor=extractor,
        session_factory=FakeSession,
    )
    return loader, fake_cli, extractor


def test_resolve_entry_reports_missing_file(tmp_path: Path):
    missing = tmp_path / "missing.eprj3"
    with pytest.raises(ProjectNotFoundError) as exc_info:
        ProjectLoader.resolve_entry(missing)
    assert exc_info.value.code == "PROJECT_NOT_FOUND"
    assert "不存在" in exc_info.value.message


def test_inspect_entry_rejects_broken_json(tmp_path: Path):
    entry = tmp_path / "broken.eprj3"
    entry.write_text("{ this is not json", encoding="utf-8")
    with pytest.raises(ProjectInvalidError) as exc_info:
        ProjectLoader.inspect_entry(entry)
    error = exc_info.value
    assert error.code == "PROJECT_INVALID"
    assert error.details["reason"] == "invalid_json"
    assert error.details["line"] == 1


def test_inspect_entry_rejects_missing_profile(tmp_path: Path):
    entry = tmp_path / "no_profile.eprj3"
    entry.write_text(json.dumps({"name": "x", "format": "folder"}), encoding="utf-8")
    with pytest.raises(ProjectInvalidError) as exc_info:
        ProjectLoader.inspect_entry(entry)
    assert exc_info.value.details["reason"] == "missing_profile"


def test_inspect_entry_rejects_missing_pcb_source(tmp_path: Path):
    entry = _write_project(tmp_path, include_pcb=False)
    with pytest.raises(ProjectInvalidError) as exc_info:
        ProjectLoader.inspect_entry(entry)
    assert exc_info.value.details["reason"] == "missing_pcb_source"


def test_normalizer_preserves_units_and_layer_names(snapshot: DesignSnapshot):
    payload = normalize_snapshot(snapshot, project_file="unit.eprj3")

    assert payload["schema"] == SCHEMA_ID
    assert payload["meta"]["units"]["conversion"] == "mm = mil * 0.0254"
    assert payload["layers"][0]["id"] == 1
    assert payload["layers"][0]["kind"] == "copper"
    assert payload["layers"][0]["coordinate_unit"] == "mil"
    assert payload["layers"][0]["thickness_mm"] == pytest.approx(0.03556)

    j1 = next(pad for pad in payload["pads"] if pad["id"] == "J1")
    assert j1["x_mil"] == pytest.approx(200)
    assert j1["x_mm"] == pytest.approx(5.08)
    assert j1["width_mm"] == pytest.approx(2.54)
    assert j1["layer_name"] == "Top Layer"

    gsm = next(line for line in payload["tracks"]["lines"] if line["id"] == "l_gsm")
    assert gsm["width_mil"] == pytest.approx(12)
    assert gsm["width_mm"] == pytest.approx(0.3048)
    assert gsm["length_mm"] == pytest.approx(76.2)

    assert payload["tracks"]["counts"] == {"lines": 4, "arcs": 0, "polylines": 0}
    assert payload["board"]["width_mm"] == pytest.approx(101.6)
    assert payload["board"]["height_mm"] == pytest.approx(63.5)

    top_pour = next(pour for pour in payload["pours"] if pour["id"] == "pour_top")
    assert top_pour["outline_unit"] == "mil"
    assert top_pour["outline_bbox_mm"]["width"] == pytest.approx(3960 * 0.0254)

    gsm_net = next(net for net in payload["nets"] if net["name"] == "GSM_TX")
    assert gsm_net["pad_count"] == 2
    assert gsm_net["track_count"] == 1
    assert payload["counts"]["pads"] == 6
    assert payload["counts"]["tracks"] == 4


def test_normalizer_links_component_and_pad_coordinates(snapshot: DesignSnapshot):
    snapshot.components = [
        {
            "id": "comp-1",
            "designator": "U1",
            "name": "RF_SWITCH",
            "footprint": "SOT-23",
            "layer": 1,
            "x": 1000,
            "y": 1500,
            "rotation": 90,
            "locked": False,
        }
    ]
    snapshot.pads = [
        {
            "id": "pad-1",
            "parent_component_id": "comp-1",
            "number": "1",
            "net": "GSM_TX",
            "layer": 1,
            "x": 1050,
            "y": 1500,
            "rotation": 90,
            "shape_type": "RECT",
            "width": 40,
            "height": 20,
            "pad_type": "NORMAL",
            "plated": True,
            "locked": False,
        }
    ]

    payload = normalize_snapshot(snapshot, project_file="components.eprj3")
    component = payload["components"][0]
    pad = payload["pads"][0]

    assert component["designator"] == "U1"
    assert component["x_mil"] == pytest.approx(1000)
    assert component["x_mm"] == pytest.approx(25.4)
    assert component["rotation_deg"] == pytest.approx(90)
    assert pad["component_designator"] == "U1"
    assert pad["width_mm"] == pytest.approx(1.016)
    assert pad["net"] == "GSM_TX"


def test_loader_uses_cli_validation_and_extractor(tmp_path: Path, snapshot: DesignSnapshot):
    entry = _write_project(tmp_path)
    loader, fake_cli, extractor = _loader_with_fakes(tmp_path, snapshot)

    result = loader.load(entry, LoadOptions(validate_format=True, include_drc=False))
    payload = result.to_dict()

    assert fake_cli.validate_calls
    assert fake_cli.validate_calls[0][0].endswith("PCB1.epcb2")
    assert extractor.calls and extractor.calls[0][1] is False
    assert payload["meta"]["format_validation"]["status"] == "ok"
    assert payload["meta"]["loader_options"]["validate_format"] is True
    assert payload["meta"]["entry_validation"]["pcb_sources"] == ["pcb/PCB1.epcb2"]
    assert payload["counts"]["pads"] == len(snapshot.pads)
    assert payload["counts"]["nets"] == len(snapshot.nets)


def test_loader_legacy_format_validation_is_recorded(tmp_path: Path, snapshot: DesignSnapshot):
    entry = _write_project(tmp_path)
    loader, fake_cli, _ = _loader_with_fakes(tmp_path, snapshot, FakeCli(strict_errors=2))

    payload = loader.load(entry).to_dict()
    validation = payload["meta"]["format_validation"]

    assert validation["status"] == "legacy_compatible"
    assert validation["files"][0]["lenient_used"] is True
    assert [call[1] for call in fake_cli.validate_calls] == [False, True]


def test_loader_rejects_corrupted_source_document(tmp_path: Path, snapshot: DesignSnapshot):
    entry = _write_project(tmp_path)
    loader, _, _ = _loader_with_fakes(
        tmp_path,
        snapshot,
        FakeCli(strict_errors=3, lenient_errors=3),
    )

    with pytest.raises(ProjectInvalidError) as exc_info:
        loader.load(entry)
    assert exc_info.value.code == "PROJECT_INVALID"
    assert exc_info.value.details["cause"]["code"] == "PROJECT_VALIDATION_FAILED"


def test_loader_can_skip_format_validation(tmp_path: Path, snapshot: DesignSnapshot):
    entry = _write_project(tmp_path)
    loader, fake_cli, _ = _loader_with_fakes(tmp_path, snapshot)

    payload = loader.load(entry, LoadOptions(validate_format=False)).to_dict()

    assert fake_cli.validate_calls == []
    assert payload["meta"]["format_validation"]["status"] == "skipped"


def test_loader_opens_throwaway_copy_and_keeps_source_bytes(tmp_path: Path, snapshot: DesignSnapshot):
    """``lceda-pro open`` rewrites the .eprj3 entry, so reads must use a copy."""

    entry = _write_project(tmp_path)
    original_bytes = entry.read_bytes()
    loader, _, extractor = _loader_with_fakes(tmp_path, snapshot)

    payload = loader.load(entry, LoadOptions(validate_format=False)).to_dict()

    assert payload["meta"]["source_opened_via_copy"] is True
    assert payload["meta"]["source_unchanged"] is True
    assert payload["meta"]["project_file"] == str(entry)
    assert extractor.calls[0][0] != str(entry)
    assert entry.read_bytes() == original_bytes


def test_loader_can_disable_source_isolation(tmp_path: Path, snapshot: DesignSnapshot):
    entry = _write_project(tmp_path)
    loader, _, extractor = _loader_with_fakes(tmp_path, snapshot)

    payload = loader.load(
        entry,
        LoadOptions(validate_format=False, isolate_source=False),
    ).to_dict()

    assert payload["meta"]["source_opened_via_copy"] is False
    assert extractor.calls[0][0] == str(entry)


def test_remap_snapshot_source_replaces_temp_copy_metadata(tmp_path: Path, snapshot: DesignSnapshot):
    """Reports must cite the user's project, not the deleted throwaway copy."""

    entry = _write_project(tmp_path)
    snapshot.extraction_meta = {
        "project_file": str(tmp_path / "rf-loader-xxx" / "demo_project_rev" / entry.name),
        "project_root": str(tmp_path / "rf-loader-xxx" / "demo_project_rev"),
        "project_hash": "copy-hash",
        "project_file_count": 2,
    }

    remapped = remap_snapshot_source(snapshot, entry)
    meta = remapped.extraction_meta or {}

    assert meta["project_file"] == str(entry)
    assert meta["project_root"] == str(entry.parent)
    assert meta["project_hash"] != "copy-hash"
    assert meta["copy_project_hash"] == "copy-hash"
    assert meta["opened_via_copy"] is True


def test_loader_maps_no_pcb_error_to_project_invalid(tmp_path: Path):
    entry = _write_project(tmp_path)
    loader = ProjectLoader(
        FakeCli(),
        tmp_path / "js",
        extractor=RaisingExtractor("NO_PCB"),
        session_factory=FakeSession,
    )
    with pytest.raises(ProjectInvalidError) as exc_info:
        loader.load(entry)
    assert exc_info.value.code == "PROJECT_INVALID"
    assert "PCB" in exc_info.value.message


def test_loader_keeps_generic_open_error_code(tmp_path: Path):
    entry = _write_project(tmp_path)
    loader = ProjectLoader(
        FakeCli(),
        tmp_path / "js",
        extractor=RaisingExtractor("bridge crashed"),
        session_factory=FakeSession,
    )
    with pytest.raises(ProjectOpenError) as exc_info:
        loader.load(entry)
    assert exc_info.value.code == "PROJECT_OPEN_FAILED"


@pytest.mark.skipif(
    os.environ.get("RF_FIXTURE_AGENT_RUN_CLI_TESTS") != "1",
    reason="set RF_FIXTURE_AGENT_RUN_CLI_TESTS=1 to run the real lceda-pro integration test",
)
def test_real_cli_loads_demo_project(project_root: Path):
    from rf_fixture_agent.eda.cli import LcedaCli
    from rf_fixture_agent.loader import load_project

    project = (
        project_root
        / "sample"
        / "gsm_harmonic_fixture"
        / "gsm_harmonic_fixture.eprj3"
    )
    cli = LcedaCli("lceda-pro")
    doctor = cli.doctor_info()
    assert doctor.get("connected") is True
    payload = load_project(project, cli=cli)
    assert payload["schema"] == SCHEMA_ID
    assert payload["counts"]["pads"] >= 1
    assert payload["counts"]["nets"] >= 1
    assert payload["counts"]["pours"] >= 1
    assert payload["counts"]["copper_layers"] == 2
    assert payload["meta"]["cli_connected"] is True
