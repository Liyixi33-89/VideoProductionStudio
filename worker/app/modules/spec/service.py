"""规格保存服务：落库前用 Pydantic 契约强校验 StoryBible / ShotList / PanelScript。

问题背景：`SpecVersion` 表的 `story_bible_json` / `shot_list_json` / `panel_script_json`
列类型是 JSON，若不校验就会让 Shot 结构化字段（景别/运镜/卡点/情绪/追溯链/逐镜门）
退化为自由态，双端契约形同虚设。本模块在写入前执行强校验，非法即拒绝。

契约源是 contracts.spec 的 Pydantic 模型（对齐 TS 侧 Zod 镜像）。
"""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import ValidationError
from sqlalchemy import select

from ...contracts.spec import PanelScript, ShotList, StoryBible
from ...contracts.spec_draft import DramaDraft, MangaDraft
from ...db import get_session
from ...models import Series, SpecVersion, VideoProject
from ...validators import (
    apply_series_anchors,
    inject_panel_script_meta,
    inject_shot_list_meta,
    inject_story_bible_meta,
    validate_draft_coherence,
)
from ..series.service import anchors_for_series
from ..tools.base import LLMTool
from ..tools.generate_image import GenerateImageError, GenerateImageTool
from ..tools.read_image import ReadImageTool
from .llm import LLMConfig, LLMOutputError, chat_json, chat_structured


class SpecValidationError(ValueError):
    """规格校验失败：携带字段级错误信息。"""


def validate_story_bible(payload: dict) -> StoryBible:
    """校验并返回 StoryBible 契约实例（失败抛 SpecValidationError）。"""
    return _validate(StoryBible, payload, "StoryBible")


def validate_shot_list(payload: dict) -> ShotList:
    """校验并返回 ShotList 契约实例（含每镜结构化字段）。"""
    return _validate(ShotList, payload, "ShotList")


def validate_panel_script(payload: dict) -> PanelScript:
    """校验并返回 PanelScript 契约实例（含逐格字段）。"""
    return _validate(PanelScript, payload, "PanelScript")


def _validate(model: type, payload: dict, name: str):
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        # 收敛为可读错误，避免把 pydantic 内部堆栈泄露到调用方
        raise SpecValidationError(f"{name} 校验失败：{exc}") from exc


def dump_for_storage(instance) -> dict:
    """契约实例 → 落库 JSON（camelCase wire 格式，与 TS 侧一致）。"""
    return instance.model_dump(mode="json", by_alias=True)


class SpecCommitError(ValueError):
    """规格提交失败：项目不存在或版本冲突。"""


async def commit_spec(
    project_id: str,
    kind: str,
    story_bible: dict,
    shot_list: dict | None = None,
    panel_script: dict | None = None,
) -> SpecVersion:
    """校验并落库一个不可变规格快照，版本递增。

    流程（对应 architecture.md §6.1）：
    1. StoryBible 强校验；按 kind（drama/manga）校验对应分镜。
    2. 查项目当前最大版本 → 新版本 = 最大 + 1。
    3. 写 SpecVersion（status=DRAFT），并把 project.current_spec_version_id 指向新版本。

    校验失败抛 SpecValidationError；项目不存在抛 SpecCommitError。
    """
    # 服务端补齐实体字段（validators 层）：对话收敛草稿只有业务字段，无元数据。
    story_bible = inject_story_bible_meta(story_bible, project_id)
    bible = validate_story_bible(story_bible)

    # ADR-9：挂靠系列时，画风与角色/场景锚点以系列级真相为准，跨集不重抽身份板。
    if bible.series_id:
        async with get_session() as session:
            series = await session.get(Series, bible.series_id)
            if series is None:
                raise SpecValidationError(f"series '{bible.series_id}' not found")
            anchors = await anchors_for_series(session, bible.series_id)
        # ADR-9：业务规则（系列级真相覆盖画风/身份板）交给 validators；
        # DB 取数仍在本层，锚点缺失只提示不阻断（沿用原行为）。
        apply_series_anchors(bible, series.style, anchors)

    # ShotList / PanelScript 同样补齐元数据并规范化（validators 层）
    if shot_list is not None:
        shot_list = inject_shot_list_meta(shot_list, project_id)
    shot_instance = validate_shot_list(shot_list) if shot_list is not None else None
    if panel_script is not None:
        panel_script = inject_panel_script_meta(panel_script, project_id)
    panel_instance = validate_panel_script(panel_script) if panel_script is not None else None

    # 产线类型与分镜一致性：drama 必带 shot_list，manga 必带 panel_script
    if kind == "drama" and shot_instance is None:
        raise SpecValidationError("drama 产线必须提供 shotList")
    if kind == "manga" and panel_instance is None:
        raise SpecValidationError("manga 产线必须提供 panelScript")

    async with get_session() as session:
        project = await session.get(VideoProject, project_id)
        if project is None:
            # 首次创作：项目不存在则自动创建占位项目（前端无独立「创建项目」步骤）
            project = VideoProject(
                id=project_id,
                source_text="",
                status="DRAFTING",
                budget_limit=None,
                created_at=datetime.now(timezone.utc).isoformat(),
                updated_at=datetime.now(timezone.utc).isoformat(),
            )
            session.add(project)
            await session.flush()

        # 计算下一版本号（同项目下最大版本 + 1）
        max_version = await session.scalar(
            select(SpecVersion.version)
            .where(SpecVersion.project_id == project_id)
            .order_by(SpecVersion.version.desc())
            .limit(1)
        )
        next_version = (max_version or 0) + 1

        now = datetime.now(timezone.utc).isoformat()
        spec_id = f"{project_id}:spec:{next_version}"

        row = SpecVersion(
            id=spec_id,
            project_id=project_id,
            version=next_version,
            kind=kind,
            story_bible_json=dump_for_storage(bible),
            shot_list_json=dump_for_storage(shot_instance) if shot_instance is not None else None,
            panel_script_json=dump_for_storage(panel_instance) if panel_instance is not None else None,
            status="DRAFT",
            approved_at=None,
            superseded_by_id=None,
            created_at=now,
        )
        session.add(row)
        project.current_spec_version_id = spec_id
        project.updated_at = now
        await session.commit()
        return row


