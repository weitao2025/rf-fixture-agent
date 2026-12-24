from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


APP_DIR_NAME = "RFFixtureAgent"


def is_frozen() -> bool:
    """Whether the application is running from a PyInstaller bundle."""

    return bool(getattr(sys, "frozen", False))


def resource_root() -> Path:
    """Return the directory that contains bundled ``config`` and ``js``."""

    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    # src/rf_fixture_gui/paths.py -> src/rf_fixture_gui -> src -> project root
    return Path(__file__).resolve().parents[2]


def data_root() -> Path:
    """Return the writable per-user data directory."""

    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    root = Path(base) if base else Path.home() / "AppData" / "Local"
    return root / APP_DIR_NAME


def runtime_root() -> Path:
    """Return the core CLI root passed through ``--root``.

    During development, the checked-in project root is used directly.  A
    frozen build copies the small configuration and bridge-script folders to
    a writable per-user runtime directory so the packaged application never
    needs to write into Program Files or PyInstaller's temporary directory.
    """

    if not is_frozen():
        return resource_root()
    destination = data_root() / "runtime"
    destination.mkdir(parents=True, exist_ok=True)
    for folder_name in ("config", "scripts", "js", "sample", "examples"):
        source = resource_root() / folder_name
        target = destination / folder_name
        if source.is_dir():
            shutil.copytree(source, target, dirs_exist_ok=True)
    (destination / "runs").mkdir(parents=True, exist_ok=True)
    return destination


def default_js_dir() -> Path:
    script_dir = runtime_root() / "scripts"
    if (script_dir / "extract_snapshot.js").is_file():
        return script_dir
    return runtime_root() / "js"


def application_icon_path() -> Path | None:
    """Return an optional bundled icon path."""

    candidate = resource_root() / "assets" / "app.ico"
    return candidate if candidate.exists() else None
