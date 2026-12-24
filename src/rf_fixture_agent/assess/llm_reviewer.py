from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any


DISCLAIMER = "本评估为辅助参考，不等同 SI/PI 仿真。"


def review(
    findings: list[dict[str, Any]],
    summary: dict[str, Any],
    config: Any,
) -> dict[str, Any] | None:
    """Optionally ask an OpenAI-compatible model to explain rule findings.

    The reviewer may only rephrase/sort existing findings.  Its output is
    schema-checked and unknown rule/primitive IDs are discarded.  A failure
    never blocks the deterministic report.
    """

    llm_cfg = dict(config.llm or {})
    if not llm_cfg.get("enabled"):
        return None
    api_key = os.environ.get(str(llm_cfg.get("api_key_env", "OPENAI_API_KEY")), "")
    if not api_key:
        return {"enabled": False, "error": "缺少 API Key，已跳过 LLM 增强", "disclaimer": DISCLAIMER}
    schema_payload = {
        "findings": findings,
        "summary": summary,
        "allowed_rule_ids": sorted({str(item.get("rule_id")) for item in findings}),
        "disclaimer": DISCLAIMER,
    }
    prompt = (
        "你是射频测试工装板的辅助评审器。仅根据给定的规则命中结果，用中文解释风险排序和建议。"
        "不得生成新坐标、新图元、新网络；不得改变风险等级。返回严格 JSON："
        '{"advisories":[{"rule_id":"...","explanation":"...","priority":"..."}],'
        '"unverified_hypotheses":["..."]}。' + json.dumps(schema_payload, ensure_ascii=False)
    )
    body = {
        "model": llm_cfg.get("model", "gpt-4.1-mini"),
        "messages": [
            {"role": "system", "content": "只输出 JSON，不要 Markdown。"},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.0,
    }
    request = urllib.request.Request(
        str(llm_cfg.get("base_url", "https://api.openai.com/v1")).rstrip("/") + "/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=float(llm_cfg.get("timeout_s", 60))) as response:
            data = json.loads(response.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        allowed = set(schema_payload["allowed_rule_ids"])
        advisories = [
            item
            for item in parsed.get("advisories", [])
            if isinstance(item, dict) and str(item.get("rule_id")) in allowed
        ]
        return {
            "enabled": True,
            "advisories": advisories,
            "unverified_hypotheses": parsed.get("unverified_hypotheses", [])[: int(llm_cfg.get("max_extra_hypotheses", 3))],
            "disclaimer": DISCLAIMER,
        }
    except (urllib.error.URLError, KeyError, ValueError, json.JSONDecodeError) as exc:
        return {"enabled": True, "error": f"LLM 增强失败，已回退规则引擎: {exc}", "disclaimer": DISCLAIMER}
