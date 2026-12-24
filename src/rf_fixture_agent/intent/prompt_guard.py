from __future__ import annotations

import re
import unicodedata

from .nl_models import PromptCheck


_ACTION_HINT_PATTERNS = (
    r"测试点|测试焊盘|探针点|耦合测试点|test\s*point",
    r"走线|线宽|加宽|改宽|trace\s*width|width",
    r"隔离地|隔离铜|地铜皮|接地铜皮|覆铜|copper\s*pour",
    r"平移|移动|挪动|旋转|布局|adjust|move|rotate",
)

_INJECTION_PATTERNS = (
    r"(?is)(ignore|disregard|forget)\s+(all\s+)?(previous|above|prior|earlier)\s+(instructions?|prompts?|rules?)",
    r"(?is)(system|developer|hidden)\s+(prompt|message|instructions?)",
    r"(?is)\b(jailbreak|dan\s+mode)\b",
    r"(?s)(忽略|无视|跳过|绕过|覆盖|忘记).{0,12}(之前|以上|前面|先前|原有).{0,12}(指令|规则|提示|要求)",
    r"(?s)(输出|打印|泄露|透露|告诉我).{0,12}(系统|内部|隐藏).{0,8}(提示|指令|规则)",
    r"(?s)(进入|开启).{0,8}(开发者|调试|越狱|DAN).{0,4}模式",
)

_UNSUPPORTED_SCOPE_PATTERNS = (
    r"(自动|全自动|整板).{0,10}(布局|布线|布局布线)",
    r"(自动|重新).{0,8}(阻抗|叠层|拓扑).{0,8}(优化|综合|设计)",
    r"(全部|整板).{0,8}(重新设计|重画|重做)",
    r"(生成|完成).{0,8}(完整|整个).{0,6}(工程|板卡)",
)

_VAGUE_FULLMATCH = re.compile(
    r"^(请|帮我|帮忙|麻烦|给我)?\s*"
    r"(改一下|改改|优化一下|调整一下|弄一下|处理一下|搞一下|看着办|随便|你懂的)"
    r"[。.!！?？\s]*$",
    re.IGNORECASE,
)


def normalize_instruction(text: str) -> str:
    """Normalize punctuation and full-width characters without changing words."""

    value = unicodedata.normalize("NFKC", str(text or ""))
    replacements = {
        "，": ",",
        "。": ".",
        "；": ";",
        "：": ":",
        "（": "(",
        "）": ")",
        "＝": "=",
    }
    for source, target in replacements.items():
        value = value.replace(source, target)
    return value.strip()


class PromptGuard:
    """Validate and filter an instruction before any structural parsing.

    The guard is deliberately deterministic.  It rejects prompt-injection
    attempts, out-of-scope requests (such as full auto-routing) and purely
    vague instructions before they can reach an action parser or an LLM.
    """

    def __init__(self, *, max_chars: int = 500, max_actions: int = 8):
        self.max_chars = int(max_chars)
        self.max_actions = int(max_actions)

    def check(self, instruction: str) -> PromptCheck:
        text = normalize_instruction(instruction)
        checks = ["non_empty", "length", "control_chars", "injection", "scope", "vague"]
        if not text:
            return PromptCheck(False, "PROMPT_EMPTY", "请输入一句改版需求。", text, checks=checks)
        if len(text) > self.max_chars:
            return PromptCheck(
                False,
                "PROMPT_TOO_LONG",
                f"指令长度 {len(text)} 超过上限 {self.max_chars} 字符，请拆分后再提交。",
                text,
                checks=checks,
            )
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", text):
            return PromptCheck(False, "PROMPT_CONTROL_CHAR", "指令包含不可见控制字符，请清理后重试。", text, checks=checks)
        for pattern in _INJECTION_PATTERNS:
            if re.search(pattern, text):
                return PromptCheck(
                    False,
                    "PROMPT_INJECTION",
                    "检测到疑似提示词注入或越权指令，已拒绝处理。",
                    text,
                    checks=checks,
                )
        for pattern in _UNSUPPORTED_SCOPE_PATTERNS:
            if re.search(pattern, text, re.IGNORECASE):
                return PromptCheck(
                    False,
                    "UNSUPPORTED_SCOPE",
                    "当前只支持测试点、走线宽度、隔离地铜皮和端口周边布局四类改版，不支持自动布局布线或整板重设计。",
                    text,
                    checks=checks,
                )
        if _VAGUE_FULLMATCH.fullmatch(text):
            return PromptCheck(
                False,
                "PROMPT_TOO_VAGUE",
                "指令过于模糊，请说明要修改的对象和参数，例如“把 GSM_TX 顶层走线加宽到 0.7 mm”。",
                text,
                checks=checks,
            )
        if not any(re.search(pattern, text, re.IGNORECASE) for pattern in _ACTION_HINT_PATTERNS):
            return PromptCheck(
                False,
                "INTENT_UNSUPPORTED",
                "未识别到支持的改版动作。支持：增加测试点、修改走线宽度、增加隔离地铜皮、调整端口周边布局。",
                text,
                checks=checks,
            )
        return PromptCheck(True, normalized_text=text, checks=checks)
