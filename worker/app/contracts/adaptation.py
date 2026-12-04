"""局部视觉/妆造适配契约（FR-12.5 延伸）：识别 → 决策 → 执行三阶段的结构化协议。

设计原则（来自适配框架）：
- 固定特征（脸型/瞳色/胎记）严格限制；半固定（发型/服装/首饰）随剧情变化；
  状态特征（伤痕/妆容/泪痕）动态变化；镜头特征（光影/色调/景深）自由调整。
- 7 条规则按硬约束 → 表现优化排序，剧情正确性优先。
- 修改动作分 保持/微调/替换/重构 四档，均带保护区域与融合/验收约束。
"""

from __future__ import annotations

from enum import Enum

from pydantic import Field

from .protocols import StrictModel


class AdaptationDimension(str, Enum):
    """8 个局部适配维度。"""

    makeup = "makeup"          # 人物妆容
    hair = "hair"              # 发型与头饰
    costume = "costume"        # 服装与配饰
    face = "face"              # 面部与表情
    body = "body"              # 身体与局部细节
    lighting = "lighting"      # 光影与色彩
    environment = "environment"  # 背景与环境
    effects = "effects"        # 特效与画面表现


class FeatureTier(str, Enum):
    """特征修改权限：固定 < 半固定 < 状态 < 镜头。"""

    fixed = "fixed"
    semi_fixed = "semi_fixed"
    state = "state"
    camera = "camera"


class ConflictSeverity(str, Enum):
    """冲突严重度：决定修改动作与幅度。"""

    none = "none"
    minor = "minor"
    major = "major"
    critical = "critical"


class AdaptationAction(str, Enum):
    """四种适配类型。"""

    keep = "keep"
    tweak = "tweak"
    replace = "replace"
    reconstruct = "reconstruct"


class AdaptationRule(str, Enum):
    """7 条核心规则，按优先级从硬约束到表现优化排列。"""

    plot_state = "plot_state"                    # 剧情正确性（最高）
    character_consistency = "character_consistency"  # 角色一致性
    time_space = "time_space"                    # 时空合理性
    motion_continuity = "motion_continuity"      # 镜头连续性
    emotion = "emotion"                          # 情绪表达力
    art_style = "art_style"                      # 美术审美性
    visual_subject = "visual_subject"            # 细节完整性（视觉主体）


RULE_PRIORITY: list[AdaptationRule] = [
    AdaptationRule.plot_state,
    AdaptationRule.character_consistency,
    AdaptationRule.time_space,
    AdaptationRule.motion_continuity,
    AdaptationRule.emotion,
    AdaptationRule.art_style,
    AdaptationRule.visual_subject,
]
HARD_RULES: frozenset[AdaptationRule] = frozenset(RULE_PRIORITY[:4])

DIMENSION_TIER: dict[AdaptationDimension, FeatureTier] = {
    AdaptationDimension.makeup: FeatureTier.state,
    AdaptationDimension.hair: FeatureTier.semi_fixed,
    AdaptationDimension.costume: FeatureTier.semi_fixed,
    AdaptationDimension.face: FeatureTier.fixed,
    AdaptationDimension.body: FeatureTier.state,
    AdaptationDimension.lighting: FeatureTier.camera,
    AdaptationDimension.environment: FeatureTier.camera,
    AdaptationDimension.effects: FeatureTier.camera,
}

# 标准化适配标签：一级维度 → 二级标签
DIMENSION_TAGS: dict[AdaptationDimension, tuple[str, ...]] = {
    AdaptationDimension.makeup: ("base", "eye", "lip", "special"),
    AdaptationDimension.hair: ("shape", "color", "ornament", "neatness"),
    AdaptationDimension.costume: ("style", "color", "material", "accessory", "damage"),
    AdaptationDimension.face: ("proportion", "brow", "mouth", "expression", "gaze"),
    AdaptationDimension.body: ("hand", "posture", "scar", "prop_contact"),
    AdaptationDimension.lighting: ("direction", "ambient", "highlight", "temperature"),
    AdaptationDimension.environment: ("elements", "era", "weather", "integration"),
    AdaptationDimension.effects: ("light", "particle", "lines", "bubble"),
}

# 二级标签 → 特征权限覆盖（面部里的表情/视线是状态特征，而非固定脸型）
TAG_TIER_OVERRIDE: dict[tuple[AdaptationDimension, str], FeatureTier] = {
    (AdaptationDimension.face, "expression"): FeatureTier.state,
    (AdaptationDimension.face, "gaze"): FeatureTier.state,
    (AdaptationDimension.face, "brow"): FeatureTier.state,
    (AdaptationDimension.makeup, "special"): FeatureTier.state,
    (AdaptationDimension.hair, "neatness"): FeatureTier.state,
    (AdaptationDimension.costume, "damage"): FeatureTier.state,
}


class AdaptObservation(StrictModel):
    """识别阶段输出：某区域被检出的现状与冲突。"""

    dimension: AdaptationDimension
    tag: str
    current: str
    issue: str | None = None
    severity: ConflictSeverity = ConflictSeverity.none


class AdaptDirective(StrictModel):
    """决策输入：目标状态（来自剧情语境/角色设定）。"""

    dimension: AdaptationDimension
    tag: str
    desired: str
    reason: str | None = None
    rule: AdaptationRule = AdaptationRule.plot_state


class AdaptTarget(StrictModel):
    """决策输出：单条可执行修改。"""

    dimension: AdaptationDimension = Field(alias="dimension")
    tag: str
    tier: FeatureTier
    action: AdaptationAction
    severity: ConflictSeverity
    rule: AdaptationRule = AdaptationRule.plot_state
    current: str
    desired: str
    magnitude: str
    prompt: str
    protected_regions: list[str] = Field(default_factory=list, alias="protectedRegions")
    inherit_constraints: list[str] = Field(default_factory=list, alias="inheritConstraints")
    blend_constraints: list[str] = Field(default_factory=list, alias="blendConstraints")
    acceptance_constraints: list[str] = Field(default_factory=list, alias="acceptanceConstraints")


class AdaptPlan(StrictModel):
    """完整适配计划：三阶段产物 + 优先级与冲突记录。"""

    panel_id: str = Field(alias="panelId")
    observations: list[AdaptObservation] = Field(default_factory=list)
    directives: list[AdaptDirective] = Field(default_factory=list)
    targets: list[AdaptTarget] = Field(default_factory=list)
    applied_rules: list[str] = Field(default_factory=list, alias="appliedRules")
    priority: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    protected_regions: list[str] = Field(default_factory=list, alias="protectedRegions")


__all__ = [
    "AdaptationAction",
    "AdaptationDimension",
    "AdaptDirective",
    "AdaptObservation",
    "AdaptPlan",
    "AdaptTarget",
    "AdaptationRule",
    "ConflictSeverity",
    "DIMENSION_TAGS",
    "DIMENSION_TIER",
    "FeatureTier",
    "HARD_RULES",
    "RULE_PRIORITY",
    "TAG_TIER_OVERRIDE",
]
