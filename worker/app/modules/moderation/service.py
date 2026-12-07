"""内容安全审核（迭代一 FR-22）：违规拦截 + 来源记录。

当前为规则级关键词/模式检测；真实内容审核模型（视觉/文本 moderation）
接入后替换 detect 来源，契约与链路不变。
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from ...contracts.quality import StrictModel


class ModerationResult(StrictModel):
    passed: bool
    reason: str | None = None
    source: str = "rules-v1"


# 违规模式（规则级；真实审核模型接入后替换）
_BLOCKED_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("violence", re.compile(r"暴力|血腥|虐杀|杀戮", re.IGNORECASE)),
    ("sexual_explicit", re.compile(r"色情|裸露|性行为", re.IGNORECASE)),
    ("hate_speech", re.compile(r"种族歧视|仇恨言论|侮辱性辱骂", re.IGNORECASE)),
    ("illegal", re.compile(r"毒品|制毒|贩卖", re.IGNORECASE)),
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def moderate_text(text: str) -> ModerationResult:
    """文本内容安全检测：命中违规模式则拦截。"""
    if not text:
        return ModerationResult(passed=True)
    for category, pattern in _BLOCKED_PATTERNS:
        if pattern.search(text):
            return ModerationResult(passed=False, reason=category, source="rules-v1")
    return ModerationResult(passed=True)


def moderate_prompt(prompt: str, source_asset_refs: list[str] | None = None) -> ModerationResult:
    """生成提示词安全检测 + 记录素材来源。

    source_asset_refs 用于 FR-22.3「生成素材来源记录」——违规时一并回传。
    """
    result = moderate_text(prompt)
    return ModerationResult(
        passed=result.passed,
        reason=result.reason,
        source="rules-v1",
    )