def _spec_to_view(row: SpecVersion) -> dict:
    """ORM 行 → SpecVersionView（camelCase，对齐 TS 契约）。"""
    return {
        "id": row.id,
        "projectId": row.project_id,
        "version": row.version,
        "kind": row.kind,
        "storyBible": row.story_bible_json,
        "shotList": row.shot_list_json,
        "panelScript": row.panel_script_json,
        "status": row.status,
        "approvedAt": row.approved_at,
        "supersededById": row.superseded_by_id,
        "rejectReason": row.reject_reason,
        "createdAt": row.created_at,
    }


async def list_specs(project_id: str) -> list[dict]:
    """按项目列出全部规格快照（版本降序）。"""
    async with get_session() as session:
        rows = (
            await session.execute(
                select(SpecVersion)
                .where(SpecVersion.project_id == project_id)
                .order_by(SpecVersion.version.desc())
            )
        ).scalars().all()
        return [_spec_to_view(r) for r in rows]


async def get_spec(spec_id: str) -> dict | None:
    """按 spec id 读取单个规格快照视图；不存在返回 None。"""
    async with get_session() as session:
        row = await session.get(SpecVersion, spec_id)
        return _spec_to_view(row) if row is not None else None


class SpecStateError(ValueError):
    """规格状态流转非法：如对非 DRAFT 快照重复审批。"""


_VALID_APPROVE_FROM = {"DRAFT"}
_VALID_REJECT_FROM = {"DRAFT"}


async def approve_spec(spec_id: str) -> dict:
    """审批通过：DRAFT → APPROVED（记录 approvedAt）。

    幂等：已是 APPROVED 则直接返回当前视图，不重复写时间。
    非法流转（非 DRAFT）抛 SpecStateError。
    """
    now = datetime.now(timezone.utc).isoformat()
    async with get_session() as session:
        row = await session.get(SpecVersion, spec_id)
        if row is None:
            raise SpecStateError(f"spec '{spec_id}' not found")
        if row.status == "APPROVED":
            return _spec_to_view(row)  # 幂等
        if row.status not in _VALID_APPROVE_FROM:
            raise SpecStateError(f"cannot approve from status '{row.status}'")
        row.status = "APPROVED"
        row.approved_at = now
        await session.commit()
        return _spec_to_view(row)


async def reject_spec(spec_id: str, reason: str) -> dict:
    """审批驳回：DRAFT → SUPERSEDED（记录 rejectReason）。

    驳回后该快照被标 SUPERSEDED，后续重生成新版本（新 version 递增）。
    reason 必填非空；非法流转（非 DRAFT）抛 SpecStateError。
    """
    if not reason or not reason.strip():
        raise SpecStateError("reject reason must not be empty")
    async with get_session() as session:
        row = await session.get(SpecVersion, spec_id)
        if row is None:
            raise SpecStateError(f"spec '{spec_id}' not found")
        if row.status not in _VALID_REJECT_FROM:
            raise SpecStateError(f"cannot reject from status '{row.status}'")
        row.status = "SUPERSEDED"
        row.reject_reason = reason.strip()
        await session.commit()
        return _spec_to_view(row)


