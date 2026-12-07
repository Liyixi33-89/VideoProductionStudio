"""质量检测服务（迭代一 FR-16）：图片 / 视频 / 长图三维规则级质检 + 评分。

规则级检测（当前实现）：
- 图片：提示词中的乱码信号、模糊、多余肢体、手部异常（基于提示词/元数据启发式）。
- 视频：黑帧、时长异常。
- 长图：画格顺序、气泡溢出、空白。

评分 = 1 - 扣分项权重；低于阈值标 redo_suggested（不自动阻断，仍由人工在逐镜/逐格确认处决定）。
真实 AI 辅助评价待视觉模型接入后替换 evaluate 来源，契约与链路不变。
"""

from __future__ import annotations

from datetime import datetime, timezone

from ...contracts.quality import (
    IssueSeverity,
    QualityCheckInput,
    QualityIssue,
    QualityKind,
    QualityReport,
)

# 各类别扣分权重（用于规则级评分）
_CATEGORY_WEIGHT = {
    "face": 0.25,          # 人物身份/面部结构
    "hand": 0.2,           # 手部异常
    "limb": 0.2,           # 多余肢体
    "costume": 0.15,       # 服装错误
    "accessory": 0.1,      # 配饰错误
    "blur": 0.2,           # 画面模糊
    "garbled": 0.3,        # 文字乱码（长图/动漫最严重）
    "background": 0.1,     # 背景异常
    "lighting": 0.1,       # 光影不协调
    "black_frame": 0.35,   # 视频黑帧
    "duration": 0.15,      # 时长异常
    "panel_order": 0.3,    # 画格顺序错误
    "bubble_overflow": 0.25,  # 气泡溢出
    "blank": 0.15,         # 空白
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# 乱码/异常信号关键词（规则级启发式）
_GARBLED_HINTS = ("乱码", "错字", "garbled", "mojibake")
_BLUR_HINTS = ("模糊", "blurry", "out of focus", "低清")
_EXTRA_LIMB_HINTS = ("多余肢体", "三只手", "extra limb", "extra arm", "six fingers", "多指")
_HAND_HINTS = ("手部异常", "hand anomaly", "bad hands", "手指错")


def check_quality(payload: QualityCheckInput) -> QualityReport:
    """规则级质检入口：按 kind 分派到图片/视频/长图检测。"""
    issues: list[QualityIssue] = []

    if payload.kind == QualityKind.image:
        issues = _check_image(payload)
    elif payload.kind == QualityKind.video:
        issues = _check_video(payload)
    elif payload.kind == QualityKind.long_image:
        issues = _check_long_image(payload)

    score = _score(issues)
    has_critical = any(i.severity == IssueSeverity.critical for i in issues)
    return QualityReport(
        assetId=payload.asset_id,
        kind=payload.kind,
        score=round(score, 4),
        issues=issues,
        # 低于阈值 或 存在 critical 级问题 → 建议重做（不自动阻断，仍由人工确认）
        redoSuggested=score < 0.6 or has_critical,
        threshold=0.6,
        modelVersion="rules-v1",
        checkedAt=_now(),
    )


def _check_image(p: QualityCheckInput) -> list[QualityIssue]:
    issues: list[QualityIssue] = []
    prompt = (p.prompt or "").lower()

    def has(*hints: str) -> bool:
        return any(h in prompt for h in hints)

    if has(*_GARBLED_HINTS):
        issues.append(_issue("garbled", IssueSeverity.critical, "画面存在文字乱码", "重新生成或局部重绘文字区"))
    if has(*_BLUR_HINTS):
        issues.append(_issue("blur", IssueSeverity.major, "画面模糊/失焦", "提高分辨率或重新生成"))
    if has(*_EXTRA_LIMB_HINTS):
        issues.append(_issue("limb", IssueSeverity.critical, "疑似多余肢体", "局部重绘删除多余肢体"))
    if has(*_HAND_HINTS):
        issues.append(_issue("hand", IssueSeverity.major, "手部异常", "局部重绘修复手部"))
    return issues


def _check_video(p: QualityCheckInput) -> list[QualityIssue]:
    issues: list[QualityIssue] = []
    if p.black_frames:
        issues.append(_issue("black_frame", IssueSeverity.critical, "视频存在黑帧", "重新生成或裁剪黑帧片段"))
    if p.duration_sec is not None and p.duration_sec <= 0.1:
        issues.append(_issue("duration", IssueSeverity.major, "视频时长异常（过短）", "检查生成参数"))
    return issues


def _check_long_image(p: QualityCheckInput) -> list[QualityIssue]:
    issues: list[QualityIssue] = []
    if p.panel_order_ok is False:
        issues.append(_issue("panel_order", IssueSeverity.critical, "画格顺序错误", "重新排序画格"))
    if p.bubble_overflow:
        issues.append(_issue("bubble_overflow", IssueSeverity.major, "对白气泡溢出/遮挡主体", "调整气泡位置或缩小字号"))
    if p.panel_count is not None and p.panel_count == 0:
        issues.append(_issue("blank", IssueSeverity.major, "长图为空（无画格）", "检查画格生成结果"))
    return issues


def _issue(category: str, severity: IssueSeverity, message: str, suggestion: str | None) -> QualityIssue:
    return QualityIssue(category=category, severity=severity, message=message, suggestion=suggestion)


def _score(issues: list[QualityIssue]) -> float:
    """评分 = 1 - Σ 扣分（按严重度放大），下限 0。"""
    severity_factor = {
        IssueSeverity.none: 0.0,
        IssueSeverity.minor: 0.6,
        IssueSeverity.major: 0.8,
        IssueSeverity.critical: 1.0,
    }
    deduction = 0.0
    for issue in issues:
        weight = _CATEGORY_WEIGHT.get(issue.category, 0.1)
        deduction += weight * severity_factor[issue.severity]
    return max(0.0, 1.0 - deduction)
