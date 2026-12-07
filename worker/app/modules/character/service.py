"""角色视觉资产服务：身份板 / 三视图 / 表情表的生成、版本与复用。

设计要点（对应 docs/static-manga-gap.md §2.2）：
- Character 定义在 SpecVersion.story_bible_json 内，快照不可变（ADR-2）；
  生成结果不回写快照，而是落 CharacterAsset 表供各生成节点消费。
- 两条产线统一通过 resolve_reference_images() 取锚点，保证跨格/跨集一致性。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from ...contracts.production import ProviderRole
from ...contracts.protocols import ImageGenerationRequest
from ...contracts.spec import CharacterLook as CharacterLookContract
from ...db import get_session
from ...models import CharacterAsset, CharacterLook, SpecVersion
from ..protocols.resolver import get_port, port_model_id, port_provider_id, wait_for_job
from ..style.presets import negative_prompt_for, prompt_prefix_for


class CharacterAssetError(ValueError):
    """角色资产生成失败：规格/角色不存在、kind 非法或生成失败。"""


ASSET_KINDS = ("identity_board", "three_view", "expression_sheet")

_KIND_PROMPTS = {
    "identity_board": (
        "角色身份板：同一角色的全身正面/侧面/背面、头部特写、表情研究与服装细节；"
        "所有视角保持相同面部比例、发型、服装与配色；无裁切身体、无堆叠人物"
    ),
    "three_view": (
        "角色三视图：正面、侧面、背面并列；统一面部比例、发型、服装、配色与光照，全身入镜"
    ),
    "expression_sheet": (
        "角色表情表：同一角色的中性、喜悦、愤怒、惊讶、悲伤等表情；面部特征保持一致"
    ),
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _build_prompt(character: dict, kind: str, style: str | None) -> str:
    """提示词 = 画风前缀 + 角色不变项（appearance/costume）+ 资产类型约束。"""
    parts: list[str] = []
    if style:
        prefix = prompt_prefix_for(style)
        if prefix:
            parts.append(prefix)
        parts.append(style)
    parts.append(
        f"角色「{character.get('name', '')}」："
        f"{character.get('appearance', '')}，{character.get('costume', '')}"
    )
    parts.append(_KIND_PROMPTS[kind])
    return "，".join(p for p in parts if p)


async def _active_assets(
    session,
    character_id: str,
    kind: str | None = None,
) -> list[CharacterAsset]:
    query = select(CharacterAsset).where(
        CharacterAsset.character_id == character_id,
        CharacterAsset.superseded_by_id.is_(None),
    )
    if kind is not None:
        query = query.where(CharacterAsset.kind == kind)
    rows = (
        await session.execute(query.order_by(CharacterAsset.version.desc()))
    ).scalars().all()
    return list(rows)


async def generate_reference_asset(
    spec_id: str,
    character_id: str,
    kind: str,
    style: str | None = None,
) -> dict:
    """为规格中的某个角色生成一份视觉资产（新版本），旧版本标 superseded。

    不修改 SpecVersion 快照；生成结果通过 resolve_reference_images() 被下游消费。
    """
    if kind not in ASSET_KINDS:
        raise CharacterAssetError(f"unknown asset kind '{kind}'")

    async with get_session() as session:
        spec = await session.get(SpecVersion, spec_id)
        if spec is None:
            raise CharacterAssetError(f"spec '{spec_id}' not found")
        bible = spec.story_bible_json or {}
        characters = bible.get("characters") or []
        character = next((c for c in characters if c.get("id") == character_id), None)
        if character is None:
            raise CharacterAssetError(f"character '{character_id}' not found in spec '{spec_id}'")

        effective_style = style or bible.get("style")
        previous_same_kind = await _active_assets(session, character_id, kind)
        all_active = await _active_assets(session, character_id)
        versions = (
            await session.execute(
                select(CharacterAsset.version).where(
                    CharacterAsset.character_id == character_id,
                    CharacterAsset.kind == kind,
                )
            )
        ).scalars().all()
        next_version = max(versions, default=0) + 1

        asset_id = f"{character_id}:{kind}:v{next_version}"
        prompt = _build_prompt(character, kind, effective_style)
        ref_images = [row.image_url for row in all_active if row.image_url]
        idem_key = f"{spec_id}:{character_id}:{kind}:v{next_version}"
        req = ImageGenerationRequest(
            prompt=prompt,
            negativePrompt=negative_prompt_for(effective_style) if effective_style else None,
            refImages=ref_images,
            aspectRatio="16:9",
            idemKey=idem_key,
        )
        port = get_port(ProviderRole.image)
        job = await port.submit(req)
        job = await wait_for_job(port, job.job_id)
        if job.status.value != "done":
            raise CharacterAssetError(f"character asset generation failed: {job.status.value}")

        for old in previous_same_kind:
            old.superseded_by_id = asset_id

        row = CharacterAsset(
            id=asset_id,
            character_id=character_id,
            series_id=bible.get("seriesId"),
            kind=kind,
            version=next_version,
            prompt=prompt,
            ref_images=ref_images,
            image_url=job.result_url,
            protocol_id=port_provider_id(port),
            model_id=port_model_id(port),
            superseded_by_id=None,
            created_at=_now(),
        )
        session.add(row)
        await session.commit()
        return _asset_to_view(row)


async def list_reference_assets(character_id: str) -> list[dict]:
    """列出某角色当前有效的视觉资产（不含被 superseded 的旧版本）。"""
    async with get_session() as session:
        rows = await _active_assets(session, character_id)
        return [_asset_to_view(row) for row in rows]


async def resolve_reference_images(
    session,
    character_ids: list[str],
    story_bible: dict | None = None,
    location_ids: list[str] | None = None,
) -> list[str]:
    """解析锚点图：角色 referenceImageUrl + CharacterAsset + 场景 referenceImageUrl。

    去重保序；调用方传入的 character_ids 决定角色范围（动漫画格未指定时用全体角色），
    location_ids 决定场景范围（FR-10A.2 场景参考图作为构图锚点）。
    """
    result: list[str] = []
    seen: set[str] = set()

    if story_bible:
        by_id = {c.get("id"): c for c in (story_bible.get("characters") or [])}
        for cid in character_ids:
            character = by_id.get(cid)
            url = character.get("referenceImageUrl") if character else None
            if url and url not in seen:
                seen.add(url)
                result.append(url)

    if character_ids:
        rows = (
            await session.execute(
                select(CharacterAsset)
                .where(
                    CharacterAsset.character_id.in_(character_ids),
                    CharacterAsset.superseded_by_id.is_(None),
                    CharacterAsset.image_url.is_not(None),
                )
                .order_by(CharacterAsset.version.desc())
            )
        ).scalars().all()
        for row in rows:
            if row.image_url and row.image_url not in seen:
                seen.add(row.image_url)
                result.append(row.image_url)

    # 场景锚点：StoryBible.locations[].referenceImageUrl（FR-10A.2）
    if story_bible and location_ids:
        loc_by_id = {loc.get("id"): loc for loc in (story_bible.get("locations") or [])}
        for lid in location_ids:
            location = loc_by_id.get(lid)
            url = location.get("referenceImageUrl") if location else None
            if url and url not in seen:
                seen.add(url)
                result.append(url)

    return result


def _asset_to_view(row: CharacterAsset) -> dict:
    return {
        "id": row.id,
        "characterId": row.character_id,
        "seriesId": row.series_id,
        "kind": row.kind,
        "version": row.version,
        "prompt": row.prompt,
        "refImages": list(row.ref_images or []),
        "imageUrl": row.image_url,
        "supersededById": row.superseded_by_id,
        "createdAt": row.created_at,
    }


# ============ 迭代一 FR-14 妆造管理 + FR-17 一致性检测 ============


class CharacterError(ValueError):
    """角色妆造/一致性操作失败。"""


async def create_look(character_id: str, payload: dict) -> dict:
    """FR-14：为角色创建一套妆造（version 递增，旧版标 superseded）。"""
    # id/version 由服务端生成，先占位校验其余业务字段
    look = CharacterLookContract.model_validate({
        "id": "placeholder",
        "version": 1,
        **payload,
        "characterId": character_id,
    })

    async with get_session() as session:
        max_version = await session.scalar(
            select(CharacterLook.version)
            .where(CharacterLook.character_id == character_id)
            .order_by(CharacterLook.version.desc())
            .limit(1)
        )
        next_version = (max_version or 0) + 1

        old_rows = (
            await session.execute(
                select(CharacterLook)
                .where(
                    CharacterLook.character_id == character_id,
                    CharacterLook.superseded_by_id.is_(None),
                )
            )
        ).scalars().all()

        new_id = f"{character_id}:look:{next_version}"
        for old in old_rows:
            old.superseded_by_id = new_id

        row = CharacterLook(
            id=new_id,
            character_id=character_id,
            version=next_version,
            outfit=look.outfit,
            makeup=look.makeup,
            hairstyle=look.hairstyle,
            accessories=look.accessories,
            episode_range=look.episode_range,
            reference_image_url=look.reference_image_url,
            superseded_by_id=None,
            created_at=_now(),
        )
        session.add(row)
        await session.commit()
        return _look_to_view(row)


async def list_looks(character_id: str) -> list[dict]:
    """FR-14：列出一个角色的全部妆造（版本降序）。"""
    async with get_session() as session:
        rows = (
            await session.execute(
                select(CharacterLook)
                .where(CharacterLook.character_id == character_id)
                .order_by(CharacterLook.version.desc())
            )
        ).scalars().all()
        return [_look_to_view(r) for r in rows]


def _look_to_view(row: CharacterLook) -> dict:
    return {
        "id": row.id,
        "characterId": row.character_id,
        "version": row.version,
        "outfit": row.outfit,
        "makeup": row.makeup,
        "hairstyle": row.hairstyle,
        "accessories": row.accessories,
        "episodeRange": row.episode_range,
        "referenceImageUrl": row.reference_image_url,
        "supersededById": row.superseded_by_id,
        "createdAt": row.created_at,
    }


async def check_character_consistency(
    character_id: str,
    identity_profile: dict | None,
    asset_ids: list[str],
) -> dict:
    """FR-17：对同一角色的多张产物做锚点比对（只读，不改写任何产物）。

    identity_profile 来自规格快照（固定身份特征）；asset_ids 为待检测的资产。
    当前为规则级锚点比对；真实相似度计算待视觉模型接入后替换，契约与链路不变。
    """
    if not identity_profile:
        raise CharacterError(f"character '{character_id}' has no identityProfile")

    async with get_session() as session:
        assets = (
            await session.execute(
                select(CharacterAsset).where(CharacterAsset.id.in_(asset_ids))
            )
        ).scalars().all()

    drift_positions: list[dict] = []
    checked = len(assets)

    for asset in assets:
        prompt = (asset.prompt or "").lower()
        for key in ["faceShape", "eyeColor", "skinTone"]:
            value = str(identity_profile.get(key, "")).lower()
            if value and value not in prompt:
                drift_positions.append({
                    "assetId": asset.id,
                    "field": key,
                    "expected": value,
                    "found": False,
                })

    similarity = 1.0 if not drift_positions else max(0.0, 1.0 - len(drift_positions) / max(checked, 1))
    return {
        "characterId": character_id,
        "checkedAssetIds": [a.id for a in assets],
        "similarity": round(similarity, 4),
        "driftPositions": drift_positions,
        "threshold": 0.85,
        "consistent": similarity >= 0.85,
        "checkedAt": _now(),
    }
