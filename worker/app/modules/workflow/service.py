"""WorkflowRun 编排引擎：状态机驱动产线（横切所有产线模块）。

职责：
  1. start_run(spec_id)：创建 WorkflowRun，绑定 APPROVED 规格，进入产线首阶段。
  2. record_event(run_id, type, payload)：append-only 事件（幂等键）。
  3. 状态转移：根据事件推进 current_stage（短剧/动漫分叉）。

状态机（与 run.ts 契约对齐）：
  短剧：KEYFRAMING → WAITING_KEYFRAME_APPROVAL → VIDEO_GENERATING → COMPOSING → COMPLETED
  动漫：PANEL_GENERATING → WAITING_PANEL_APPROVAL → LAYOUT_RENDERING → COMPLETED

本模块是「状态机 + 事件」，不重复实现 keyframe/video/compose 的生成逻辑，
那些逻辑仍由各自模块负责；本模块负责 run 的生命周期与阶段推进。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select

from ...db import get_session
from ...models import SpecVersion, WorkflowEvent, WorkflowRun


class WorkflowError(ValueError):
    """编排失败：规格不存在/未审批/状态非法。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# 阶段转移表：current_stage → (事件类型 → 下一阶段)
_TRANSITIONS: dict[str, dict[str, str]] = {
    # 短剧
    "KEYFRAMING": {
        "keyframe.completed": "WAITING_KEYFRAME_APPROVAL",
    },
    "WAITING_KEYFRAME_APPROVAL": {
        "keyframe.approved": "VIDEO_GENERATING",
    },
    "VIDEO_GENERATING": {
        "video.completed": "COMPOSING",
    },
    "COMPOSING": {
        "render.completed": "COMPLETED",
    },
    # 动漫
    "PANEL_GENERATING": {
        "panel.completed": "WAITING_PANEL_APPROVAL",
    },
    "WAITING_PANEL_APPROVAL": {
        "panel.approved": "LAYOUT_RENDERING",
    },
    "LAYOUT_RENDERING": {
        "render.completed": "COMPLETED",
    },
}

# 事件 → 终态（status 更新）
_TERMINAL_EVENT_STATUS = {
    "run.completed": "COMPLETED",
    "run.failed": "FAILED",
    "run.cancelled": "CANCELLED",
}

# 恢复相关：人工暂停状态（只能通过显式 resume 清除，后台轮询不得清除）
RECOVERY_STATUS = "WAITING_RECOVERY"


async def start_run(spec_id: str) -> dict:
    """创建 WorkflowRun，绑定 APPROVED 规格，进入产线首阶段。

    短剧 → KEYFRAMING；动漫 → PANEL_GENERATING。
    """
    async with get_session() as session:
        spec = await session.get(SpecVersion, spec_id)
        if spec is None:
            raise WorkflowError(f"spec '{spec_id}' not found")
        if spec.status != "APPROVED":
            raise WorkflowError(f"spec '{spec_id}' must be APPROVED (current: {spec.status})")

        kind = spec.kind
        first_stage = "KEYFRAMING" if kind == "drama" else "PANEL_GENERATING"

        run_id = f"run:{spec_id}"
        # 幂等：已存在则返回
        existing = await session.get(WorkflowRun, run_id)
        if existing is not None:
            return _run_to_view(existing)

        now = _now()
        run = WorkflowRun(
            id=run_id,
            project_id=spec.project_id,
            kind=kind,
            spec_version_id=spec_id,
            status=first_stage,
            current_stage=first_stage,
            checkpoint_ref=None,
            created_at=now,
            updated_at=now,
        )
        session.add(run)
        await session.commit()

        await record_event(run_id, "spec.approved", {"specVersionId": spec_id})
        return _run_to_view(run)


async def record_event(run_id: str, event_type: str, payload: dict) -> dict:
    """append-only 事件记录，并按转移表推进 current_stage（幂等）。

    事件写 WorkflowEvent（run_id + idempotency_key 唯一）；若触发终态事件，
    同步更新 WorkflowRun.status。

    恢复语义：
      - 失败事件（*.failed / run.failed）进入 WAITING_RECOVERY，并写 checkpoint 快照。
      - 处于 WAITING_RECOVERY 时，只有 resume_run() 的显式事件能清除该状态；
        其他事件一律被拒绝（后台轮询/重试不得静默清除恢复态）。
    """
    async with get_session() as session:
        run = await session.get(WorkflowRun, run_id)
        if run is None:
            raise WorkflowError(f"run '{run_id}' not found")

        # 恢复态闸门：非显式恢复事件不得推进
        if run.status == RECOVERY_STATUS and event_type != "run.resumed":
            raise WorkflowError(
                f"run '{run_id}' is in {RECOVERY_STATUS}; call resume explicitly "
                f"(rejected event: {event_type})"
            )

        # 幂等键：run_id + event_type + payload 摘要
        idem_key = f"{run_id}:{event_type}:{_hash_payload(payload)}"
        existing = (
            await session.execute(
                select(WorkflowEvent).where(WorkflowEvent.idempotency_key == idem_key)
            )
        ).scalars().first()
        if existing is not None:
            return _event_to_view(existing)

        now = _now()
        event = WorkflowEvent(
            id=f"event:{run_id}:{now}",
            run_id=run_id,
            type=event_type,
            payload=payload,
            idempotency_key=idem_key,
            created_at=now,
        )
        session.add(event)

        # 状态推进
        run.updated_at = now

        if event_type in ("keyframe.failed", "video.failed", "run.failed"):
            # 失败进入恢复态，并保存当前阶段为 checkpoint（供 resume 回到该阶段）
            run.checkpoint_ref = run.current_stage
            run.status = RECOVERY_STATUS
        elif event_type == "run.resumed":
            # 显式恢复：回到 checkpoint 记录的阶段
            run.current_stage = run.checkpoint_ref or run.current_stage
            run.status = run.current_stage
            run.checkpoint_ref = None
        elif event_type in _TERMINAL_EVENT_STATUS:
            run.status = _TERMINAL_EVENT_STATUS[event_type]
        else:
            transitions = _TRANSITIONS.get(run.current_stage, {})
            next_stage = transitions.get(event_type)
            if next_stage:
                run.current_stage = next_stage
                run.status = next_stage

        await session.commit()
        return _event_to_view(event)


