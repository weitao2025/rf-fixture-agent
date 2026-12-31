from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest


def _load_installer(project_root: Path):
    path = project_root / "packaging" / "installer_app.py"
    spec = importlib.util.spec_from_file_location("installer_app_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "userprofile"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    return tmp_path


@pytest.fixture()
def payload(tmp_path: Path) -> Path:
    source = tmp_path / "payload"
    (source / "config").mkdir(parents=True)
    (source / "RFFixtureAgent.exe").write_bytes(b"MZ-fake-gui")
    (source / "rf-fixture-agent-cli.exe").write_bytes(b"MZ-fake-cli")
    (source / "config" / "app.yaml").write_text("eda: {}\n", encoding="utf-8")
    return source


def test_validate_target_rejects_dangerous_directories():
    installer = _load_installer(Path(__file__).resolve().parents[1])
    with pytest.raises(ValueError):
        installer._validate_target(Path.home())
    with pytest.raises(ValueError):
        installer._validate_target(Path(Path.cwd().anchor))


def test_install_copies_payload_shortcuts_registry_and_manifest(
    project_root: Path, isolated_env, payload: Path
):
    installer = _load_installer(project_root)
    if installer.os.name != "nt":
        pytest.skip("Windows installer")
    target = isolated_env / "Programs" / "RFFixtureAgent"
    subkey = r"Software\RFFixtureAgentUnitTest\Uninstall"
    try:
        manifest = installer.install(
            payload,
            target,
            create_desktop=True,
            registry_subkey=subkey,
            installer_executable=None,
        )
        assert (target / "RFFixtureAgent.exe").read_bytes() == b"MZ-fake-gui"
        assert (target / "config" / "app.yaml").is_file()
        assert len(manifest["shortcuts"]) == 3
        for shortcut in manifest["shortcuts"]:
            assert Path(shortcut).is_file(), shortcut
        manifest_file = target / installer.MANIFEST_NAME
        saved = json.loads(manifest_file.read_text(encoding="utf-8"))
        assert saved["app"] == "RFFixtureAgent"
        assert saved["version"] == installer.APP_VERSION
        assert "RFFixtureAgent.exe" in saved["files"]

        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as key:
            display_name, _ = winreg.QueryValueEx(key, "DisplayName")
            install_location, _ = winreg.QueryValueEx(key, "InstallLocation")
        assert installer.APP_VERSION in display_name
        assert install_location == str(target.resolve())

        result = installer.uninstall(target, registry_subkey=subkey, schedule_cleanup=False)
        assert result["registry_removed"] is True
        assert len(result["removed_shortcuts"]) == 3
        for shortcut in manifest["shortcuts"]:
            assert not Path(shortcut).exists()
        with pytest.raises(FileNotFoundError):
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey)
        assert not installer.start_menu_dir().exists()
    finally:
        shutil.rmtree(target, ignore_errors=True)


def test_uninstall_refuses_foreign_directory(project_root: Path, tmp_path: Path):
    installer = _load_installer(project_root)
    foreign = tmp_path / "im-not-the-app"
    foreign.mkdir()
    with pytest.raises(ValueError):
        installer.uninstall(foreign, schedule_cleanup=False)


def test_installed_dir_from_executable_detects_uninstaller(
    project_root: Path, tmp_path: Path, monkeypatch
):
    installer = _load_installer(project_root)
    target = tmp_path / "RFFixtureAgent"
    target.mkdir()
    uninstaller = target / "uninstall.exe"
    uninstaller.write_bytes(b"MZ")
    monkeypatch.setattr(installer.sys, "frozen", True, raising=False)
    monkeypatch.setattr(installer.sys, "executable", str(uninstaller))
    assert installer.installed_dir_from_executable() == target.resolve()

    elsewhere = tmp_path / "downloads" / "RFFixtureAgent-Setup-0.2.0.exe"
    elsewhere.parent.mkdir()
    elsewhere.write_bytes(b"MZ")
    monkeypatch.setattr(installer.sys, "executable", str(elsewhere))
    assert installer.installed_dir_from_executable() is None
