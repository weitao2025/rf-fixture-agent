from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Iterator

from ..domain.models import DesignSnapshot
from .geometry_digest import build_geometry_digest


DISCLAIMER = (
    "AI 实时解读仅为辅助参考，固定规则引擎是主评估；"
    "不等同 SI/PI 仿真，不能替代 HFSS/ADS/CST 或实验室实测，结论需工程师复核。"
)

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}

REVIEW_SYSTEM_PROMPT = (
    "你是资深射频测试工装（RF FCT / ATE Fixture）工程师助理。"
    "下面给出从嘉立创 EDA 真实工程提取的几何摘要和固定规则引擎的风险结果。"
    "请用中文写一份面向工程师的风险解读，结构如下：\n"
    "## 总体判断\n一句话概括最高风险等级、主要风险网络与区域。\n"
    "## 关键风险解读\n按等级从高到低解读主要风险：涉及网络、大致位置、为什么危险、改版时注意什么。\n"
    "## 改版与验证建议\n给出可执行的工程建议（注明是建议，不会自动执行），必要时给出验证方法。\n"
    "## 待人工复核项\n列出数据缺口、规则冲突或需要人工确认的不确定性。\n"
    "严格约束：\n"
    "1. 固定规则结果是主评估，不得修改、覆盖或删除；你只做辅助解读。\n"
    "2. 只能引用给出的网络名、坐标、图元 ID，禁止编造不存在的对象、数值或仿真结论。\n"
    "3. 不替代 HFSS/ADS/场求解或 TDR 实测；不要声称已完成仿真或测量。\n"
    "4. 用简洁的 Markdown 输出，不要输出 JSON 代码块。"
)


def api_key_for(llm_cfg: dict[str, Any]) -> str:
    """Return the configured API key from its environment variable."""

    env_name = str(llm_cfg.get("api_key_env") or "OPENAI_API_KEY")
    return str(os.environ.get(env_name, "") or "").strip()


def is_local_endpoint(base_url: Any) -> bool:
    """Whether ``base_url`` points at a local model server (e.g. Ollama)."""

    try:
        hostname = (urllib.parse.urlparse(str(base_url or "")).hostname or "").lower()
    except ValueError:
        return False
    return hostname in LOCAL_HOSTS


def llm_ready(llm_cfg: dict[str, Any] | None) -> tuple[bool, str]:
    """Return ``(ready, reason)`` for the AI review path.

    A local OpenAI-compatible server (Ollama, vLLM, LM Studio) usually runs
    without an API key, so an empty key is accepted for localhost endpoints.
    """

    cfg = dict(llm_cfg or {})
    if not cfg.get("enabled"):
        return False, (
            "大模型未启用：请在设置中勾选启用，或设置环境变量 "
            "RF_FIXTURE_AGENT_LLM_ENABLED=1"
        )
    base_url = str(cfg.get("base_url") or "").strip()
    if not base_url:
        return False, "未配置模型服务 Base URL"
    if not str(cfg.get("model") or "").strip():
        return False, "未配置模型名称"
    if not api_key_for(cfg) and not is_local_endpoint(base_url):
        env_name = str(cfg.get("api_key_env") or "OPENAI_API_KEY")
        return False, f"缺少 API Key：请设置环境变量 {env_name} 或在设置中填写"
    return True, ""


def _auth_headers(llm_cfg: dict[str, Any]) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    api_key = api_key_for(llm_cfg)
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def _http_error_message(exc: urllib.error.HTTPError) -> str:
    body = ""
    try:
        raw = exc.read()
        body = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    except Exception:
        body = ""
    detail = ""
    if body:
        try:
            payload = json.loads(body)
            error = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(error, dict):
                detail = str(error.get("message") or "")
            elif error:
                detail = str(error)
            elif isinstance(payload, dict):
                detail = str(payload.get("message") or "")
        except json.JSONDecodeError:
            detail = body.strip()[:200]
    code = int(getattr(exc, "code", 0) or 0)
    if code == 401:
        prefix = "API Key 无效或未授权（HTTP 401）"
    elif code == 403:
        prefix = "无权访问该模型（HTTP 403）"
    elif code == 404:
        prefix = "模型或 Base URL 不正确（HTTP 404）"
    elif code == 429:
        prefix = "模型服务限流或额度不足（HTTP 429）"
    else:
        prefix = f"模型服务返回错误（HTTP {code}）"
    return f"{prefix}: {detail}" if detail else prefix


