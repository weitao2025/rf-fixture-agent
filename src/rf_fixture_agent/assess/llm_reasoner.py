from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from ..domain.models import DesignSnapshot, RiskFinding
from .cost import default_cost_assessment
from .ai_stream import is_local_endpoint
from .geometry_digest import (
    build_geometry_digest,
    build_primitive_index,
    evidence_for_primitives,
)


def _request_headers(api_key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


DISCLAIMER = "本评估为辅助参考，不等同 SI/PI 仿真。"

CATEGORY_ALIASES = {
    # Friendly categories requested by the RF fixture workflow.
    "rf_power_parallel": "rf_power_parallel_coupling",
    "rf_power_parallel_coupling": "rf_power_parallel_coupling",
    "rf_port_ground": "rf_port_ground_continuity",
    "rf_port_ground_continuity": "rf_port_ground_continuity",
    "test_point_clearance": "test_point_clearance",
    "high_current_near_rf": "rf_high_current_crosstalk",
    "rf_high_current_crosstalk": "rf_high_current_crosstalk",
    # Existing RF rules remain valid categories for geometry advisory review.
    "harmonic_coupling": "harmonic_coupling",
    "ground_return_continuity": "ground_return_continuity",
    "test_port_isolation": "test_port_isolation",
    "probe_interference": "probe_interference",
}

SEVERITY_SCORES = {
    "INFO": 10.0,
    "LOW": 30.0,
    "MEDIUM": 50.0,
    "HIGH": 70.0,
    "CRITICAL": 90.0,
}
VALID_SEVERITIES = set(SEVERITY_SCORES)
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


def _normalize_category(value: Any) -> str | None:
    key = str(value or "").strip().lower()
    return CATEGORY_ALIASES.get(key)


def _risk_from_item(
    item: dict[str, Any],
    primitive_index: dict[str, dict[str, Any]],
    *,
    model_name: str,
) -> RiskFinding | None:
    category_raw = str(item.get("category") or "").strip()
    rule_id = _normalize_category(category_raw)
    if not rule_id:
        return None
    severity = str(item.get("severity") or "").strip().upper()
    if severity not in VALID_SEVERITIES:
        return None
    confidence = str(item.get("confidence") or "B").strip().upper()
    if confidence not in VALID_CONFIDENCES:
        confidence = "C"
    explanation = str(item.get("explanation") or item.get("reason") or "").strip()
    recommendation = str(item.get("recommendation") or "").strip()
    if not explanation or not recommendation:
        return None
    raw_ids = item.get("primitive_ids") or item.get("primitiveIds") or []
    if not isinstance(raw_ids, list):
        return None
    valid_ids, coordinates, nets, layers = evidence_for_primitives(
        [str(value) for value in raw_ids],
        primitive_index,
    )
    if not valid_ids:
        return None
    return RiskFinding(
        rule_id=rule_id,
        severity=severity,
        score=SEVERITY_SCORES[severity],
        coordinates=coordinates[:4],
        primitive_ids=valid_ids,
        nets=nets,
        layer_ids=layers,
        metrics={
            "source": "llm_geometry_reasoning",
            "llm_category": category_raw,
            "llm_model": model_name,
            "llm_confidence": confidence,
        },
        reason=explanation,
        recommendation=recommendation,
        confidence=confidence,
        basis_label="【AI推理】",
        uncertainty=(
            f"LLM（{model_name}）基于几何摘要的启发式推理，置信度 {confidence}；"
            "未进行电磁场求解，结论需工程师复核。"
        ),
        cost_assessment=default_cost_assessment("llm_geometry_reasoning"),
    )


def reason_about_geometry(
    snapshot: DesignSnapshot,
    findings: list[dict[str, Any]],
    summary: dict[str, Any],
    config: Any,
) -> dict[str, Any] | None:
    """Ask an OpenAI-compatible model to reason over real EDA geometry.

    The deterministic rule engine remains the primary assessment path.  The
    LLM is allowed to cite only primitive IDs that exist in the real snapshot;
    unknown IDs are discarded and all coordinates are resolved from the local
    primitive index rather than trusted from model output.
    """

    llm_cfg = dict(getattr(config, "llm", {}) or {})
    if not llm_cfg.get("enabled"):
        return None
    api_key = os.environ.get(str(llm_cfg.get("api_key_env", "OPENAI_API_KEY")), "").strip()
    if not api_key and not is_local_endpoint(llm_cfg.get("base_url")):
        return {
            "enabled": False,
            "engine": "llm_geometry_reasoning",
            "risks": [],
            "notes": [],
            "error": "缺少 API Key，已跳过 LLM 几何推理",
            "disclaimer": DISCLAIMER,
        }

    digest = build_geometry_digest(snapshot, findings, summary, config)
    primitive_index = build_primitive_index(snapshot)
    allowed_categories = sorted(CATEGORY_ALIASES)
    prompt = (
        "你是射频测试工装板的辅助风险评估器。"
        "下面是从嘉立创 EDA CLI 对真实 .eprj3 工程读取后生成的几何摘要。"
        "请重点检查：①射频走线与电源走线的平行距离；②射频端口附近地铜连续性；"
        "③测试点周围避让；④大电流走线靠近射频线的风险；"
        "同时可复核谐波耦合、地回流、端口隔离和探针干扰。"
        "固定规则引擎 findings 是主评估，不得修改、覆盖或删除。"
        "只能引用几何摘要中真实存在的 primitive ID，禁止编造 ID、网络或坐标；"
        "坐标将由程序从图元 ID 反查，不接受模型自报坐标。"
        "返回严格 JSON，不要 Markdown："
        '{"risks":[{"category":"...","severity":"INFO|LOW|MEDIUM|HIGH|CRITICAL",'
        '"confidence":"A|B|C","explanation":"中文解释","recommendation":"中文工程建议",'
        '"primitive_ids":["真实ID"]}],"notes":["不确定项或待人工复核项"]}。'
        f"允许的 category：{json.dumps(allowed_categories, ensure_ascii=False)}。"
        "几何摘要："
        + json.dumps(digest, ensure_ascii=False, separators=(",", ":"))
    )
    body = {
        "model": llm_cfg.get("model", "gpt-4.1-mini"),
        "messages": [
            {"role": "system", "content": "只输出严格 JSON，不要 Markdown。"},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.0,
    }
    request = urllib.request.Request(
        str(llm_cfg.get("base_url", "https://api.openai.com/v1")).rstrip("/") + "/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=_request_headers(api_key),
        method="POST",
    )
    model_name = str(llm_cfg.get("model", "gpt-4.1-mini"))
    try:
        with urllib.request.urlopen(request, timeout=float(llm_cfg.get("timeout_s", 60))) as response:
            data = json.loads(response.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
        parsed = _parse_model_json(content)
        raw_risks = parsed.get("risks") or []
        if not isinstance(raw_risks, list):
            raise ValueError("LLM risks 字段不是数组")
        risks: list[dict[str, Any]] = []
        for item in raw_risks:
            if len(risks) >= int(llm_cfg.get("max_geometry_risks", 12)):
                break
            if not isinstance(item, dict):
                continue
            risk = _risk_from_item(item, primitive_index, model_name=model_name)
            if risk is not None:
                payload = risk.to_dict()
                payload["explanation"] = risk.reason
                payload["source"] = "llm_geometry_reasoning"
                risks.append(payload)
        notes = parsed.get("notes") or []
        if not isinstance(notes, list):
            notes = []
        return {
            "enabled": True,
            "engine": "llm_geometry_reasoning",
            "model": model_name,
            "risks": risks,
            "notes": [str(note) for note in notes[: int(llm_cfg.get("max_extra_hypotheses", 3))]],
            "geometry_digest": {
                "counts": digest["counts"],
                "truncated": digest["truncated"],
            },
            "disclaimer": DISCLAIMER,
        }
    except (urllib.error.URLError, KeyError, ValueError, json.JSONDecodeError, TypeError) as exc:
        return {
            "enabled": True,
            "engine": "llm_geometry_reasoning",
            "model": model_name,
            "risks": [],
            "notes": [],
            "error": f"LLM 几何推理失败，已回退固定规则引擎: {exc}",
            "disclaimer": DISCLAIMER,
        }
    except Exception as exc:  # Defensive fallback: advisory must never block the report.
        return {
            "enabled": True,
            "engine": "llm_geometry_reasoning",
            "model": model_name,
            "risks": [],
            "notes": [],
            "error": f"LLM 几何推理失败，已回退固定规则引擎: {type(exc).__name__}: {exc}",
            "disclaimer": DISCLAIMER,
        }