async def resume_run(run_id: str, reason: str) -> dict:
    """显式恢复：清除 WAITING_RECOVERY，回到 checkpoint 阶段（硬规则：仅显式调用）。"""
    if not reason or not reason.strip():
        raise WorkflowError("resume reason must not be empty")

    async with get_session() as session:
        run = await session.get(WorkflowRun, run_id)
        if run is None:
            raise WorkflowError(f"run '{run_id}' not found")
        if run.status != RECOVERY_STATUS:
            raise WorkflowError(f"run '{run_id}' is not in {RECOVERY_STATUS} (current: {run.status})")
        checkpoint = run.checkpoint_ref

    await record_event(run_id, "run.resumed", {"reason": reason.strip(), "checkpoint": checkpoint})
    view = await get_run(run_id)
    assert view is not None
    return view


async def get_run(run_id: str) -> dict | None:
    """读 run 视图。"""
    async with get_session() as session:
        run = await session.get(WorkflowRun, run_id)
        return _run_to_view(run) if run is not None else None


async def list_events(run_id: str) -> list[dict]:
    """读 run 的事件（append-only，时间升序）。"""
    async with get_session() as session:
        rows = (
            await session.execute(
                select(WorkflowEvent)
                .where(WorkflowEvent.run_id == run_id)
                .order_by(WorkflowEvent.created_at)
            )
        ).scalars().all()
        return [_event_to_view(r) for r in rows]


async def list_runs(project_id: str | None = None) -> list[dict]:
    """FR-10：运行记录只读列表（投影：状态/进度/消耗/错误/来源路由）。

    不包含任何可改变任务状态的按钮（只读）；失败/暂停记录保留稳定来源路由。
    """
    from ...models import CostLedger, Keyframe, VideoClip

    async with get_session() as session:
        query = select(WorkflowRun).order_by(WorkflowRun.created_at.desc())
        if project_id:
            query = query.where(WorkflowRun.project_id == project_id)
        runs = (await session.execute(query)).scalars().all()

        views: list[dict] = []
        for run in runs:
            # 聚合消耗
            total_cost = await session.scalar(
                select(func.coalesce(func.sum(CostLedger.actual), 0.0)).where(CostLedger.run_id == run.id)
            )
            # 进度：已确认关键帧数 / 视频片段数
            keyframe_count = await session.scalar(
                select(func.count(Keyframe.id)).where(
                    Keyframe.id.like(f"{run.spec_version_id}:%")
                )
            )
            clip_count = await session.scalar(
                select(func.count(VideoClip.id)).where(
                    VideoClip.id.like(f"{run.spec_version_id}:%")
                )
            )

            # 最近错误事件
            last_error = (
                await session.execute(
                    select(WorkflowEvent)
                    .where(
                        WorkflowEvent.run_id == run.id,
                        WorkflowEvent.type.in_(["run.failed", "keyframe.failed", "video.failed"]),
                    )
                    .order_by(WorkflowEvent.created_at.desc())
                    .limit(1)
                )
            ).scalars().first()

            views.append({
                "id": run.id,
                "projectId": run.project_id,
                "kind": run.kind,
                "status": run.status,
                "currentStage": run.current_stage,
                "checkpointRef": run.checkpoint_ref,
                "totalCost": float(total_cost or 0.0),
                "keyframeCount": int(keyframe_count or 0),
                "clipCount": int(clip_count or 0),
                "lastError": last_error.payload if last_error else None,
                # 稳定来源路由：失败/暂停可跳转回源页面
                "sourceRoute": f"/projects/{run.project_id}/specs/{run.spec_version_id}",
                "createdAt": run.created_at,
                "updatedAt": run.updated_at,
            })

        return views


def _hash_payload(payload: dict) -> str:
    """payload 摘要（幂等键组成部分）。"""
    import hashlib
    import json

    raw = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.md5(raw.encode()).hexdigest()[:16]


def _run_to_view(run: WorkflowRun) -> dict:
    return {
        "id": run.id,
        "projectId": run.project_id,
        "kind": run.kind,
        "specVersionId": run.spec_version_id,
        "status": run.status,
        "currentStage": run.current_stage,
        "checkpointRef": run.checkpoint_ref,  # 恢复位置（WAITING_RECOVERY 时非空）
        "createdAt": run.created_at,
        "updatedAt": run.updated_at,
    }


def _event_to_view(event: WorkflowEvent) -> dict:
    return {
        "id": event.id,
        "runId": event.run_id,
        "type": event.type,
        "payload": event.payload,
        "createdAt": event.created_at,
    }
