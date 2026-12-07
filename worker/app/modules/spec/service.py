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
from ...db import get_session
from ...models import Series, SpecVersion, VideoProject
from ..series.service import anchors_for_series
from .llm import LLMConfig, LLMOutputError, chat_json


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


# LLM 输出的 shape 别名 → 契约枚举（rect/tall/wide/circle）
_SHAPE_ALIASES = {
    "vertical": "tall",
    "horizontal": "wide",
    "full_bleed": "wide",
    "fullbleed": "wide",
    "square": "rect",
    "portrait": "tall",
    "landscape": "wide",
    "round": "circle",
    "oval": "circle",
}


def _normalize_panel_script(panel_script: dict, project_id: str) -> dict:
    """对 LLM 生成的 manga 分格脚本做松散输出规范化。

    LLM 常见偏差：
    1. page 缺 projectId → 补齐；
    2. panel.shape 用了别名（vertical/full_bleed...）→ 映射到契约枚举；
    3. panel.shape 非法且无法映射 → 回退 rect；
    4. layoutSpec 是字符串描述 → 转为 { description } 对象。
    """
    pages = panel_script.get("pages")
    if not isinstance(pages, list):
        return panel_script

    normalized_pages: list[dict] = []
    for page in pages:
        if not isinstance(page, dict):
            continue
        p = dict(page)
        p.setdefault("projectId", project_id)
        # 规范化 page 内每个 panel
        panels = p.get("panels")
        if isinstance(panels, list):
            norm_panels: list[dict] = []
            for panel in panels:
                if not isinstance(panel, dict):
                    continue
                np_ = dict(panel)
                shape = np_.get("shape")
                if isinstance(shape, str):
                    low = shape.lower()
                    if low in ("rect", "tall", "wide", "circle"):
                        np_["shape"] = low
                    elif low in _SHAPE_ALIASES:
                        np_["shape"] = _SHAPE_ALIASES[low]
                    else:
                        np_["shape"] = "rect"
                else:
                    np_["shape"] = "rect"
                # bubbleText 保证是 list
                if not isinstance(np_.get("bubbleText"), list):
                    np_["bubbleText"] = []
                norm_panels.append(np_)
            p["panels"] = norm_panels
        # layoutSpec 字符串 → 对象
        if isinstance(p.get("layoutSpec"), str):
            p["layoutSpec"] = {"description": p["layoutSpec"]}
        normalized_pages.append(p)

    panel_script["pages"] = normalized_pages
    return panel_script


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
    # 服务端补齐实体字段：id/projectId/version 由服务端生成，前端只提交业务字段草稿。
    # 对话收敛（generate-spec）返回的 storyBible 是纯业务内容，无这些元数据字段。
    story_bible = {
        "id": f"{project_id}:bible:1",
        "projectId": project_id,
        "version": 1,
        **story_bible,
    }
    bible = validate_story_bible(story_bible)

    # ADR-9：挂靠系列时，画风与角色/场景锚点以系列级真相为准，跨集不重抽身份板。
    if bible.series_id:
        async with get_session() as session:
            series = await session.get(Series, bible.series_id)
            if series is None:
                raise SpecValidationError(f"series '{bible.series_id}' not found")
            anchors = await anchors_for_series(session, bible.series_id)
        bible.style = series.style
        char_by_id = {c.get("id"): c for c in anchors["characters"]}
        loc_by_id = {loc.get("id"): loc for loc in anchors["locations"]}
        asset_by_char = {a["characterId"]: a["imageUrl"] for a in anchors["characterAssets"]}
        for character in bible.characters:
            anchor = char_by_id.get(character.id) or {}
            image_url = anchor.get("referenceImageUrl") or asset_by_char.get(character.id)
            if image_url:
                character.reference_image_url = image_url
        for location in bible.locations:
            anchor = loc_by_id.get(location.id) or {}
            if anchor.get("referenceImageUrl"):
                location.reference_image_url = anchor["referenceImageUrl"]

    # ShotList 同样补齐服务端元数据字段（id/projectId/bibleVersionId/version）
    if shot_list is not None:
        shot_list = {
            "id": f"{project_id}:shots:1",
            "projectId": project_id,
            "bibleVersionId": f"{project_id}:bible:1",
            "version": 1,
            **shot_list,
        }
    shot_instance = validate_shot_list(shot_list) if shot_list is not None else None
    # PanelScript 同样补齐服务端元数据字段，并对 LLM 松散输出做规范化
    if panel_script is not None:
        panel_script = {
            "id": f"{project_id}:panels:1",
            "projectId": project_id,
            "bibleVersionId": f"{project_id}:bible:1",
            "version": 1,
            **panel_script,
        }
        panel_script = _normalize_panel_script(panel_script, project_id)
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


async def generate_spec_draft(
    config: LLMConfig,
    kind: str,
    idea: str,
    history: list[dict] | None = None,
) -> dict:
    """调用 LLM 生成结构化草稿，并做契约校验后返回。

    返回通过校验的草稿 dict（storyBible + 对应分镜）。校验失败抛 SpecValidationError，
    LLM 输出无法解析抛 LLMOutputError，网络/认证失败抛 LLMError。

    LLM 输出 JSON 偶发格式错误（截断/未转义），解析失败时重试一次（换采样），
    两次都失败才抛 LLMOutputError。
    """
    user_prompt = _build_spec_prompt(kind, idea, history or [])
    raw: dict | None = None
    last_err: LLMOutputError | None = None
    for attempt in range(2):
        prompt = user_prompt
        system = SYSTEM_PROMPT
        if attempt == 1:
            # 重试：显式要求精简、完整、纯 JSON，降低截断概率
            system += (
                "\n上次输出未通过校验。请务必：1) 只输出一个完整的 JSON 对象，"
                "不要任何解释性文字或 markdown 代码块；2) 分镜控制在 6 个以内，"
                "每个字段值尽量简短；3) 确保 JSON 完整闭合，不中途截断。"
            )
        try:
            raw = await chat_json(config, system, prompt)
            break
        except LLMOutputError as exc:
            last_err = exc
            if attempt == 0:
                continue  # 重试一次
            raise
    if raw is None:
        raise last_err or LLMOutputError("LLM 输出解析失败")

    # 契约校验草稿结构
    story_bible = raw.get("storyBible")
    if not isinstance(story_bible, dict):
        raise SpecValidationError("LLM 草稿缺 storyBible")

    draft: dict = {"storyBible": story_bible}
    if kind == "drama":
        shot_list = raw.get("shotList")
        if not isinstance(shot_list, dict):
            raise SpecValidationError("drama 草稿缺 shotList")
        draft["shotList"] = shot_list
    elif kind == "manga":
        panel_script = raw.get("panelScript")
        if not isinstance(panel_script, dict):
            raise SpecValidationError("manga 草稿缺 panelScript")
        draft["panelScript"] = panel_script
    else:
        raise SpecValidationError(f"unknown kind '{kind}'")

    return draft