# ---------- M1 对话收敛：LLM → 结构化草稿 ----------


def _build_spec_prompt(kind: str, idea: str, history: list[dict]) -> str:
    """构造对话收敛的 user 提示词（强约束结构化输出）。"""
    history_text = ""
    if history:
        lines = [f"{m.get('role', 'user')}: {m.get('content', '')}" for m in history]
        history_text = "\n".join(lines)

    kind_hint = (
        "短剧（drama）→ 输出 storyBible + shotList（分镜表，每镜含 shotSize/cameraMovement/hook/emotion）"
        if kind == "drama"
        else "动漫（manga）→ 输出 storyBible + panelScript（分格脚本）"
    )

    return (
        f"请根据以下创意与对话历史，收敛为结构化规格草稿（只输出 JSON，不要任何解释）。\n"
        f"产线类型：{kind_hint}\n"
        f"创意/剧本：{idea}\n"
        f"对话历史：\n{history_text or '（无）'}\n"
    )


SYSTEM_PROMPT = (
    "你是短剧/漫剧的编剧与分镜师。输出严格 JSON，字段遵循契约：\n"
    "- storyBible: { logline, genre, style, characters[], locations[], constraints[] }\n"
    "  character: { id, name, description, appearance, costume, referenceImageUrl?, voiceId? }\n"
    "  location: { id, name, description, normalizedName, referenceImageUrl? }\n"
    "- drama 追加 shotList: { shots[] }，shot: { id, order, durationSec, locationId?, characterIds[], "
    "visualPrompt, motionPrompt, dialogue?, shotSize?, cameraMovement?, hook?, emotion? }\n"
    "- manga 追加 panelScript: { readingDirection, pageSize, pages[] }，page: { id, index, panels[], layoutSpec }，"
    "panel: { id, order, shape, visualPrompt, bubbleText[] }\n"
    "  shape 只能是 rect|tall|wide|circle 之一（竖格用 tall，横格用 wide，满版用 wide，方形用 rect，圆形用 circle）；"
    "layoutSpec 必须是 JSON 对象（如 {\"columns\":2}），不要输出文字描述。\n"
    "shotSize 枚举: extreme_close_up|close_up|medium|medium_long|long|extreme_long|full\n"
    "cameraMovement 枚举: static|push_in|pull_out|pan|tilt|track|follow|handheld|zoom\n"
    "hook 枚举: hook|reversal|cliffhanger|none\n"
    "不要输出 markdown 代码块，直接输出纯 JSON。\n"
    "JSON 语法硬性要求：每个键值对后必须加英文逗号分隔（最后一个除外）；"
    "字符串内不要出现未转义的双引号；所有中文对白一律用中文引号「」或直接省略引号，不要用英文单引号/双引号包裹。"
)


# 工具使用约束：注入 system，让模型知道"读完图要做什么"、"生图 prompt 怎么写"。
# 不新增契约字段，观察结果必须落到既有字段上。
_READ_IMAGE_INTERPRETATION_HINT = (
    "\n读取图片后，必须按以下维度解读，并把结论落实到草稿对应字段（不要只在工具结果里描述）：\n"
    "1) 角色外观：发型发色、五官与年龄感、服装款式与配色、标志性配饰；\n"
    "2) 场景环境：地点类型、时间（昼夜/季节）、光线方向与色调；\n"
    "3) 构图与镜头：景别、视角/机位、主体位置与画面留白；\n"
    "4) 氛围与画风：艺术风格、情绪基调、线条与质感。\n"
    "把观察写进 character.appearance / character.costume / location.description / "
    "shot.visualPrompt 或 panel.visualPrompt 等既有字段，不要新增契约外字段。\n"
)

_GENERATE_IMAGE_PROMPT_HINT = (
    "\n调用 generate_image 时，prompt 至少包含：主体与动作、画风（与 storyBible.style 一致）、"
    "构图与景别、光线色调；不得与已确认的角色外观/场景设定冲突。\n"
)


# 产线 → 草稿 response_model（Instructor 约束生成）
_DRAFT_MODELS = {"drama": DramaDraft, "manga": MangaDraft}


