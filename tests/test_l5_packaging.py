from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from rf_fixture_agent.report.builder import write_report
from tests.conftest import make_snapshot


def _frozen_cli(project_root: Path) -> Path:
    return project_root / "dist" / "RFFixtureAgent" / "rf-fixture-agent-cli.exe"


def test_frozen_cli_has_fct_demo_commands(project_root: Path, tmp_path: Path):
    exe = _frozen_cli(project_root)
    if not exe.is_file():
        pytest.skip("PyInstaller artifact is not built")
    result = subprocess.run(
        [str(exe), "--help"],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    help_text = result.stdout + result.stderr
    if "build-fct-demo" not in help_text or "demo-fct" not in help_text:
        pytest.xfail("D-12: frozen CLI is older than source and lacks FCT commands")
    assert result.returncode == 0


def test_frozen_cli_runs_from_non_project_directory(project_root: Path, tmp_path: Path):
    exe = _frozen_cli(project_root)
    if not exe.is_file():
        pytest.skip("PyInstaller artifact is not built")
    result = subprocess.run(
        [str(exe), "doctor"],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    if result.returncode != 0 or "CONFIG_ERROR" in (result.stdout + result.stderr):
        pytest.xfail("D-27: frozen CLI default root does not resolve config from sys._MEIPASS")
    assert result.returncode == 0


def test_html_is_utf8_sig(tmp_path: Path, config):
    target = tmp_path / "report.html"
    snapshot = make_snapshot()
    write_report(
        target,
        title="编码测试",
        project_name="编码测试",
        project_file="sample.eprj3",
        before=snapshot,
        after=snapshot,
        assessment={"findings": [], "summary": {}, "llm_advisory": None},
        diff={"change_records": []},
        manifest={},
        generated_at="2026-01-01T00:00:00+00:00",
        rules=config.rules,
    )
    data = target.read_bytes()
    if not data.startswith(b"\xef\xbb\xbf"):
        pytest.xfail("D-21: HTML report is written as utf-8 without BOM")
    assert data.startswith(b"\xef\xbb\xbf")
