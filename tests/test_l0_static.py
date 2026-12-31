from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys

import pytest


def _run(command: list[str], cwd: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )


def test_ruff_static_baseline(project_root):
    ruff = shutil.which("ruff")
    if ruff is None:
        pytest.skip("ruff is not installed")
    result = _run(
        [
            ruff,
            "check",
            "src/rf_fixture_agent/rules",
            "src/rf_fixture_agent/report",
            "src/rf_fixture_agent/cli.py",
            "--output-format",
            "json",
        ],
        str(project_root),
    )
    try:
        findings = json.loads(result.stdout.lstrip("\ufeff") or "[]")
    except json.JSONDecodeError:
        pytest.fail(f"ruff returned non-JSON output: {result.stdout[-2000:]}")
    assert isinstance(findings, list)
    if findings:
        pytest.xfail(f"D-18: ruff reports {len(findings)} findings in rules/report/cli.py")


def test_mypy_static_baseline(project_root):
    mypy = shutil.which("mypy")
    if mypy is None:
        pytest.skip("mypy is not installed")
    result = _run(
        [
            mypy,
            "--ignore-missing-imports",
            "--show-error-codes",
            "src/rf_fixture_agent/rules",
            "src/rf_fixture_agent/report",
            "src/rf_fixture_agent/cli.py",
        ],
        str(project_root),
    )
    errors = [
        line
        for line in (result.stdout + result.stderr).splitlines()
        if re.search(r": error:", line)
    ]
    if errors:
        pytest.xfail(f"D-18: mypy reports {len(errors)} errors in rules/report/cli.py")
    assert result.returncode == 0, result.stdout + result.stderr


def test_python_310_syntax_compat(project_root):
    """D-11: pyproject declares 3.10 while main.py uses PEP 701 f-string."""

    if sys.version_info[:2] != (3, 10):
        pytest.skip("run this check under Python 3.10")
    result = _run(
        [sys.executable, "-m", "py_compile", "src/rf_fixture_gui/main.py"],
        str(project_root),
    )
    if result.returncode != 0 and "cannot include a backslash" in result.stderr:
        pytest.xfail("D-11: f-string backslash syntax requires Python 3.12")
    assert result.returncode == 0, result.stderr
