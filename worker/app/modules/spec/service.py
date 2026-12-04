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
from ...models import SpecVersion, VideoProject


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
    bible = validate_story_bible(story_bible)
    shot_instance = validate_shot_list(shot_list) if shot_list is not None else None
    panel_instance = validate_panel_script(panel_script) if panel_script is not None else None

    # 产线类型与分镜一致性：drama 必带 shot_list，manga 必带 panel_script
    if kind == "drama" and shot_instance is None:
        raise SpecValidationError("drama 产线必须提供 shotList")
    if kind == "manga" and panel_instance is None:
        raise SpecValidationError("manga 产线必须提供 panelScript")

    async with get_session() as session:
        project = await session.get(VideoProject, project_id)
        if project is None:
            raise SpecCommitError(f"project '{project_id}' not found")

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
