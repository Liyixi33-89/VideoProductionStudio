"""局部视觉/妆造适配服务（FR-12.5 延伸）：识别 → 决策 → 执行。

三阶段各自独立可调用：
  1. identify() 发现哪里需要改（当前为结构化输入驱动，视觉模型接入后替换取数）。
  2. decide()   判断改什么、改成什么、改多少（规则引擎，含特征权限与优先级）。
  3. execute()  局部重绘并落计划（复用 InpaintPort / regenerate_panel）。

不改写不可变规格快照；计划落 adaptation_plans 表，按画格版本化。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from ...contracts.adaptation import (
    DIMENSION_TIER,
    RULE_PRIORITY,
    TAG_TIER_OVERRIDE,
    AdaptDirective,
    AdaptObservation,
    AdaptPlan,
    AdaptTarget,
    AdaptationAction,
    AdaptationDimension,
    AdaptationRule,
    ConflictSeverity,
    FeatureTier,
)
from ...db import get_session
from ...models import AdaptationPlan as AdaptationPlanRow
from ...models import SpecVersion
from ..manga.service import regenerate_panel

__all__ = [
    "AdaptationError",
    "adapt_panel",
    "decide",
    "execute",
    "identify",
    "list_adaptations",
]


class AdaptationError(ValueError):
    """适配失败：规格/画格不存在或本体状态非法。"""


_INHERIT_CONSTRAINTS = [
    "保持角色身份特征不变",
    "沿用当前剧情阶段的妆造与状态",
    "保持整体美术风格与色调统一",
]
_BLEND_CONSTRAINTS = [
    "修改区域边缘与相邻区域自然过渡",
    "光影方向、颜色与材质与周围一致",
]
_ACCEPTANCE_CONSTRAINTS = [
    "人物身份可辨识",
    "与前后镜头/画格状态连续",
    "不引入新的生成瑕疵",
]
_MAGNITUDE = {
    ConflictSeverity.none.value: "无",
    ConflictSeverity.minor.value: "轻微",
    ConflictSeverity.major.value: "中等",
    ConflictSeverity.critical.value: "较大",
}
_ACTION_BY_SEVERITY = {
    ConflictSeverity.none.value: AdaptationAction.keep,
    ConflictSeverity.minor.value: AdaptationAction.tweak,
    ConflictSeverity.major.value: AdaptationAction.replace,
    ConflictSeverity.critical.value: AdaptationAction.reconstruct,
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tier_for(dimension: AdaptationDimension, tag: str) -> FeatureTier:
    """二级标签可覆盖维度默认权限（如面部表情属状态特征而非固定脸型）。"""
    return TAG_TIER_OVERRIDE.get((dimension, tag), DIMENSION_TIER[dimension])


def identify(
    panel: dict,
    story_bible: dict,
    observations: list[dict] | None = None,
) -> list[AdaptObservation]:
    """第一步：局部视觉识别。

    当前由调用方提供结构化识别结果（observations）或画格 visualIssues；
    真实视觉模型接入后只需替换本函数的取数来源，输出契约不变。
    """
    payload = observations if observations is not None else panel.get("visualIssues") or []
    return [AdaptObservation.model_validate(item) for item in payload]


def _fixed_protected_regions(story_bible: dict) -> list[str]:
    """固定特征保护区域：脸型/瞳色/标志性特征，来自 StoryBible 角色设定。"""
    regions: list[str] = []
    for char in story_bible.get("characters") or []:
        name = char.get("name", "")
        if not name:
            continue
        regions.extend([
            f"角色「{name}」脸型",
            f"角色「{name}」瞳色",
            f"角色「{name}」标志性特征",
        ])
    return regions


def decide(
    panel: dict,
    story_bible: dict,
    observations: list[AdaptObservation],
    directives: list[AdaptDirective],
) -> AdaptPlan:
    """第二/三/四步：剧情状态判断 + 冲突检测 + 修改策略生成。

    固定特征不允许修改（记录冲突并保持）；其余按严重度映射为
    保持/微调/替换/重构。结果按 7 条规则优先级排序，硬约束在前。
    """
    obs_map = {
        (AdaptationDimension(o.dimension), o.tag): o
        for o in observations
    }
    fixed_regions = _fixed_protected_regions(story_bible)
    targets: list[AdaptTarget] = []
    conflicts: list[str] = []

    for directive in directives:
        dimension = AdaptationDimension(directive.dimension)
        tag = directive.tag
        tier = _tier_for(dimension, tag)
        observation = obs_map.get((dimension, tag))
        current = observation.current if observation else ""
        severity = ConflictSeverity(observation.severity) if observation else ConflictSeverity.minor
        changed = current != directive.desired

        action = _ACTION_BY_SEVERITY[severity.value] if changed else AdaptationAction.keep
        if tier is FeatureTier.fixed and changed:
            # 固定特征严格限制：不因剧情/镜头理由改变身份特征
            conflicts.append(f"固定特征 {dimension.value}/{tag} 不允许修改，已保持原状")
            action = AdaptationAction.keep

        protected = list(fixed_regions)
        for other in observations:
            odim = AdaptationDimension(other.dimension)
            if _tier_for(odim, other.tag) is FeatureTier.fixed and (odim, other.tag) != (dimension, tag):
                protected.append(f"{odim.value}/{other.tag}")

        magnitude = _MAGNITUDE[severity.value] if action is not AdaptationAction.keep else "无"
        rule = AdaptationRule(directive.rule)
        reason = f"；理由：{directive.reason}" if directive.reason else ""
        prompt = (
            f"局部适配[{dimension.value}/{tag}] 权限={tier.value} 动作={action.value} "
            f"幅度={magnitude}：{current} → {directive.desired}{reason}；"
            f"保护区域={','.join(protected)}；"
            f"继承={','.join(_INHERIT_CONSTRAINTS)}；"
            f"融合={','.join(_BLEND_CONSTRAINTS)}；"
            f"验收={','.join(_ACCEPTANCE_CONSTRAINTS)}"
        )
        targets.append(AdaptTarget(
            dimension=dimension,
            tag=tag,
            tier=tier,
            action=action,
            severity=severity,
            rule=rule,
            current=current,
            desired=directive.desired,
            magnitude=magnitude,
            prompt=prompt,
            protected_regions=protected,
            inherit_constraints=list(_INHERIT_CONSTRAINTS),
            blend_constraints=list(_BLEND_CONSTRAINTS),
            acceptance_constraints=list(_ACCEPTANCE_CONSTRAINTS),
        ))

    rule_order = {rule.value: index for index, rule in enumerate(RULE_PRIORITY)}
    tier_order = {tier.value: index for index, tier in enumerate(FeatureTier)}
    targets.sort(key=lambda t: (rule_order.get(t.rule, 99), tier_order.get(t.tier, 99)))

    applied_rules: list[str] = []
    for target in targets:
        if target.rule not in applied_rules:
            applied_rules.append(target.rule)

    return AdaptPlan(
        panel_id=panel.get("id", ""),
        observations=observations,
        directives=directives,
        targets=targets,
        applied_rules=applied_rules,
        priority=[rule.value for rule in RULE_PRIORITY],
        conflicts=conflicts,
        protected_regions=fixed_regions,
    )


async def execute(
    plan: AdaptPlan,
    mask_image_url: str | None = None,
    protocol_id: str | None = None,
) -> dict:
    """第五/六步：局部重绘执行 + 一致性校验记录。

    只对 action != keep 的目标下发局部重绘；全部保持时记 no_change。
    """
    # StrictModel 的 use_enum_values 使 action 为字符串，按值比较
    actionable = [target for target in plan.targets if target.action != AdaptationAction.keep.value]
    spec_id = ":".join(plan.panel_id.split(":")[:3])
    async with get_session() as session:
        max_version = await session.scalar(
            select(AdaptationPlanRow.version)
            .where(AdaptationPlanRow.panel_id == plan.panel_id)
            .order_by(AdaptationPlanRow.version.desc())
            .limit(1)
        )
        version = (max_version or 0) + 1
        plan_payload = plan.model_dump(mode="json", by_alias=True)
        status = "applied" if actionable else "no_change"
        row = AdaptationPlanRow(
            id=f"{plan.panel_id}:adapt:v{version}",
            panel_id=plan.panel_id,
            spec_id=spec_id,
            version=version,
            kind="manga",
            plan_json=plan_payload,
            status=status,
            created_at=_now(),
        )
        session.add(row)
        await session.commit()

    if not actionable:
        return {
            "plan": plan_payload,
            "version": version,
            "status": status,
            "actionCount": 0,
            "regeneration": None,
        }

    prompt = "；".join(target.prompt for target in actionable)
    regeneration = await regenerate_panel(
        plan.panel_id,
        mask_image_url=mask_image_url or f"mask://adaptation/{plan.panel_id}",
        protocol_id=protocol_id,
    )
    return {
        "plan": plan_payload,
        "version": version,
        "status": status,
        "actionCount": len(actionable),
        "regeneration": regeneration,
    }


async def adapt_panel(
    panel_id: str,
    observations: list[dict] | None = None,
    directives: list[dict] | None = None,
    mask_image_url: str | None = None,
    protocol_id: str | None = None,
) -> dict:
    """端到端入口：取规格上下文 → 识别 → 决策 → 执行。"""
    spec_id = ":".join(panel_id.split(":")[:3])
    async with get_session() as session:
        spec = await session.get(SpecVersion, spec_id)
        if spec is None:
            raise AdaptationError(f"spec '{spec_id}' not found")
        story_bible = spec.story_bible_json or {}
        panel: dict | None = None
        for page in (spec.panel_script_json or {}).get("pages", []):
            for candidate in page.get("panels", []):
                if candidate.get("id") == panel_id.split(":")[-1]:
                    panel = candidate
                    break
            if panel is not None:
                break
        if panel is None:
            raise AdaptationError(f"panel '{panel_id}' not found in spec '{spec_id}'")

    found = identify(panel, story_bible, observations)
    # decide 中的 panelId 须为 ORM 行 id（{specId}:{pageId}:{panelId}），
    # 否则 execute/regenerate_panel 找不到画格
    decided = decide(
        {**panel, "id": panel_id},
        story_bible,
        found,
        [AdaptDirective.model_validate(item) for item in directives or []],
    )
    return await execute(decided, mask_image_url=mask_image_url, protocol_id=protocol_id)


async def list_adaptations(panel_id: str) -> list[dict]:
    """按画格列出适配计划历史（版本降序）。"""
    async with get_session() as session:
        rows = (
            await session.execute(
                select(AdaptationPlanRow)
                .where(AdaptationPlanRow.panel_id == panel_id)
                .order_by(AdaptationPlanRow.version.desc())
            )
        ).scalars().all()
        return [{
            "id": row.id,
            "panelId": row.panel_id,
            "specId": row.spec_id,
            "version": row.version,
            "status": row.status,
            "plan": row.plan_json,
            "createdAt": row.created_at,
        } for row in rows]
