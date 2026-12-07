"""质量检测契约（迭代一 FR-16）：图片 / 视频 / 长图三维质检 + 评分。

设计原则：
- 规则检测 + AI 辅助评价结合，输出质量分数、问题位置、问题类别、修改建议。
- 质量分数不得替代人工验收：低于阈值只标「建议重做」，不自动阻断。
"""

from __future__ import annotations

from enum import Enum

from pydantic import Field

from .protocols import StrictModel


class QualityKind(str, Enum):
    image = "image"
    video = "video"
    long_image = "long_image"


class IssueSeverity(str, Enum):
    none = "none"
    minor = "minor"
    major = "major"
    critical = "critical"


# 各维度的规则检查结果
class QualityIssue(StrictModel):
    category: str  # 问题类别（face/hand/limb/costume/accessory/blur/garbled/background/lighting...）
    location: str | None = None  # 问题位置描述
    severity: IssueSeverity = IssueSeverity.minor
    message: str  # 问题描述
    suggestion: str | None = None  # 修改建议


class QualityReport(StrictModel):
    asset_id: str = Field(alias="assetId")
    kind: QualityKind
    score: float = Field(ge=0, le=1)  # 0~1，越高越好
    issues: list[QualityIssue] = Field(default_factory=list)
    redo_suggested: bool = Field(default=False, alias="redoSuggested")  # 低于阈值标 true，不自动阻断
    threshold: float = Field(default=0.6, ge=0, le=1)
    model_version: str | None = Field(default=None, alias="modelVersion")
    checked_at: str = Field(alias="checkedAt")


# 质检输入：规则级检测需要的字段
class QualityCheckInput(StrictModel):
    asset_id: str = Field(alias="assetId")
    kind: QualityKind
    # 图片/长图：提示词 + 参考（用于乱码/一致性规则判断）
    prompt: str | None = None
    image_url: str | None = Field(default=None, alias="imageUrl")
    # 视频：时长/黑帧标记
    duration_sec: float | None = Field(default=None, alias="durationSec")
    black_frames: bool | None = Field(default=None, alias="blackFrames")
    # 长图：画格顺序/气泡溢出
    panel_count: int | None = Field(default=None, alias="panelCount")
    bubble_overflow: bool | None = Field(default=None, alias="bubbleOverflow")
    panel_order_ok: bool | None = Field(default=None, alias="panelOrderOk")


__all__ = [
    "IssueSeverity",
    "QualityCheckInput",
    "QualityIssue",
    "QualityKind",
    "QualityReport",
]
