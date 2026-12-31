"""Self-contained Windows installer and uninstaller for RFFixtureAgent.

The installer is a PySide6 wizard that embeds the portable bundle as
``payload/`` inside a PyInstaller one-file executable.  It installs per user
into ``%LOCALAPPDATA%\\Programs\\RFFixtureAgent``, creates Start Menu and
optional desktop shortcuts, registers an uninstall entry under HKCU and copies
itself as ``uninstall.exe`` so the app can be removed without the original
setup file.

Command line:
    RFFixtureAgent-Setup-0.2.0.exe                 wizard (install)
    ... --silent [--dir PATH] [--no-desktop]       silent install
    ... --uninstall [--silent] [--remove-user-data] uninstall
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


APP_NAME = "射频测试工装 AI 改版与风险评估"
APP_ID = "RFFixtureAgent"
APP_VERSION = "0.2.0"
APP_PUBLISHER = "RF Fixture Agent"
EXE_NAME = "RFFixtureAgent.exe"
UNINSTALL_NAME = "uninstall.exe"
MANIFEST_NAME = ".install.json"
REGISTRY_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\RFFixtureAgent"
USER_DATA_DIR_NAME = "RFFixtureAgent"

ProgressFn = Callable[[int, int, str], None]


# ----------------------------------------------------------------------
# Paths
# ----------------------------------------------------------------------
def default_install_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Programs" / APP_ID


def start_menu_dir() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / APP_NAME


def desktop_shortcut_path() -> Path:
    desktop = Path(os.environ.get("USERPROFILE") or str(Path.home())) / "Desktop"
    return desktop / f"{APP_NAME}.lnk"


def user_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / USER_DATA_DIR_NAME


def payload_dir() -> Path:
    """Return the bundled portable build used as install source."""

    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        bundled = Path(str(sys._MEIPASS)) / "payload"
        if bundled.is_dir():
            return bundled
    return Path(__file__).resolve().parents[1] / "dist" / "RFFixtureAgent"


def installed_dir_from_executable() -> Path | None:
    """Return the install directory when running as ``<dir>\\uninstall.exe``."""

    if not getattr(sys, "frozen", False):
        return None
    executable = Path(sys.executable).resolve()
    directory = executable.parent
    if executable.name.lower() == UNINSTALL_NAME and directory.name == APP_ID:
        return directory
    if directory.name == APP_ID and (directory / MANIFEST_NAME).is_file():
        return directory
    return None


def _icon_path() -> Path | None:
    candidates: list[Path] = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(Path(str(sys._MEIPASS)) / "assets" / "app.ico")
    candidates.append(Path(__file__).resolve().parents[1] / "assets" / "app.ico")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


# ----------------------------------------------------------------------
# Core install / uninstall logic (importable without a Qt event loop)
# ----------------------------------------------------------------------
def _validate_target(target: Path) -> None:
    resolved = target.resolve()
    forbidden = {Path(resolved.anchor), Path.home().resolve()}
    for key in ("LOCALAPPDATA", "APPDATA", "USERPROFILE", "PROGRAMFILES", "PROGRAMFILES(X86)"):
        value = os.environ.get(key)
        if value:
            try:
                forbidden.add(Path(value).resolve())
            except OSError:
                pass
    if resolved in forbidden or len(resolved.parts) <= 2:
        raise ValueError(f"不安全的安装目录: {resolved}")
    if target.exists() and not target.is_dir():
        raise ValueError(f"安装目标不是目录: {resolved}")


def _escape_ps(value: str) -> str:
    return str(value).replace("'", "''")


def _run_powershell(script: str) -> None:
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    creationflags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
        timeout=60,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"创建快捷方式失败: {result.stderr.strip() or result.stdout.strip()}")


def create_shortcut(
    link_path: Path,
    target_path: Path,
    *,
    arguments: str = "",
    working_dir: Path | None = None,
    icon_path: Path | None = None,
    description: str = "",
) -> None:
    link_path.parent.mkdir(parents=True, exist_ok=True)
    icon = icon_path or target_path
    script = "\n".join(
        [
            "$ws = New-Object -ComObject WScript.Shell",
            f"$sc = $ws.CreateShortcut('{_escape_ps(str(link_path))}')",
            f"$sc.TargetPath = '{_escape_ps(str(target_path))}'",
            f"$sc.Arguments = '{_escape_ps(arguments)}'",
            f"$sc.WorkingDirectory = '{_escape_ps(str(working_dir or target_path.parent))}'",
            f"$sc.IconLocation = '{_escape_ps(str(icon))},0'",
            f"$sc.Description = '{_escape_ps(description or APP_NAME)}'",
            "$sc.Save()",
        ]
    )
    _run_powershell(script)


def create_shortcuts(target: Path, *, create_desktop: bool) -> list[str]:
    target = Path(target).resolve()
    created: list[str] = []
    start_dir = start_menu_dir()
    app_link = start_dir / f"{APP_NAME}.lnk"
    create_shortcut(
        app_link,
        target / EXE_NAME,
        working_dir=target,
        icon_path=target / EXE_NAME,
        description=f"{APP_NAME} {APP_VERSION}",
    )
    created.append(str(app_link))
    uninstall_link = start_dir / f"卸载 {APP_NAME}.lnk"
    create_shortcut(
        uninstall_link,
        target / UNINSTALL_NAME,
        arguments="/uninstall",
        working_dir=target,
        icon_path=target / EXE_NAME,
    )
    created.append(str(uninstall_link))
    if create_desktop:
        desktop_link = desktop_shortcut_path()
        create_shortcut(
            desktop_link,
            target / EXE_NAME,
            working_dir=target,
            icon_path=target / EXE_NAME,
            description=f"{APP_NAME} {APP_VERSION}",
        )
        created.append(str(desktop_link))
    return created


def copy_payload(source: Path, target: Path, progress: ProgressFn | None = None) -> list[str]:
    source = Path(source).resolve()
    target = Path(target).resolve()
    if not source.is_dir():
        raise FileNotFoundError(f"安装载荷目录不存在: {source}")
    _validate_target(target)
    files = [
        path
        for path in sorted(source.rglob("*"))
        if path.is_file()
        and not (path.parent == source and path.name.lower() == UNINSTALL_NAME)
        and MANIFEST_NAME not in path.name
    ]
    target.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for index, path in enumerate(files, start=1):
        relative = path.relative_to(source)
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
        copied.append(str(relative).replace("\\", "/"))
        if progress is not None:
            progress(index, len(files), str(relative))
    return copied


def write_uninstall_registry(
    target: Path,
    *,
    version: str = APP_VERSION,
    subkey: str = REGISTRY_SUBKEY,
) -> None:
    import winreg

    target = Path(target).resolve()
    uninstaller = target / UNINSTALL_NAME
    estimated_kb = 0
    for path in target.rglob("*"):
        if path.is_file():
            try:
                estimated_kb += max(1, path.stat().st_size // 1024)
            except OSError:
                pass
    values = {
        "DisplayName": f"{APP_NAME} {version}",
        "DisplayVersion": version,
        "Publisher": APP_PUBLISHER,
        "InstallLocation": str(target),
        "DisplayIcon": str(target / EXE_NAME),
        "UninstallString": f'"{uninstaller}" /uninstall',
        "QuietUninstallString": f'"{uninstaller}" /uninstall /silent',
        "NoModify": 1,
        "NoRepair": 1,
        "InstallDate": datetime.now().strftime("%Y%m%d"),
        "EstimatedSize": estimated_kb,
    }
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, subkey) as key:
        for name, value in values.items():
            if isinstance(value, int):
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)
            else:
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(value))


def remove_uninstall_registry(subkey: str = REGISTRY_SUBKEY) -> None:
    import winreg

    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, subkey)
    except FileNotFoundError:
        return
    except OSError:
        # Try to delete values individually when the key has subkeys.
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                subkey,
                0,
                winreg.KEY_ALL_ACCESS,
            ) as key:
                while True:
                    try:
                        name, _, _ = winreg.EnumValue(key, 0)
                    except OSError:
                        break
                    winreg.DeleteValue(key, name)
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, subkey)
        except OSError:
            pass


def install(
    source: Path,
    target: Path,
    *,
    create_desktop: bool = True,
    register: bool = True,
    installer_executable: Path | None = None,
    registry_subkey: str = REGISTRY_SUBKEY,
    version: str = APP_VERSION,
    progress: ProgressFn | None = None,
) -> dict[str, Any]:
    """Copy the portable bundle to ``target`` and create shortcuts/registry."""

    target = Path(target).resolve()
    copied = copy_payload(source, target, progress)
    executable = Path(installer_executable) if installer_executable else None
    if executable is None and getattr(sys, "frozen", False):
        executable = Path(sys.executable)
    uninstaller_path: str | None = None
    if executable is not None and executable.is_file():
        destination = target / UNINSTALL_NAME
        shutil.copy2(executable, destination)
        uninstaller_path = str(destination)
        copied.append(UNINSTALL_NAME)
    shortcuts = create_shortcuts(target, create_desktop=create_desktop)
    if register:
        write_uninstall_registry(target, version=version, subkey=registry_subkey)
    manifest = {
        "app": APP_ID,
        "version": version,
        "install_dir": str(target),
        "files": copied,
        "shortcuts": shortcuts,
        "registry_subkey": registry_subkey,
        "installed_at": datetime.now(timezone.utc).isoformat(),
        "desktop_shortcut": create_desktop,
    }
    (target / MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def _schedule_cleanup(target: Path) -> None:
    """Remove ``target`` after the uninstaller process has exited."""

    command = f'ping -n 6 127.0.0.1 >nul & rmdir /s /q "{target}"'
    creationflags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) | getattr(
        subprocess, "DETACHED_PROCESS", 0
    )
    subprocess.Popen(
        ["cmd", "/c", command],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
        close_fds=True,
    )


def uninstall(
    target: Path,
    *,
    silent: bool = False,
    registry_subkey: str | None = None,
    remove_user_data: bool = False,
    schedule_cleanup: bool = True,
) -> dict[str, Any]:
    """Remove shortcuts, registry entry and installed files."""

    target = Path(target).resolve()
    manifest: dict[str, Any] = {}
    manifest_path = target / MANIFEST_NAME
    if manifest_path.is_file():
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                manifest = payload
        except (OSError, json.JSONDecodeError):
            manifest = {}
    if not manifest and target.name != APP_ID:
        raise ValueError(f"拒绝卸载非本应用目录: {target}")
    shortcut_paths = list(manifest.get("shortcuts") or [])
    default_links = [
        str(start_menu_dir() / f"{APP_NAME}.lnk"),
        str(start_menu_dir() / f"卸载 {APP_NAME}.lnk"),
        str(desktop_shortcut_path()),
    ]
    for item in default_links:
        if item not in shortcut_paths:
            shortcut_paths.append(item)
    removed: list[str] = []
    for item in shortcut_paths:
        path = Path(item)
        try:
            if path.is_file():
                path.unlink()
                removed.append(str(path))
        except OSError:
            pass
    menu_dir = start_menu_dir()
    try:
        if menu_dir.is_dir() and not any(menu_dir.iterdir()):
            menu_dir.rmdir()
    except OSError:
        pass
    subkey = registry_subkey or str(manifest.get("registry_subkey") or REGISTRY_SUBKEY)
    remove_uninstall_registry(subkey)
    if remove_user_data:
        shutil.rmtree(user_data_dir(), ignore_errors=True)
    if schedule_cleanup:
        _schedule_cleanup(target)
    return {
        "target": str(target),
        "removed_shortcuts": removed,
        "registry_removed": True,
        "user_data_removed": bool(remove_user_data),
        "cleanup_scheduled": bool(schedule_cleanup),
    }


# ----------------------------------------------------------------------
# UI
# ----------------------------------------------------------------------
def _run_installer_ui(payload: Path, target: Path, create_desktop: bool, launch: bool) -> int:
    from PySide6.QtCore import Qt, QThread, Signal
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QFileDialog,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QTextBrowser,
        QVBoxLayout,
        QWidget,
    )

    class InstallWorker(QThread):
        progress = Signal(int, str)
        succeeded = Signal(object)
        failed = Signal(str)

        def run(self) -> None:  # noqa: D401 - QThread API
            try:
                manifest = install(
                    payload,
                    self._target,
                    create_desktop=self._desktop,
                    installer_executable=Path(sys.executable) if getattr(sys, "frozen", False) else None,
                    progress=self._emit_progress,
                )
            except Exception as exc:  # surface any failure in the dialog
                self.failed.emit(f"{type(exc).__name__}: {exc}")
                return
            self.succeeded.emit(manifest)

        def __init__(self, target: Path, desktop: bool, parent=None):
            super().__init__(parent)
            self._target = target
            self._desktop = desktop

        def _emit_progress(self, index: int, total: int, relative: str) -> None:
            percent = int(index * 100 / max(total, 1))
            self.progress.emit(percent, relative)

    application = QApplication.instance() or QApplication(sys.argv)
    application.setApplicationName("RFFixtureAgent Setup")
    application.setStyle("Fusion")
    application.setFont(QFont("Microsoft YaHei UI", 9))
    icon = _icon_path()
    if icon is not None:
        application.setWindowIcon(QIcon(str(icon)))

    class SetupWindow(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self._worker: InstallWorker | None = None
            self._installed_target: Path | None = None
            self.setWindowTitle(f"{APP_NAME} 安装程序 {APP_VERSION}")
            self.setMinimumWidth(620)
            self._build()

        def _build(self) -> None:
            layout = QVBoxLayout(self)
            layout.setContentsMargins(22, 20, 22, 18)
            layout.setSpacing(10)
            title = QLabel(f"{APP_NAME} {APP_VERSION}")
            title.setStyleSheet("font-size: 16px; font-weight: 600; color: #101828;")
            layout.addWidget(title)
            subtitle = QLabel("面向射频测试工装的前置设计自查与 AI 实时分析桌面套件")
            subtitle.setStyleSheet("color: #475467;")
            layout.addWidget(subtitle)
            license_view = QTextBrowser()
            license_view.setMaximumHeight(96)
            license_view.setHtml(
                "<p><b>安装说明：</b>本程序按当前用户安装，无需管理员权限。"
                "将安装桌面界面 RFFixtureAgent.exe 与核心命令行 rf-fixture-agent-cli.exe，"
                "并创建开始菜单快捷方式与卸载入口。</p>"
                "<p><b>许可：</b>MIT License。本工具为前置设计自查，"
                "不等同 SI/PI 仿真，不能替代 HFSS/ADS/CST 或实验室实测；"
                "AI 解读仅为辅助参考，需工程师复核。</p>"
            )
            layout.addWidget(license_view)
            row = QHBoxLayout()
            row.addWidget(QLabel("安装目录："))
            self.dir_edit = QLineEdit(str(target))
            row.addWidget(self.dir_edit, 1)
            browse = QPushButton("浏览...")
            browse.clicked.connect(self._browse)
            row.addWidget(browse)
            layout.addLayout(row)
            self.desktop_check = QCheckBox("创建桌面快捷方式")
            self.desktop_check.setChecked(create_desktop)
            layout.addWidget(self.desktop_check)
            self.launch_check = QCheckBox("安装完成后启动应用")
            self.launch_check.setChecked(launch)
            layout.addWidget(self.launch_check)
            note = QLabel(
                "用户设置与历史运行记录保存在 %LOCALAPPDATA%\\RFFixtureAgent，"
                "卸载时默认保留；需要彻底清理可在卸载界面勾选删除。"
            )
            note.setWordWrap(True)
            note.setStyleSheet("color: #667085;")
            layout.addWidget(note)
            self.status_label = QLabel("准备就绪")
            self.status_label.setStyleSheet("color: #344054;")
            layout.addWidget(self.status_label)
            self.progress_bar = QProgressBar()
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
            layout.addWidget(self.progress_bar)
            buttons = QHBoxLayout()
            buttons.addStretch(1)
            self.cancel_button = QPushButton("取消")
            self.cancel_button.clicked.connect(self.close)
            buttons.addWidget(self.cancel_button)
            self.install_button = QPushButton("开始安装")
            self.install_button.setObjectName("primaryButton")
            self.install_button.setStyleSheet(
                "QPushButton { background: #175cd3; color: white; padding: 7px 18px; border-radius: 4px; }"
                "QPushButton:disabled { background: #b2ccff; }"
            )
            self.install_button.clicked.connect(self._start)
            buttons.addWidget(self.install_button)
            layout.addLayout(buttons)

        def _browse(self) -> None:
            selected = QFileDialog.getExistingDirectory(self, "选择安装目录", self.dir_edit.text())
            if selected:
                self.dir_edit.setText(selected)

        def _start(self) -> None:
            target_dir = Path(self.dir_edit.text().strip() or str(default_install_dir())).expanduser()
            try:
                _validate_target(target_dir)
            except ValueError as exc:
                QMessageBox.warning(self, "安装目录不可用", str(exc))
                return
            self.install_button.setEnabled(False)
            self.cancel_button.setEnabled(False)
            self.dir_edit.setEnabled(False)
            self.desktop_check.setEnabled(False)
            self.launch_check.setEnabled(False)
            self.status_label.setText("正在安装...")
            worker = InstallWorker(target_dir, self.desktop_check.isChecked(), self)
            worker.progress.connect(self._on_progress)
            worker.succeeded.connect(self._on_succeeded)
            worker.failed.connect(self._on_failed)
            self._worker = worker
            worker.start()

        def _on_progress(self, percent: int, relative: str) -> None:
            self.progress_bar.setValue(max(0, min(100, percent)))
            self.status_label.setText(f"正在复制：{relative}")

        def _on_succeeded(self, manifest: object) -> None:
            self.progress_bar.setValue(100)
            self.status_label.setText("安装完成。")
            self._installed_target = Path(str((manifest or {}).get("install_dir") or ""))
            should_launch = self.launch_check.isChecked()
            self.install_button.setText("完成")
            try:
                self.install_button.clicked.disconnect()
            except RuntimeError:
                pass
            self.install_button.setEnabled(True)
            self.install_button.clicked.connect(self._finish)
            self._finish_launch = should_launch

        def _on_failed(self, message: str) -> None:
            self.status_label.setText("安装失败。")
            self.install_button.setEnabled(True)
            self.cancel_button.setEnabled(True)
            self.dir_edit.setEnabled(True)
            QMessageBox.critical(self, "安装失败", message)

        def _finish(self) -> None:
            if getattr(self, "_finish_launch", False) and self._installed_target:
                executable = self._installed_target / EXE_NAME
                if executable.is_file():
                    try:
                        subprocess.Popen(
                            [str(executable)],
                            cwd=str(self._installed_target),
                            close_fds=True,
                        )
                    except OSError:
                        pass
            self.close()

        def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
            if self._worker is not None and self._worker.isRunning():
                event.ignore()
                return
            event.accept()

    window = SetupWindow()
    window.show()
    return int(application.exec())


def _run_uninstall_ui(target: Path) -> int:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QHBoxLayout,
        QLabel,
        QMessageBox,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )

    application = QApplication.instance() or QApplication(sys.argv)
    application.setApplicationName("RFFixtureAgent Uninstall")
    application.setStyle("Fusion")
    application.setFont(QFont("Microsoft YaHei UI", 9))
    icon = _icon_path()
    if icon is not None:
        application.setWindowIcon(QIcon(str(icon)))

    class UninstallWindow(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle(f"卸载 {APP_NAME}")
            self.setMinimumWidth(520)
            layout = QVBoxLayout(self)
            layout.setContentsMargins(22, 20, 22, 18)
            layout.setSpacing(10)
            title = QLabel(f"卸载 {APP_NAME} {APP_VERSION}")
            title.setStyleSheet("font-size: 15px; font-weight: 600; color: #101828;")
            layout.addWidget(title)
            info = QLabel(
                f"将从以下目录移除本应用的程序文件、快捷方式与卸载注册项：\n{target}\n\n"
                "用户设置与历史运行记录保存在 %LOCALAPPDATA%\\RFFixtureAgent，默认保留。"
            )
            info.setWordWrap(True)
            info.setStyleSheet("color: #344054;")
            layout.addWidget(info)
            self.remove_data = QCheckBox("同时删除用户设置与历史运行记录")
            self.remove_data.setChecked(False)
            layout.addWidget(self.remove_data)
            buttons = QHBoxLayout()
            buttons.addStretch(1)
            cancel = QPushButton("取消")
            cancel.clicked.connect(self.close)
            buttons.addWidget(cancel)
            self.confirm = QPushButton("卸载")
            self.confirm.setStyleSheet(
                "QPushButton { background: #b42318; color: white; padding: 7px 18px; border-radius: 4px; }"
            )
            self.confirm.clicked.connect(self._run)
            buttons.addWidget(self.confirm)
            layout.addLayout(buttons)

        def _run(self) -> None:
            try:
                uninstall(target, silent=True, remove_user_data=self.remove_data.isChecked())
            except Exception as exc:  # show the failure instead of dying silently
                QMessageBox.critical(self, "卸载失败", str(exc))
                return
            QMessageBox.information(
                self,
                "卸载完成",
                "程序文件、快捷方式与卸载注册项已移除。\n如某些文件正被占用，将在数秒后自动清理。",
            )
            self.close()

    window = UninstallWindow()
    window.show()
    return int(application.exec())


def _report(payload: dict[str, Any], log_path: str | None = None) -> None:
    """Write a one-line JSON result to stdout (if any) and an optional log."""

    text = json.dumps(payload, ensure_ascii=False)
    stream = getattr(sys, "stdout", None)
    if stream is not None:
        try:
            print(text, flush=True)
        except OSError:
            pass
    if log_path:
        try:
            Path(log_path).write_text(text + "\n", encoding="utf-8")
        except OSError:
            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RFFixtureAgent installer")
    parser.add_argument("--uninstall", action="store_true", help="卸载已安装的应用")
    parser.add_argument("--silent", action="store_true", help="无界面静默模式")
    parser.add_argument("--dir", dest="target", default=None, help="安装目录")
    parser.add_argument("--no-desktop", action="store_true", help="不创建桌面快捷方式")
    parser.add_argument("--payload", default=None, help="便携包目录（开发调试用）")
    parser.add_argument("--remove-user-data", action="store_true", help="卸载时删除用户数据")
    parser.add_argument("--launch", action="store_true", help="安装完成后启动应用")
    parser.add_argument("--log", default=None, help="静默模式下把 JSON 结果写入该文件")
    parser.add_argument(
        "--no-cleanup",
        action="store_true",
        help="卸载调试用：不安排退出后的目录清理",
    )
    args, _ = parser.parse_known_args(argv)

    explicit_target = Path(args.target).expanduser() if args.target else None
    if args.uninstall:
        target = explicit_target or installed_dir_from_executable() or default_install_dir()
    else:
        target = explicit_target or default_install_dir()
    source = Path(args.payload).expanduser() if args.payload else payload_dir()

    if args.uninstall:
        if args.silent:
            try:
                result = uninstall(
                    target,
                    silent=True,
                    remove_user_data=args.remove_user_data,
                    schedule_cleanup=not args.no_cleanup,
                )
            except Exception as exc:
                _report({"status": "error", "error": str(exc)}, args.log)
                return 2
            _report({"status": "ok", **result}, args.log)
            return 0
        return _run_uninstall_ui(target)

    if args.silent:
        try:
            manifest = install(
                source,
                target,
                create_desktop=not args.no_desktop,
                installer_executable=Path(sys.executable) if getattr(sys, "frozen", False) else None,
                progress=lambda index, total, rel: None,
            )
        except Exception as exc:
            _report({"status": "error", "error": str(exc)}, args.log)
            return 2
        _report(
            {
                "status": "ok",
                "install_dir": manifest["install_dir"],
                "version": manifest["version"],
                "files": len(manifest["files"]),
                "shortcuts": manifest["shortcuts"],
            },
            args.log,
        )
        return 0

    return _run_installer_ui(source, target, not args.no_desktop, args.launch)


if __name__ == "__main__":
    raise SystemExit(main())
