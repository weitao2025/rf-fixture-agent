from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .paths import data_root


SETTINGS_FILENAME = "gui_settings.json"


def settings_path() -> Path:
    return data_root() / SETTINGS_FILENAME


@dataclass
class GuiSettings:
    """User-editable settings for the desktop shell.

    The API key is only written to disk when ``save_api_key`` is enabled.
    Regardless of that choice, the value is passed to the CLI through the
    ``OPENAI_API_KEY`` environment variable rather than command-line
    arguments.
    """

    lceda_pro_path: str = ""
    js_dir: str = ""
    llm_enabled: bool = False
    llm_preset: str = "custom"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4.1-mini"
    llm_api_key: str = ""
    llm_timeout_s: float = 60.0
    save_api_key: bool = False

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "GuiSettings":
        defaults = cls()
        timeout = payload.get("llm_timeout_s", defaults.llm_timeout_s)
        try:
            timeout_value = float(timeout)
        except (TypeError, ValueError):
            timeout_value = defaults.llm_timeout_s
        if timeout_value <= 0:
            timeout_value = defaults.llm_timeout_s
        return cls(
            lceda_pro_path=str(payload.get("lceda_pro_path") or ""),
            js_dir=str(payload.get("js_dir") or ""),
            llm_enabled=bool(payload.get("llm_enabled", False)),
            llm_preset=str(payload.get("llm_preset") or "custom"),
            llm_base_url=str(payload.get("llm_base_url") or defaults.llm_base_url),
            llm_model=str(payload.get("llm_model") or defaults.llm_model),
            llm_api_key=str(payload.get("llm_api_key") or ""),
            llm_timeout_s=timeout_value,
            save_api_key=bool(payload.get("save_api_key", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        if not self.save_api_key:
            payload["llm_api_key"] = ""
        return payload


def load_settings(path: Path | None = None) -> GuiSettings:
    target = Path(path) if path else settings_path()
    if not target.exists():
        return GuiSettings()
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return GuiSettings()
    if not isinstance(payload, dict):
        return GuiSettings()
    return GuiSettings.from_dict(payload)


def load_llm_presets(project_root: Path) -> list[dict[str, Any]]:
    """Return the model-service presets shipped with the application."""

    fallback = [
        {
            "id": "custom",
            "name": "自定义（OpenAI 兼容）",
            "base_url": "",
            "model": "",
            "requires_api_key": True,
            "note": "填写任意 OpenAI 兼容服务的 Base URL 与模型名称",
        }
    ]
    path = Path(project_root) / "config" / "llm_presets.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return fallback
    presets = payload.get("presets") if isinstance(payload, dict) else None
    if not isinstance(presets, list):
        return fallback
    result = [item for item in presets if isinstance(item, dict) and item.get("id")]
    return result or fallback


def save_settings(settings: GuiSettings, path: Path | None = None) -> Path:
    target = Path(path) if path else settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(
        json.dumps(settings.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, target)
    return target
