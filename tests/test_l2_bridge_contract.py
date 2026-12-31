from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from rf_fixture_agent.domain.models import DesignSnapshot
from rf_fixture_agent.eda.cli import LcedaCli, _extract_json
from rf_fixture_agent.eda.extractor import SnapshotExtractor
from rf_fixture_agent.errors import CliCommandError, ProjectInvalidError, ProjectOpenError
from rf_fixture_agent.loader.models import LoadOptions, SCHEMA_ID, SCHEMA_VERSION
from rf_fixture_agent.loader.normalizer import normalize_snapshot
from rf_fixture_agent.loader.project_loader import ProjectLoader


class _FakeCli:
    invoke_timeout_ms = 1000

    def doctor_info(self) -> dict:
        return {"bridgeVersion": "fake", "connected": True}


class _FakeExtractor:
    def __init__(self, snapshot: DesignSnapshot):
        self.snapshot = snapshot

    def extract(self, session, project_file, *, include_drc: bool = True) -> DesignSnapshot:
        return self.snapshot


class _FakeSession:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_js_bridge_script_pair_is_consistent(project_root: Path):
    scripts_dir = project_root / "scripts"
    js_dir = project_root / "js"
    for name in ("extract_snapshot.js", "apply_action.js"):
        assert (scripts_dir / name).is_file(), f"missing scripts/{name}"
        assert (js_dir / name).is_file(), f"missing js/{name}"
    if _sha256(scripts_dir / "apply_action.js") != _sha256(js_dir / "apply_action.js"):
        pytest.xfail("D-36: scripts/apply_action.js diverges from the maintained js/apply_action.js")
    assert _sha256(scripts_dir / "extract_snapshot.js") == _sha256(js_dir / "extract_snapshot.js")


def test_extract_snapshot_payload_contract(project_root: Path):
    raw = DesignSnapshot.from_dict(
        json.loads((project_root / "runs" / "audit_gsm_snapshot.json").read_text(encoding="utf-8"))
    )
    normalized = normalize_snapshot(
        raw,
        project_file="sample/gsm_harmonic_fixture/gsm_harmonic_fixture.eprj3",
        format_validation=None,
        include_drc=True,
        extra_meta={},
    )

    assert normalized["schema"] == SCHEMA_ID
    assert normalized["schema_version"] == SCHEMA_VERSION
    assert isinstance(normalized["project"], dict)
    assert isinstance(normalized["pcb"], dict)
    assert isinstance(normalized["layers"], list)
    assert isinstance(normalized["stackup"], dict)
    assert isinstance(normalized["components"], list)
    assert isinstance(normalized["pads"], list)
    assert isinstance(normalized["nets"], list)
    assert isinstance(normalized["tracks"], dict)
    assert isinstance(normalized["pours"], list)
    assert isinstance(normalized["vias"], list)
    assert isinstance(normalized["drc"], dict)
    assert isinstance(normalized["meta"], dict)

    assert len(normalized["layers"]) == 260
    assert sum(1 for layer in normalized["layers"] if layer.get("kind") == "copper") == 32
    assert [layer["id"] for layer in normalized["layers"] if layer.get("kind") == "copper" and layer.get("active")] == [1, 2]


def test_raw_snapshot_copper_layer_contract(project_root: Path):
    raw = DesignSnapshot.from_dict(
        json.loads((project_root / "runs" / "audit_gsm_snapshot.json").read_text(encoding="utf-8"))
    )
    if not raw.copper_layers():
        pytest.xfail("D-01: raw snapshot uses type=SIGNAL but copper_layers() only accepts kind=copper")
    assert len(raw.copper_layers()) >= 2


def test_missing_extract_script_is_rejected(tmp_path: Path):
    with pytest.raises(ProjectOpenError):
        SnapshotExtractor(_FakeCli(), tmp_path)


def test_invalid_bridge_json_is_rejected():
    with pytest.raises(CliCommandError):
        _extract_json("not-json-at-all")


def test_empty_bridge_object_is_rejected(project_root: Path):
    entry = project_root / "sample" / "gsm_harmonic_fixture" / "gsm_harmonic_fixture.eprj3"
    loader = ProjectLoader(
        cli=_FakeCli(),
        js_dir=project_root / "scripts",
        extractor=_FakeExtractor(DesignSnapshot()),
        session_factory=lambda cli, path: _FakeSession(),
    )
    with pytest.raises(ProjectInvalidError):
        loader.load(entry, LoadOptions(validate_format=False, isolate_source=False))
