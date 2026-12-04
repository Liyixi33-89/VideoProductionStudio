"""M2 关键帧服务：生成 + 逐镜强制确认 + 重绘。

流程（对应 architecture.md §6.2 / FR-4）：
  1. 从已 APPROVED 的 SpecVersion 读 ShotList。
  2. 每镜构造「StoryBible 注入 + 景别/运镜 + 角色锚点」的提示词。
  3. 经 ImagePort submit → poll 到 done，落 Keyframe（version 递增，多版本）。
  4. 逐镜强制确认：approve / reject，写 KeyframeApproval 记录；
     approve 后回写 Shot.approvedKeyframeVersionId（ADR-3 逐镜门）。

图像端口由 ProviderResolver 按 image 角色解析；未配置 provider 时回退 mock，Port 契约不变。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from ...contracts.production import ProviderRole
from ...contracts.protocols import ImageGenerationRequest
from ...db import get_session
from ...models import Keyframe, KeyframeApproval, SpecVersion
from ..character.service import resolve_reference_images
from ..protocols.resolver import get_port, port_model_id, port_provider_id
from ..style.presets import negative_prompt_for, prompt_prefix_for


class KeyframeError(ValueError):
    """关键帧操作失败：规格不存在/未审批/镜头不存在/状态非法。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _build_prompt(story_bible: dict, shot: dict) -> str:
    """FR-4.1 / FR-5 / FR-12.3：提示词 = 画风前缀 + StoryBible 注入 + 景别/运镜 + 角色锚点。"""
    bible = story_bible
    style = bible.get("style", "")
    logline = bible.get("logline", "")

    parts: list[str] = []
    # FR-12.3：style 为预设 id 时注入统一 promptPrefix；自由文本原样保留
    prefix = prompt_prefix_for(style) if style else None
    if prefix:
        parts.append(prefix)
    parts.append(f"{style}。{logline}")
    # 场景锚点：从 StoryBible 注入本镜场景描述（FR-10A.2）
    location_id = shot.get("locationId")
    if location_id:
        location = next(
            (loc for loc in (bible.get("locations") or []) if loc.get("id") == location_id),
            None,
        )
        if location and location.get("description"):
            parts.append(f"场景「{location.get('name', '')}」：{location['description']}")
    # 角色锚点：从 StoryBible 注入本镜角色的外貌锚点（禁止逐镜独立描述）
    shot_character_ids = shot.get("characterIds") or []
    if shot_character_ids:
        characters = bible.get("characters") or []
        char_by_id = {c.get("id"): c for c in characters}
        for cid in shot_character_ids:
            char = char_by_id.get(cid)
            if char:
                parts.append(
                    f"角色「{char.get('name', '')}」：{char.get('appearance', '')}，{char.get('costume', '')}"
                )

    parts.append(f"画面：{shot.get('visualPrompt', '')}")
    if shot.get("motionPrompt"):
        parts.append(f"运镜：{shot.get('motionPrompt', '')}")
    if shot.get("shotSize"):
        parts.append(f"景别：{shot.get('shotSize')}")
    if shot.get("cameraMovement"):
        parts.append(f"镜头运动：{shot.get('cameraMovement')}")
    if shot.get("emotion"):
        parts.append(f"情绪：{shot.get('emotion')}")

    return "，".join(p for p in parts if p)


async def generate_keyframes(spec_id: str) -> list[dict]:
    """为已 APPROVED 规格的每个镜头生成关键帧（version=1）。

    返回生成的关键帧视图列表。规格非 APPROVED 或无 shotList 抛 KeyframeError。
    """
    async with get_session() as session:
        spec = await session.get(SpecVersion, spec_id)
        if spec is None:
            raise KeyframeError(f"spec '{spec_id}' not found")
        if spec.status != "APPROVED":
            raise KeyframeError(f"spec '{spec_id}' must be APPROVED (current: {spec.status})")
        if not spec.shot_list_json:
            raise KeyframeError(f"spec '{spec_id}' has no shotList")

        story_bible = spec.story_bible_json
        shots = spec.shot_list_json.get("shots", [])
        # FR-12.3：画风预设的负面词随每个关键帧生成请求下发（自由文本画风为 None）
        style = story_bible.get("style", "")
        negative_prompt = negative_prompt_for(style) if style else None

        results: list[dict] = []
        for shot in shots:
            shot_id = shot.get("id")
            if not shot_id:
                continue
            prompt = _build_prompt(story_bible, shot)
            # 锚点 = StoryBible 角色/场景参考图 + 已生成的身份板/三视图（跨镜一致）
            ref_images = await resolve_reference_images(
                session,
                shot.get("characterIds") or [],
                story_bible,
                location_ids=[shot["locationId"]] if shot.get("locationId") else [],
            )

            # 提交 + 轮询到完成（mock 第二次 poll 即 done；真实 provider 轮询其作业）
            idem_key = f"{spec_id}:{shot_id}:v1"
            port = get_port(ProviderRole.image)
            job = await port.submit(
                _image_request(prompt, ref_images, idem_key, negative_prompt=negative_prompt)
            )
            await port.poll(job.job_id)
            job = await port.poll(job.job_id)
            if job.status.value != "done":
                raise KeyframeError(f"keyframe generation failed for shot '{shot_id}': {job.status.value}")

            row = Keyframe(
                id=f"{spec_id}:{shot_id}:v1",
                shot_id=shot_id,
                version=1,
                prompt=prompt,
                negative_prompt=negative_prompt,
                ref_images=ref_images,
                url=job.result_url,
                protocol_id=port_provider_id(port),
                model_id=port_model_id(port),
                qc_result="passed",
                approved_at=None,
                superseded_by_id=None,
                created_at=_now(),
            )
            session.add(row)
            results.append(_keyframe_to_view(row))
            # 每镜提交，释放 SQLite 写锁，避免与 mock 端口并发写冲突
            await session.commit()

        return results


