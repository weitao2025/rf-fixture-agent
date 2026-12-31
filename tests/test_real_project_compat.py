from __future__ import annotations

import json
from pathlib import Path

import pytest

from rf_fixture_agent.errors import ProjectValidationError
from rf_fixture_agent.loader.normalizer import _format_validation_meta
from rf_fixture_agent.safety.project_guard import validate_project_sources


class _PerSuffixCli:
    """Fake validator failing only the listed document suffixes."""

    def __init__(self, failing_suffixes: set[str]):
        self.failing_suffixes = failing_suffixes
        self.calls: list[tuple[str, bool]] = []

    def validate_file(self, path, *, lenient: bool = False, max_problems: int = 100):
        suffix = Path(path).suffix.lower()
        self.calls.append((suffix, lenient))
        errors = 0
        if suffix in self.failing_suffixes:
            errors = 2 if lenient else 3
        return {
            "ok": True,
            "value": {
                "ok": errors == 0,
                "summary": {"error": errors, "warning": 0, "info": 0, "byCode": {}},
                "problems": [],
            },
        }


def _make_project(tmp_path: Path) -> Path:
    root = tmp_path / "real_compat"
    (root / "pcb").mkdir(parents=True)
    (root / "sch" / "Main").mkdir(parents=True)
    (root / "pcb" / "PCB1.epcb2").write_text('{"DOCHEAD":"PCB"}', encoding="utf-8")
    (root / "sch" / "Main" / "Sheet_1.esch2").write_text('{"DOCHEAD":"SCH"}', encoding="utf-8")
    entry = root / "real_compat.eprj3"
    entry.write_text(json.dumps({"name": "real_compat"}), encoding="utf-8")
    return entry


def test_schematic_schema_drift_is_tolerated_but_pcb_failure_is_fatal(tmp_path: Path):
    entry = _make_project(tmp_path)
    cli = _PerSuffixCli({".esch2"})

    records = validate_project_sources(entry, cli)

    by_suffix = {Path(record["file"]).suffix.lower(): record for record in records}
    assert by_suffix[".epcb2"].get("tolerated") is None
    # PCB file passes strictly, schematic fails strict + lenient and is tolerated.
    assert by_suffix[".esch2"]["tolerated"] is True
    assert by_suffix[".esch2"]["tolerated_errors"] == 2
    assert by_suffix[".esch2"].get("legacy_compatibility") is None

    meta = _format_validation_meta(records)
    assert len(meta["tolerated_documents"]) == 1
    assert meta["tolerated_documents"][0]["file"].endswith("Sheet_1.esch2")


def test_pcb_validation_failure_still_blocks_loading(tmp_path: Path):
    entry = _make_project(tmp_path)
    cli = _PerSuffixCli({".epcb2"})

    with pytest.raises(ProjectValidationError) as exc_info:
        validate_project_sources(entry, cli)
    assert "PCB1.epcb2" in str(exc_info.value)
    assert exc_info.value.details.get("tolerated") is None


def test_extract_snapshot_outline_parser_drops_path_tokens(project_root: Path):
    source = (project_root / "scripts" / "extract_snapshot.js").read_text(encoding="utf-8")
    # Path tokens are walked explicitly: plain numeric filtering would let the
    # ARC sweep-angle number shift every following x/y pair (X86-PC outline).
    assert "walkFlatPath(polyline.path)" in source
    assert "command === 'ARC' || command === 'CARC'" in source
    assert "polyline.path.filter(value => typeof value === 'number'" not in source
