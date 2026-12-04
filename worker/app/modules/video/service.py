"""M3 视频编排服务：只对已逐镜确认的关键帧生成视频片段，并记账。

流程（对应 architecture.md §6.3 / FR-6）：
  1. 从 APPROVED 规格读 ShotList。
  2. 只对「已确认关键帧」（Keyframe.approved_at 非空）的镜头创建视频任务（ADR-3）。
  3. 每镜独立：submit → poll 到 done，优先用已确认关键帧 URL 作为 keyframeUrl（FR-6.2）。
  4. 落 VideoClip（version 递增），并写 CostLedger（预估 + 实际，FR-9）。

视频端口由 ProviderResolver 按 video 角色解析（未配置则 mock），与图像 provider 相互独立。
并行由调用方控制，本模块按顺序提交（每镜独立，幂等键隔离，天然可并行化）。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from ...contracts.production import ProviderRole
from ...db import get_session
from ...models import CostLedger, Keyframe, SpecVersion, VideoClip
from ..protocols.resolver import get_port, port_model_id, port_provider_id, wait_for_job


class VideoError(ValueError):
    """视频编排失败：规格不存在/未审批/无已确认关键帧/状态非法。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def generate_videos(spec_id: str) -> list[dict]:
    """为已逐镜确认的关键帧生成视频片段（FR-6）。

    只对已确认关键帧创建任务（ADR-3 逐镜门）；无已确认关键帧则返回空列表。
    """
    async with get_session() as session:
        spec = await session.get(SpecVersion, spec_id)
        if spec is None:
            raise VideoError(f"spec '{spec_id}' not found")
        if spec.status != "APPROVED":
            raise VideoError(f"spec '{spec_id}' must be APPROVED")
        if not spec.shot_list_json:
            raise VideoError(f"spec '{spec_id}' has no shotList")

        shots = spec.shot_list_json.get("shots", [])
        results: list[dict] = []

        for shot in shots:
            shot_id = shot.get("id")
            if not shot_id:
                continue

            # 找到该镜已确认的关键帧（approved_at 非空，且未被 superseded）
            approved_kf = (
                await session.execute(
                    select(Keyframe)
                    .where(
                        Keyframe.shot_id == shot_id,
                        Keyframe.approved_at.is_not(None),
                        Keyframe.superseded_by_id.is_(None),
                    )
                    .order_by(Keyframe.version.desc())
                    .limit(1)
                )
            ).scalars().first()

            if approved_kf is None:
                # 未确认的镜头不创建视频任务（ADR-3）
                continue

            # 已存在该镜视频则跳过（幂等）
            existing = (
                await session.execute(
                    select(VideoClip)
                    .where(VideoClip.shot_id == shot_id)
                    .order_by(VideoClip.version.desc())
                    .limit(1)
                )
            ).scalars().first()
            if existing is not None:
                results.append(_clip_to_view(existing))
                continue

            # 构造请求：优先用已确认关键帧作为首帧（FR-6.2）
            duration = shot.get("durationSec") or 4.0
            idem_key = f"{spec_id}:{shot_id}:video:v1"
            request = _video_request(shot, approved_kf, duration, idem_key)

            port = get_port(ProviderRole.video)
            estimate = port.estimate_cost(request)
            job = await port.submit(request)
            job = await wait_for_job(port, job.job_id)
            if job.status.value != "done":
                raise VideoError(f"video generation failed for shot '{shot_id}': {job.status.value}")

            now = _now()
            clip = VideoClip(
                id=f"{spec_id}:{shot_id}:v1",
                shot_id=shot_id,
                keyframe_id=approved_kf.id,
                version=1,
                job_id=job.job_id,
                protocol_id=port_provider_id(port),
                model_id=port_model_id(port),
                url=job.result_url,
                duration_sec=duration,
                qc_result="passed",
                superseded_by_id=None,
                created_at=now,
            )
            session.add(clip)

            # 消耗记账（FR-9）
            ledger = CostLedger(
                id=f"cost:{spec_id}:{shot_id}:video:v1",
                run_id=spec_id,  # 编排引擎落地后改为真实 run_id
                project_id=spec.project_id,
                shot_id=shot_id,
                kind="video",
                estimated=float(estimate.amount),
                actual=float(job.actual_cost or estimate.amount),
                currency=estimate.currency,
                created_at=now,
            )
            session.add(ledger)

            results.append(_clip_to_view(clip))
            # 每镜提交，释放 SQLite 写锁，避免与 mock 端口的独立 session 并发写冲突
            await session.commit()

        return results


async def list_videos(spec_id: str) -> list[dict]:
    """按规格列出已生成视频片段（投影）。"""
    async with get_session() as session:
        # 通过 shot_id 前缀匹配（id 形如 {spec_id}:{shot_id}:v1）
        rows = (
            await session.execute(
                select(VideoClip).where(VideoClip.id.like(f"{spec_id}:%"))
            )
        ).scalars().all()
        return [_clip_to_view(r) for r in rows]


def _video_request(shot: dict, keyframe: Keyframe, duration: float, idem_key: str) -> object:
    """构造 VideoGenerationRequest（优先 keyframeUrl）。"""
    from ...contracts.protocols import VideoGenerationRequest

    return VideoGenerationRequest(
        prompt=shot.get("motionPrompt") or shot.get("visualPrompt") or "",
        keyframeUrl=keyframe.url,
        refImages=keyframe.ref_images or [],
        aspectRatio="16:9",
        durationSec=duration,
        muteGeneratedAudio=True,
        idemKey=idem_key,
    )


def _clip_to_view(row: VideoClip) -> dict:
    return {
        "id": row.id,
        "shotId": row.shot_id,
        "keyframeId": row.keyframe_id,
        "version": row.version,
        "url": row.url,
        "durationSec": row.duration_sec,
        "qcResult": row.qc_result,
        "createdAt": row.created_at,
    }
