from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from rf_fixture_agent.domain.models import DesignSnapshot
from rf_fixture_agent.eda.cli import LcedaCli
from rf_fixture_agent.errors import (
    ProjectInvalidError,
    RfAgentError,
)
from rf_fixture_agent.intent import llm_resolver
from rf_fixture_agent.safety.project_guard import create_run_workspace
from rf_fixture_agent.utils.files import new_run_id, write_json


def test_corrupt_eprj3_is_rejected(tmp_path: Path):
    bad = tmp_path / "bad.eprj3"
    bad.write_text("{not json", encoding="utf-8")
    from rf_fixture_agent.loader.project_loader import ProjectLoader

    with pytest.raises(ProjectInvalidError):
        ProjectLoader.inspect_entry(bad)


def test_non_eprj3_suffix_is_rejected(tmp_path: Path):
    txt = tmp_path / "board.txt"
    txt.write_text("not a project", encoding="utf-8")
    from rf_fixture_agent.loader.project_loader import ProjectLoader

    with pytest.raises(ProjectInvalidError):
        ProjectLoader.resolve_entry(txt)


def test_path_with_spaces_and_chinese_is_resolved(project_root: Path, tmp_path: Path):
    source = project_root / "sample" / "gsm_harmonic_fixture"
    target = tmp_path / "含 空格 的 工程"
    shutil.copytree(source, target)
    from rf_fixture_agent.loader.project_loader import ProjectLoader

    entry = ProjectLoader.resolve_entry(target)
    assert entry.suffix == ".eprj3"
    assert "含 空格" in str(entry)


def test_explicit_missing_lceda_executable_is_not_hidden():
    cli = LcedaCli("definitely-not-installed-xyz")
    # D-23: current code falls back to the developer's absolute path instead.
    if cli.executable_path.lower() != "definitely-not-installed-xyz":
        pytest.xfail("D-23: explicit invalid executable silently falls back to D:\\APP\\lceda-pro")
    assert cli.executable_path.lower() == "definitely-not-installed-xyz"


def test_llm_non_json_and_empty_are_non_blocking(monkeypatch, snapshot, config):
    monkeypatch.setenv("TEST_INTENT_API_KEY", "secret")
    llm_config = {
        "enabled": True,
        "api_key_env": "TEST_INTENT_API_KEY",
        "base_url": "http://127.0.0.1:9/v1",
        "timeout_s": 0.01,
    }

    def _timeout(request, timeout=60):
        raise TimeoutError("forced timeout")

    monkeypatch.setattr(llm_resolver.urllib.request, "urlopen", _timeout)
    result = llm_resolver.resolve_intent_hints(
        "把 GSM_TX 走线加宽到 20 mil",
        snapshot,
        config.board_profile,
        llm_config,
    )
    assert result["hints"] == {}
    assert result["error"]

    with pytest.raises((ValueError, json.JSONDecodeError)):
        llm_resolver._parse_model_json("")
    with pytest.raises((ValueError, json.JSONDecodeError)):
        llm_resolver._parse_model_json("not-json")


def test_write_json_cleans_tmp_file_on_replace_failure(tmp_path: Path, monkeypatch):
    target = tmp_path / "x.json"
    import rf_fixture_agent.utils.files as files

    monkeypatch.setattr(files.os, "replace", lambda src, dst: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        write_json(target, {"a": 1})
    if target.with_suffix(".json.tmp").exists():
        pytest.xfail("D-25: write_json leaves x.json.tmp after os.replace failure")
    assert not target.with_suffix(".json.tmp").exists()


def test_work_root_must_be_directory(tmp_path: Path, project_root: Path):
    work_root = tmp_path / "work-root-file"
    work_root.write_text("not a directory", encoding="utf-8")
    entry = project_root / "sample" / "gsm_harmonic_fixture" / "gsm_harmonic_fixture.eprj3"
    try:
        create_run_workspace(entry, work_root)
    except FileExistsError:
        pytest.xfail("D-30: create_run_workspace raises raw FileExistsError without domain error")
    except RfAgentError:
        return
    pytest.fail("expected create_run_workspace to reject work_root file")


def test_new_run_id_is_unique():
    ids = {new_run_id() for _ in range(100)}
    assert len(ids) == 100