def _friendly_error(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return _http_error_message(exc)
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, "reason", None) or exc
        return f"无法连接模型服务，请检查网络与 Base URL：{reason}"
    if isinstance(exc, TimeoutError):
        return "模型请求超时，请检查网络或在设置中增大超时时间"
    return f"{type(exc).__name__}: {exc}"


def _iter_lines(response: Any) -> Iterator[str]:
    for raw in response:
        if isinstance(raw, bytes):
            yield raw.decode("utf-8", "replace")
        else:
            yield str(raw)


def _extract_content_choice(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    choices = payload.get("choices") or []
    if not choices:
        return ""
    choice = choices[0] or {}
    delta = choice.get("delta") or {}
    content = delta.get("content") if isinstance(delta, dict) else None
    if content is None:
        message = choice.get("message") or {}
        content = message.get("content") if isinstance(message, dict) else None
    return str(content) if content else ""


def iter_sse_deltas(response: Any) -> Iterator[str]:
    """Yield text deltas from an OpenAI-compatible SSE stream.

    Non-streaming JSON responses (some proxies ignore ``stream: true``) are
    also accepted when the body carries ``choices[0].message.content``.
    """

    emitted = False
    raw_lines: list[str] = []
    for line in _iter_lines(response):
        line = line.strip()
        if not line:
            continue
        raw_lines.append(line)
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("error"):
            error = data.get("error")
            message = error.get("message") if isinstance(error, dict) else str(error)
            raise RuntimeError(f"模型服务返回错误: {message}")
        content = _extract_content_choice(data)
        if content:
            emitted = True
            yield content
    if not emitted and raw_lines:
        joined = "\n".join(raw_lines)
        try:
            data = json.loads(joined)
        except json.JSONDecodeError:
            return
        content = _extract_content_choice(data)
        if content:
            yield content


def stream_chat(
    llm_cfg: dict[str, Any],
    messages: list[dict[str, str]],
    *,
    timeout_s: float | None = None,
    temperature: float = 0.2,
) -> Iterator[str]:
    """Call ``/chat/completions`` with ``stream: true`` and yield deltas."""

    base_url = str(llm_cfg.get("base_url") or "https://api.openai.com/v1").strip().rstrip("/")
    model = str(llm_cfg.get("model") or "gpt-4.1-mini")
    body = {
        "model": model,
        "messages": messages,
        "temperature": float(temperature),
        "stream": True,
    }
    headers = _auth_headers(llm_cfg)
    headers["Accept"] = "text/event-stream"
    request = urllib.request.Request(
        base_url + "/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    timeout = float(timeout_s if timeout_s is not None else llm_cfg.get("timeout_s", 60))
    with urllib.request.urlopen(request, timeout=timeout) as response:
        yield from iter_sse_deltas(response)


def build_review_messages(
    snapshot: DesignSnapshot,
    findings: list[dict[str, Any]],
    summary: dict[str, Any],
    config: Any,
    *,
    question: str | None = None,
    previous_answer: str | None = None,
) -> list[dict[str, str]]:
    """Build the prompt for one review or follow-up question."""

    digest = build_geometry_digest(snapshot, findings, summary, config)
    rule_summary = {
        "rule_count": summary.get("rule_count"),
        "finding_count": len(findings),
        "highest_severity": summary.get("highest_severity"),
        "highest_score": summary.get("highest_score"),
        "rule_conflict_count": summary.get("rule_conflict_count"),
        "rule_conflicts": summary.get("rule_conflicts") or [],
        "data_complete": summary.get("data_complete"),
        "data_gaps": summary.get("data_gaps") or [],
        "basis_counts": summary.get("basis_counts"),
    }
    context = {
        "project": {
            "name": str((snapshot.project or {}).get("friendlyName") or ""),
            "counts": snapshot.counts(),
        },
        "rule_summary": rule_summary,
        "rule_findings": [
            {
                "rule_id": str(item.get("rule_id", "")),
                "severity": str(item.get("severity", "")),
                "score": item.get("score"),
                "nets": list(item.get("nets") or []),
                "layer_ids": list(item.get("layer_ids") or []),
                "coordinates": list(item.get("coordinates") or []),
                "reason": str(item.get("reason", "")),
                "recommendation": str(item.get("recommendation", "")),
                "basis_label": str(item.get("basis_label") or "【硬规则】"),
            }
            for item in findings[:40]
        ],
        "geometry_digest": digest,
    }
    user_parts = [
        "以下是从真实 .eprj3 工程提取的上下文（JSON）：",
        json.dumps(context, ensure_ascii=False, separators=(",", ":")),
    ]
    if previous_answer:
        user_parts.append(
            "你上一次的解读（供追问参考，最多 4000 字）：\n"
            + previous_answer[:4000]
        )
    if question:
        user_parts.append(
            "工程师追问：" + question.strip() + "\n请结合上述上下文直接回答，保持简洁、可执行。"
        )
    else:
        user_parts.append("请按约定结构输出风险解读。")
    return [
        {"role": "system", "content": REVIEW_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]


def review_events(
    snapshot: DesignSnapshot,
    findings: list[dict[str, Any]],
    summary: dict[str, Any],
    config: Any,
    *,
    question: str | None = None,
    previous_answer: str | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield streaming events for the AI review of one project snapshot.

    Events: ``meta``, ``delta``, ``done`` or ``error`` (``code``/``message``).
    """

    llm_cfg = dict(getattr(config, "llm", {}) or {})
    ready, reason = llm_ready(llm_cfg)
    if not ready:
        yield {"event": "error", "code": "LLM_NOT_CONFIGURED", "message": reason}
        return
    base_url = str(llm_cfg.get("base_url") or "").rstrip("/")
    model = str(llm_cfg.get("model") or "gpt-4.1-mini")
    messages = build_review_messages(
        snapshot,
        findings,
        summary,
        config,
        question=question,
        previous_answer=previous_answer,
    )
    yield {
        "event": "meta",
        "model": model,
        "base_url": base_url,
        "stream": True,
        "question": bool(question),
    }
    started = time.monotonic()
    chunks: list[str] = []
    try:
        for delta in stream_chat(llm_cfg, messages):
            chunks.append(delta)
            yield {"event": "delta", "text": delta}
    except Exception as exc:  # any transport/model failure becomes one event
        yield {
            "event": "error",
            "code": "LLM_REQUEST_FAILED",
            "message": _friendly_error(exc),
            "partial_text": "".join(chunks),
        }
        return
    yield {
        "event": "done",
        "status": "ok",
        "model": model,
        "text": "".join(chunks),
        "elapsed_s": round(time.monotonic() - started, 3),
    }


def check_model(llm_cfg: dict[str, Any] | None, *, timeout_s: float | None = None) -> dict[str, Any]:
    """Send one tiny chat request to verify the model configuration."""

    cfg = dict(llm_cfg or {})
    ready, reason = llm_ready(cfg)
    base_url = str(cfg.get("base_url") or "").rstrip("/")
    model = str(cfg.get("model") or "")
    if not ready:
        return {
            "ok": False,
            "code": "LLM_NOT_CONFIGURED",
            "model": model,
            "base_url": base_url,
            "error": reason,
        }
    body = {
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        "temperature": 0.0,
        "max_tokens": 8,
        "stream": False,
    }
    request = urllib.request.Request(
        base_url + "/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=_auth_headers(cfg),
        method="POST",
    )
    timeout = float(timeout_s if timeout_s is not None else cfg.get("timeout_s", 60))
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
        reply = _extract_content_choice(payload)
        return {
            "ok": True,
            "model": model,
            "base_url": base_url,
            "latency_s": round(time.monotonic() - started, 3),
            "reply": reply[:80],
        }
    except Exception as exc:
        return {
            "ok": False,
            "code": "LLM_REQUEST_FAILED",
            "model": model,
            "base_url": base_url,
            "latency_s": round(time.monotonic() - started, 3),
            "error": _friendly_error(exc),
        }
