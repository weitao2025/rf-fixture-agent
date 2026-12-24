from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .errors import ConfigError


def _env_text(name: str) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _env_bool(name: str) -> bool | None:
    value = _env_text(name)
    if value is None:
        return None
    return value.lower() in {"1", "true", "yes", "on"}


def _env_float(name: str) -> float | None:
    value = _env_text(name)
    if value is None:
        return None
    try:
        return float(value)
    except ValueError as exc:
        raise ConfigError(f"环境变量 {name} 不是合法数字: {value}") from exc


@dataclass
class AppConfig:
    eda: dict[str, Any]
    paths: dict[str, Any]
    safety: dict[str, Any]
    report: dict[str, Any]
    llm: dict[str, Any]


@dataclass
class ConfigBundle:
    app: AppConfig
    rules: dict[str, Any]
    board_profile: dict[str, Any]
    llm: dict[str, Any]
    root: Path

    @property
    def work_root(self) -> Path:
        return self.root / str(self.app.paths.get("work_root", "runs"))

    @property
    def examples_root(self) -> Path:
        return self.root / str(self.app.paths.get("examples_root", "sample"))

    @property
    def js_dir(self) -> Path:
        """Return the bridge-script directory.

        The GUI uses ``RF_FIXTURE_AGENT_JS_DIR`` so users can choose a custom
        bridge directory without editing the core configuration.  The normal
        CLI path remains ``<root>/js`` when the variable is absent.
        """

        configured = _env_text("RF_FIXTURE_AGENT_JS_DIR")
        if configured:
            return Path(configured).expanduser().resolve()
        script_dir = self.root / "scripts"
        if (script_dir / "extract_snapshot.js").is_file():
            return script_dir
        return self.root / "js"


def _load_yaml(path: Path, *, required: bool = True) -> dict[str, Any]:
    if not path.exists():
        if required:
            raise ConfigError(f"配置文件不存在: {path}")
        return {}
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except Exception as exc:
        raise ConfigError(f"读取配置失败: {path}: {exc}") from exc
    return data or {}


def load_configs(project_root: str | Path | None = None) -> ConfigBundle:
    root = Path(project_root or os.environ.get("RF_FIXTURE_AGENT_ROOT", Path.cwd())).resolve()
    config_dir = root / "config"
    app_data = _load_yaml(config_dir / "app.yaml")
    rules = _load_yaml(config_dir / "rules.yaml")
    board_profile = _load_yaml(config_dir / "board_profile.yaml")
    llm = _load_yaml(config_dir / "llm.yaml", required=False)
    if not llm:
        llm = _load_yaml(config_dir / "llm.yaml.example", required=False)
    app = AppConfig(
        eda=dict(app_data.get("eda") or {}),
        paths=dict(app_data.get("paths") or {}),
        safety=dict(app_data.get("safety") or {}),
        report=dict(app_data.get("report") or {}),
        llm=dict(app_data.get("llm") or {}),
    )
    # Environment overrides keep the core CLI usable from the desktop shell
    # without mutating the checked-in YAML configuration.
    eda_executable = _env_text("RF_FIXTURE_AGENT_EDA_EXECUTABLE")
    if eda_executable:
        app.eda["executable"] = eda_executable
    llm_enabled = _env_bool("RF_FIXTURE_AGENT_LLM_ENABLED")
    if llm_enabled is not None:
        llm["enabled"] = llm_enabled
    for environment_name, config_key in (
        ("RF_FIXTURE_AGENT_LLM_BASE_URL", "base_url"),
        ("RF_FIXTURE_AGENT_LLM_MODEL", "model"),
    ):
        override = _env_text(environment_name)
        if override:
            llm[config_key] = override
    llm_timeout = _env_float("RF_FIXTURE_AGENT_LLM_TIMEOUT_S")
    if llm_timeout is not None:
        llm["timeout_s"] = llm_timeout
    return ConfigBundle(app=app, rules=rules, board_profile=board_profile, llm=llm, root=root)