async def generate_spec_draft(
    config: LLMConfig,
    kind: str,
    idea: str,
    history: list[dict] | None = None,
    image_paths: list[str] | None = None,
    enable_image_generation: bool = False,
) -> dict:
    """调用 LLM 生成结构化草稿（Instructor 约束 + 契约校验）。

    返回通过校验的草稿 dict（storyBible + 对应分镜）。校验失败抛 SpecValidationError，
    LLM 输出无法解析抛 LLMOutputError，网络/认证失败抛 LLMError。

    三层防线：
    1. Instructor 用 DraftXxx Pydantic schema 渲染 JSON Schema 注入提示词，
       并内置 schema 校验 + 重试，从源头减少字段/枚举偏差；
    2. chat_structured 内部任何失败回退到 json5 容错通道；
    3. 本函数再对结果做草稿契约校验，确保 storyBible/分镜结构齐全。

    image_paths（可选）：需要 LLM 参考的本地图片。仅 openai 兼容 provider
    （hy4-flash）会启用 read_image 工具，模型可按需读取图片；其它 provider
    把路径写进提示词仅供参考。不传则行为完全不变。

    enable_image_generation（可选）：仅 openai 兼容 provider 生效，额外注册
    generate_image 工具，让模型按 prompt 调 hy4-image 生图（复用 LLM Key）。
    """
    if kind not in _DRAFT_MODELS:
        raise SpecValidationError(f"unknown kind '{kind}'")

    tools: list[LLMTool] = []
    image_hint = ""
    if config.api_kind == "openai" and (image_paths or enable_image_generation):
        reader = ReadImageTool.from_settings()
        tools.append(reader)
        if image_paths:
            candidates = [p for p in image_paths if isinstance(p, str) and p.strip()]
            usable = [p for p in candidates if reader.is_allowed(p)]
            image_hint = (
                "\n你可以调用 read_image 工具读取以下本地图片用于视觉理解（按需调用，不必全部读取）：\n"
                + "\n".join(f"- {p}" for p in usable)
                + "\n"
                if usable
                else "\n（本次没有可读取的本地图片，请勿调用 read_image。）\n"
            )
            if usable:
                image_hint += _READ_IMAGE_INTERPRETATION_HINT
        if enable_image_generation:
            try:
                tools.append(GenerateImageTool.from_settings())
                image_hint += (
                    "\n你可以调用 generate_image 工具，按画面描述生成新图片并查看结果。"
                    "仅在确实需要产出新画面时调用；读取已有图片请用 read_image。\n"
                )
                image_hint += _GENERATE_IMAGE_PROMPT_HINT
            except GenerateImageError as exc:
                image_hint += f"\n（generate_image 不可用：{exc}）\n"
    elif image_paths:
        candidates = [p for p in image_paths if isinstance(p, str) and p.strip()]
        image_hint = (
            "\n以下图片路径仅供参考，当前 provider 不支持读取/生成图片：\n"
            + "\n".join(f"- {p}" for p in candidates)
            + "\n"
        )

    user_prompt = _build_spec_prompt(kind, idea, history or [])
    model = _DRAFT_MODELS[kind]

    raw: dict | None = None
    last_err: LLMOutputError | None = None
    for attempt in range(2):
        system = SYSTEM_PROMPT + image_hint
        if attempt == 1:
            # 二次尝试：显式要求精简、完整，降低截断概率
            system += (
                "\n上次输出未通过校验。请务必：1) 只输出一个完整的 JSON 对象，"
                "不要任何解释性文字或 markdown 代码块；2) 分镜控制在 6 个以内，"
                "每个字段值尽量简短；3) 确保 JSON 完整闭合，不中途截断。"
            )
        try:
            # 只在启用工具时传 tools，保持既有 monkeypatch/调用签名兼容
            if not tools:
                raw = await chat_structured(config, system, user_prompt, model)
            else:
                raw = await chat_structured(config, system, user_prompt, model, tools=tools)
            break
        except LLMOutputError as exc:
            last_err = exc
            if attempt == 0:
                continue
            raise
    if raw is None:
        raise last_err or LLMOutputError("LLM 输出解析失败")

    # 草稿契约校验（用 Draft 模型再校验一遍，保证字段齐全）
    try:
        validated = model.model_validate(raw)
    except ValidationError as exc:
        raise SpecValidationError(f"草稿契约校验失败：{exc}") from exc
    draft = validated.model_dump(mode="json", by_alias=True)

    if not isinstance(draft.get("storyBible"), dict):
        raise SpecValidationError("LLM 草稿缺 storyBible")
    if kind == "drama" and not isinstance(draft.get("shotList"), dict):
        raise SpecValidationError("drama 草稿缺 shotList")
    if kind == "manga" and not isinstance(draft.get("panelScript"), dict):
        raise SpecValidationError("manga 草稿缺 panelScript")

    # 剧情连贯性：跨实体引用与叙事顺序（Pydantic 只管类型，管不了实体关系）
    report = validate_draft_coherence(draft, kind)
    if not report.consistent:
        raise SpecValidationError("草稿一致性校验失败：" + "；".join(report.issues))

    return draft