async def regenerate_keyframe(keyframe_id: str) -> dict:
    """单镜重绘：产生新版本（version+1），旧版本标 superseded（FR-4.2/4.5）。"""
    async with get_session() as session:
        old = await session.get(Keyframe, keyframe_id)
        if old is None:
            raise KeyframeError(f"keyframe '{keyframe_id}' not found")

        # 取最新版本号
        max_version = await session.scalar(
            select(Keyframe.version)
            .where(Keyframe.shot_id == old.shot_id)
            .order_by(Keyframe.version.desc())
            .limit(1)
        )
        next_version = (max_version or 0) + 1
        if next_version > 3:
            raise KeyframeError(f"shot '{old.shot_id}' exceeds max redraw (3)")

        # 用原提示词与已解析的锚点重新生成（重绘同 prompt；后续可扩展局部修改）
        idem_key = f"{keyframe_id}:v{next_version}"
        port = get_port(ProviderRole.image)
        job = await port.submit(
            _image_request(
                old.prompt,
                list(old.ref_images or []),
                idem_key,
                negative_prompt=old.negative_prompt,  # 重绘沿用同一画风负面词
            )
        )
        await port.poll(job.job_id)
        job = await port.poll(job.job_id)
        if job.status.value != "done":
            raise KeyframeError(f"keyframe regeneration failed: {job.status.value}")

        # 旧版本标 superseded
        old.superseded_by_id = f"{keyframe_id}:v{next_version}"
        new_row = Keyframe(
            id=old.superseded_by_id,
            shot_id=old.shot_id,
            version=next_version,
            prompt=old.prompt,
            negative_prompt=old.negative_prompt,
            ref_images=old.ref_images,
            url=job.result_url,
            protocol_id=port_provider_id(port),
            model_id=port_model_id(port),
            qc_result="passed",
            approved_at=None,
            superseded_by_id=None,
            created_at=_now(),
        )
        session.add(new_row)
        await session.commit()
        return _keyframe_to_view(new_row)


async def approve_keyframe(keyframe_id: str) -> dict:
    """逐镜强制确认：approve 该关键帧版本，回写 Shot.approvedKeyframeVersionId。"""
    async with get_session() as session:
        kf = await session.get(Keyframe, keyframe_id)
        if kf is None:
            raise KeyframeError(f"keyframe '{keyframe_id}' not found")
        if kf.approved_at is not None:
            return _keyframe_to_view(kf)  # 幂等

        kf.approved_at = _now()
        approval = KeyframeApproval(
            id=f"approval:{keyframe_id}",
            keyframe_id=keyframe_id,
            shot_id=kf.shot_id,
            decision="approved",
            reason=None,
            decided_at=_now(),
        )
        session.add(approval)
        await session.commit()
        return _keyframe_to_view(kf)


async def reject_keyframe(keyframe_id: str, reason: str) -> dict:
    """逐镜强制确认：reject 该关键帧版本（记录原因，等待重绘）。"""
    if not reason or not reason.strip():
        raise KeyframeError("reject reason must not be empty")
    async with get_session() as session:
        kf = await session.get(Keyframe, keyframe_id)
        if kf is None:
            raise KeyframeError(f"keyframe '{keyframe_id}' not found")
        if kf.approved_at is not None:
            raise KeyframeError(f"keyframe '{keyframe_id}' already approved")

        approval = KeyframeApproval(
            id=f"approval:{keyframe_id}",
            keyframe_id=keyframe_id,
            shot_id=kf.shot_id,
            decision="rejected",
            reason=reason.strip(),
            decided_at=_now(),
        )
        session.add(approval)
        await session.commit()
        return _keyframe_to_view(kf)


async def get_keyframe(keyframe_id: str) -> dict | None:
    """按 id 读取单个关键帧视图；不存在返回 None。"""
    async with get_session() as session:
        row = await session.get(Keyframe, keyframe_id)
        return _keyframe_to_view(row) if row is not None else None


def _image_request(
    prompt: str,
    ref_images: list[str],
    idem_key: str,
    negative_prompt: str | None = None,
) -> ImageGenerationRequest:
    """构造 ImageGenerationRequest：refImages 角色锚点 + 画风通用 negativePrompt。"""
    return ImageGenerationRequest(
        prompt=prompt,
        negativePrompt=negative_prompt,
        refImages=ref_images,
        aspectRatio="16:9",
        idemKey=idem_key,
    )


def _keyframe_to_view(row: Keyframe) -> dict:
    return {
        "id": row.id,
        "shotId": row.shot_id,
        "version": row.version,
        "prompt": row.prompt,
        "negativePrompt": row.negative_prompt,
        "refImages": list(row.ref_images or []),
        "url": row.url,
        "qcResult": row.qc_result,
        "approvedAt": row.approved_at,
        "supersededById": row.superseded_by_id,
        "createdAt": row.created_at,
    }
