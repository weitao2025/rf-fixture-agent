from __future__ import annotations

from pathlib import Path

from rf_fixture_agent.loader.auxiliary import (
    inspect_gerber_directory,
    read_bom_csv,
    read_points_csv,
    validate_auxiliary_inputs,
)
from tests.conftest import make_snapshot


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8-sig")
    return path


def test_read_bom_csv_accepts_chinese_headers(tmp_path: Path):
    path = _write(
        tmp_path / "bom.csv",
        "位号,封装,值,数量\nR1,0603,10k,1\nJ1,SMA,GSM,1\n",
    )
    bom = read_bom_csv(path)
    assert bom["errors"] == []
    assert len(bom["items"]) == 2
    assert bom["items"][0]["designator"] == "R1"
    assert bom["items"][1]["footprint"] == "SMA"


def test_read_bom_csv_rejects_missing_designator(tmp_path: Path):
    path = _write(tmp_path / "bom.csv", "封装,值\n0603,10k\n")
    bom = read_bom_csv(path)
    assert any(item["code"] == "BOM_MISSING_DESIGNATOR" for item in bom["errors"])


def test_read_points_csv_requires_explicit_unit(tmp_path: Path):
    path = _write(tmp_path / "points.csv", "name,net,x,y\nTP1,GSM_TX,1000,1200\n")
    points = read_points_csv(path)
    assert any(item["code"] == "POINT_AMBIGUOUS_UNIT" for item in points["errors"])


def test_validate_auxiliary_inputs_accepts_valid_point(tmp_path: Path):
    snapshot = make_snapshot()
    points_path = _write(
        tmp_path / "points.csv",
        "name,net,x_mm,y_mm,diameter_mm\nTP1,GSM_TX,30.48,31.75,1.5\n",
    )
    result = validate_auxiliary_inputs(snapshot, points_path=points_path)
    assert result["status"] == "ok"
    assert result["checks"][0]["point_count"] == 1


def test_validate_auxiliary_inputs_rejects_unknown_point_net(tmp_path: Path):
    snapshot = make_snapshot()
    points_path = _write(
        tmp_path / "points.csv",
        "name,net,x_mm,y_mm\nTP9,NOT_A_NET,30.48,31.75\n",
    )
    result = validate_auxiliary_inputs(snapshot, points_path=points_path)
    assert result["status"] == "failed"
    assert any(item["code"] == "POINT_NET_NOT_FOUND" for item in result["errors"])


def test_validate_auxiliary_inputs_rejects_outside_board_point(tmp_path: Path):
    snapshot = make_snapshot()
    points_path = _write(
        tmp_path / "points.csv",
        "name,net,x_mm,y_mm\nTP9,GSM_TX,500,500\n",
    )
    result = validate_auxiliary_inputs(snapshot, points_path=points_path)
    assert result["status"] == "failed"
    assert any(item["code"] == "POINT_OUTSIDE_BOARD" for item in result["errors"])


def test_inspect_gerber_directory_reports_manifest(tmp_path: Path):
    gerber_dir = tmp_path / "gerber"
    gerber_dir.mkdir()
    (gerber_dir / "top.gtl").write_text("%MOMM*%\n%FSLAX46Y46*%\nG04 top copper*\n", encoding="ascii")
    result = inspect_gerber_directory(gerber_dir)
    assert result["errors"] == []
    assert len(result["files"]) == 1
    assert result["files"][0]["unit"] == "mm"
    assert result["files"][0]["sha256"]


def test_inspect_gerber_directory_rejects_empty_folder(tmp_path: Path):
    gerber_dir = tmp_path / "gerber"
    gerber_dir.mkdir()
    result = inspect_gerber_directory(gerber_dir)
    assert any(item["code"] == "GERBER_NO_FILES" for item in result["errors"])
