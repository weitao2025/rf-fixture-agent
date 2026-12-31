from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from ..assess.ai_stream import is_local_endpoint
from .nl_parser import split_clauses
from .prompt_guard import PromptGuard


DISCLAIMER = (
    "LLM 仅用于在真实候选值中做槽位消歧，不生成坐标、尺寸、线宽或新网络；"
    "最终参数仍由确定性解析器和参数校验器把关。"
)

VALID_CONFIDENCES = {"A", "B", "C"}


def _parse_model_json(content: str) -> dict[str, Any]:
    text = str(content or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start : end + 1]
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("LLM 返回内容不是 JSON 对象")
    return parsed


def candidate_values(
    snapshot: Any,
    board_profile: dict[str, Any] | None,
) -> dict[str, list[str]]:
    """Collect the only values the model is allowed to pick from.

    Everything comes from the real snapshot or the configured board profile,
    so a hallucinated net/component can be discarded by exact-match check.
    """

    profile = board_profile or {}
    nets: set[str] = set()
    if snapshot is not None:
        nets.update(str(name) for name in snapshot.net_names if name)
    for name in (profile.get("nets") or {}).keys():
        nets.add(str(name))
    for group in ("ports", "test_points"):
        for config in (profile.get(group) or {}).values():
            if isinstance(config, dict) and config.get("net"):
                nets.add(str(config["net"]))
    components: set[str] = set()
    if snapshot is not None:
        components.update(
            str(component.get("designator")).upper()
            for component in snapshot.components
            if component.get("designator")
        )
    for group in ("ports", "test_points"):
        components.update(str(ref).upper() for ref in (profile.get(group) or {}).keys())
    return {
        "nets": sorted(nets),
        "components": sorted(components),
    }


def _single_action(instruction: str) -> bool:
    """Hint scope guard: a single hint must not leak into other clauses."""

    check = PromptGuard().check(instruction)
    if not check.ok:
        return False
    return len(split_clauses(check.normalized_text)) == 1


def resolve_intent_hints(
    instruction: str,
    snapshot: Any,
    board_profile: dict[str, Any] | None,
    llm_config: dict[str, Any] | None,
) -> dict[str, Any]:
    """Ask an OpenAI-compatible model to pick net/component slots from real candidates.

    The model never returns numbers, coordinates or new names.  Its answer is
    filtered against the candidate list and only then fed into the strict
    parser as a disambiguation hint.  Any failure degrades to the fully
    deterministic parse path.
    """

    llm_cfg = dict(llm_config or {})
    base_result: dict[str, Any] = {
        "enabled": False,
        "engine": "llm_intent_disambiguation",
        "hints": {},
        "confidence": "",
        "evidence": "",
        "disclaimer": DISCLAIMER,
    }
    if not llm_cfg.get("enabled"):
        return {**base_result, "error": "LLM 未启用，使用确定性解析"}
    api_key = os.environ.get(str(llm_cfg.get("api_key_env", "OPENAI_API_KEY")), "").strip()
    if not api_key and not is_local_endpoint(llm_cfg.get("base_url")):
        return {**base_result, "error": "缺少 API Key，使用确定性解析"}
    candidates = candidate_values(snapshot, board_profile)
    if not candidates["nets"] and not candidates["components"]:
        return {**base_result, "error": "没有真实候选网络/元件，跳过 LLM 消歧"}
    if not _single_action(instruction):
        return {**base_result, "error": "多动作指令不做 LLM 消歧，避免槽位串扰"}

    model_name = str(llm_cfg.get("model", "gpt-4.1-mini"))
    prompt = (
        "你是射频测试工装改版指令的槽位消歧助手。"
        "用户会用中文描述一次改版动作，你需要从给定的真实候选值中选出目标网络和目标元件。"
        "严格约束：只能从候选列表中逐字选择；无法确定时必须返回 null；"
        "禁止编造网络名或位号，禁止输出坐标、尺寸、线宽、角度、层号等任何数值，禁止给出执行动作。"
        "返回严格 JSON，不要 Markdown："
        '{"target_net": "候选网络或 null", "target_component": "候选位号或 null",'
        '"confidence": "A|B|C", "evidence": "一句中文依据"}。'
        f"候选网络：{json.dumps(candidates['nets'], ensure_ascii=False)}。"
        f"候选元件：{json.dumps(candidates['components'], ensure_ascii=False)}。"
        f"用户指令：{instruction}"
    )
    body = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": "只输出严格 JSON，不要 Markdown。"},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.0,
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(
        str(llm_cfg.get("base_url", "https://api.openai.com/v1")).rstrip("/")
        + "/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(
            request, timeout=float(llm_cfg.get("timeout_s", 60))
        ) as response:
            data = json.loads(response.read().decode("utf-8"))
        parsed = _parse_model_json(data["choices"][0]["message"]["content"])
    except (urllib.error.URLError, KeyError, ValueError, TypeError, json.JSONDecodeError) as exc:
        return {
            **base_result,
            "enabled": True,
            "model": model_name,
            "error": f"LLM 意图消歧失败，已回退确定性解析: {exc}",
        }
    except Exception as exc:  # Defensive: disambiguation must never block parsing.
        return {
            **base_result,
            "enabled": True,
            "model": model_name,
            "error": f"LLM 意图消歧失败，已回退确定性解析: {type(exc).__name__}: {exc}",
        }

    hints: dict[str, str] = {}
    net_value = parsed.get("target_net")
    if isinstance(net_value, str) and net_value in candidates["nets"]:
        hints["target_net"] = net_value
    component_value = parsed.get("target_component")
    if isinstance(component_value, str) and component_value.upper() in candidates["components"]:
        hints["target_component"] = component_value.upper()
    confidence = str(parsed.get("confidence") or "").upper()
    if confidence not in VALID_CONFIDENCES:
        confidence = "C"
    return {
        **base_result,
        "enabled": True,
        "model": model_name,
        "hints": hints,
        "confidence": confidence,
        "evidence": str(parsed.get("evidence") or "")[:300],
    }
