"""系列化生产服务（M6 / FR-12）：系列 → 剧集 → VideoProject 三级管理、
跨集视觉锚点复用、按集批量生成与导出（ADR-9）。

规则：
- 系列持有统一画风与资产库；剧集只独立分镜，角色/场景/画风锚点来自系列共享真相。
- 批量生成只为已有 APPROVED 规格的剧集创建 WorkflowRun，逐镜/逐格审批门不变。
- 批量导出只读聚合每集已有产物与消耗，不重新生成、不改写规格快照。
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select

from ...db import get_session
from ...models import (
    CharacterAsset,
    CostLedger,
    Episode,
    Prop,
    RenderJob,
    Series,
    SpecVersion,
    VideoProject,
    WorkflowRun,
)
from ..style.presets import negative_prompt_for, prompt_prefix_for
from ..workflow.service import WorkflowError, start_run


class SeriesError(ValueError):
    """系列化生产失败：系列不存在、剧集重复或参数非法。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _series_view(row: Series) -> dict:
    return {
        "id": row.id,
        "title": row.title,
        "genre": row.genre,
        "style": row.style,
        "status": row.status,
        "createdAt": row.created_at,
        "updatedAt": row.updated_at,
    }


def _episode_view(row: Episode) -> dict:
    return {
        "id": row.id,
        "seriesId": row.series_id,
        "index": row.index,
        "title": row.title,
        "synopsis": row.synopsis,
        "projectId": row.project_id,
        "status": row.status,
    }


def _prop_view(row: Prop) -> dict:
    return {
        "id": row.id,
        "seriesId": row.series_id,
        "kind": row.kind,
        "name": row.name,
        "description": row.description,
        "referenceImageUrl": row.reference_image_url,
        "tags": list(row.tags or []),
    }


async def create_series(title: str, genre: str, style: str) -> dict:
    series_id = f"series:{uuid4().hex[:12]}"
    now = _now()
    async with get_session() as session:
        row = Series(
            id=series_id,
            title=title.strip(),
            genre=genre.strip(),
            style=style.strip(),
            status="drafting",
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        await session.commit()
    return _series_view(row)


async def list_series() -> list[dict]:
    async with get_session() as session:
        rows = (await session.execute(select(Series).order_by(Series.created_at.desc()))).scalars().all()
        return [_series_view(row) for row in rows]


async def get_series(series_id: str) -> dict | None:
    async with get_session() as session:
        row = await session.get(Series, series_id)
        if row is None:
            return None
        episodes = (
            await session.execute(
                select(Episode).where(Episode.series_id == series_id).order_by(Episode.index)
            )
        ).scalars().all()
        props = (
            await session.execute(select(Prop).where(Prop.series_id == series_id).order_by(Prop.name))
        ).scalars().all()
        return {
            **_series_view(row),
            "episodes": [_episode_view(e) for e in episodes],
            "props": [_prop_view(p) for p in props],
        }


async def create_episode(series_id: str, index: int, title: str, synopsis: str) -> dict:
    """创建一集并绑定独立 VideoProject；同系列同集数不重复创建。"""
    episode_id = f"episode:{series_id}:{index:02d}"
    project_id = f"ep:{series_id}:{index:02d}"
    async with get_session() as session:
        if await session.get(Series, series_id) is None:
            raise SeriesError(f"series '{series_id}' not found")
        existing = (
            await session.execute(
                select(Episode).where(Episode.series_id == series_id, Episode.index == index)
            )
        ).scalars().first()
        if existing is not None:
            return _episode_view(existing)

        now = _now()
        session.add(
            VideoProject(
                id=project_id,
                source_text=synopsis,
                status="DRAFTING",
                created_at=now,
                updated_at=now,
            )
        )
        episode = Episode(
            id=episode_id,
            series_id=series_id,
            index=index,
            title=title.strip(),
            synopsis=synopsis,
            project_id=project_id,
            status="outline",
            created_at=now,
        )
        session.add(episode)
        await session.commit()
        return _episode_view(episode)


async def create_prop(
    series_id: str,
    kind: str,
    name: str,
    description: str,
    reference_image_url: str | None,
    tags: list[str],
) -> dict:
    async with get_session() as session:
        if await session.get(Series, series_id) is None:
            raise SeriesError(f"series '{series_id}' not found")
        row = Prop(
            id=f"prop:{series_id}:{uuid4().hex[:8]}",
            series_id=series_id,
            kind=kind,
            name=name.strip(),
            description=description,
            reference_image_url=reference_image_url,
            tags=list(tags),
            created_at=_now(),
        )
        session.add(row)
        await session.commit()
        return _prop_view(row)


async def anchors_for_series(session, series_id: str) -> dict:
    """从系列内最新 APPROVED 规格提取共享视觉锚点（ADR-9）。"""
    episodes = (
        await session.execute(select(Episode).where(Episode.series_id == series_id))
    ).scalars().all()
    project_ids = [e.project_id for e in episodes]
    spec: SpecVersion | None = None
    if project_ids:
        spec = (
            await session.execute(
                select(SpecVersion)
                .where(SpecVersion.project_id.in_(project_ids), SpecVersion.status == "APPROVED")
                .order_by(SpecVersion.created_at.desc())
            )
        ).scalars().first()
    bible = (spec.story_bible_json or {}) if spec else {}
    characters = list(bible.get("characters") or [])
    locations = list(bible.get("locations") or [])

    character_assets: list[dict] = []
    character_ids = [c.get("id") for c in characters if c.get("id")]
    if character_ids:
        assets = (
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
        latest: dict[str, CharacterAsset] = {}
        for asset in assets:
            latest.setdefault(asset.character_id, asset)
        character_assets = [
            {
                "characterId": asset.character_id,
                "kind": asset.kind,
                "imageUrl": asset.image_url,
            }
            for asset in latest.values()
        ]

    props = (
        await session.execute(select(Prop).where(Prop.series_id == series_id).order_by(Prop.name))
    ).scalars().all()
    return {
        "specId": spec.id if spec else None,
        "characters": characters,
        "locations": locations,
        "characterAssets": character_assets,
        "props": [_prop_view(p) for p in props],
    }


async def reuse_context(series_id: str) -> dict:
    """给新剧集的对话/规格生成提供共享锚点：画风 + 角色 + 场景 + 资产库。"""
    async with get_session() as session:
        series = await session.get(Series, series_id)
        if series is None:
            raise SeriesError(f"series '{series_id}' not found")
        anchors = await anchors_for_series(session, series_id)
    return {
        "seriesId": series_id,
        "style": series.style,
        "promptPrefix": prompt_prefix_for(series.style),
        "negativePrompt": negative_prompt_for(series.style),
        **anchors,
    }


async def batch_generate(series_id: str) -> list[dict]:
    """按集批量创建 WorkflowRun（只为已 APPROVED 规格），幂等；不跳过审批门。"""
    async with get_session() as session:
        episodes = (
            await session.execute(
                select(Episode).where(Episode.series_id == series_id).order_by(Episode.index)
            )
        ).scalars().all()
        episode_views = [_episode_view(e) for e in episodes]

    results: list[dict] = []
    for episode in episode_views:
        async with get_session() as session:
            spec = (
                await session.execute(
                    select(SpecVersion)
                    .where(
                        SpecVersion.project_id == episode["projectId"],
                        SpecVersion.status == "APPROVED",
                    )
                    .order_by(SpecVersion.created_at.desc())
                )
            ).scalars().first()
        if spec is None:
            results.append({**episode, "action": "skipped", "reason": "no approved spec"})
            continue
        try:
            run = await start_run(spec.id)
            results.append({**episode, "action": "started", "runId": run["id"], "status": run["status"]})
        except WorkflowError as exc:
            results.append({**episode, "action": "error", "reason": str(exc)})
    return results


async def batch_export(series_id: str) -> list[dict]:
    """按集聚合已有产物与消耗，返回只读导出清单（不重新生成）。"""
    async with get_session() as session:
        episodes = (
            await session.execute(
                select(Episode).where(Episode.series_id == series_id).order_by(Episode.index)
            )
        ).scalars().all()
        results: list[dict] = []
        for episode in episodes:
            spec = (
                await session.execute(
                    select(SpecVersion)
                    .where(SpecVersion.project_id == episode.project_id)
                    .order_by(SpecVersion.created_at.desc())
                )
            ).scalars().first()
            run = None
            if spec is not None:
                run = (
                    await session.execute(
                        select(WorkflowRun)
                        .where(WorkflowRun.spec_version_id == spec.id)
                        .order_by(WorkflowRun.created_at.desc())
                    )
                ).scalars().first()
            renders = (
                await session.execute(
                    select(RenderJob).where(RenderJob.project_id == episode.project_id)
                )
            ).scalars().all()
            costs = (await session.execute(
                select(CostLedger.estimated, CostLedger.actual).where(
                    CostLedger.project_id == episode.project_id
                )
            )).all()
            spent = sum(float(actual if actual is not None else estimated) for estimated, actual in costs)
            outputs = [
                {
                    "renderJobId": r.id,
                    "kind": r.kind,
                    "status": r.status,
                    "outputUrl": r.output_url,
                }
                for r in renders
                if r.output_url
            ]
            results.append(
                {
                    **_episode_view(episode),
                    "specId": spec.id if spec else None,
                    "runStatus": run.status if run else None,
                    "outputs": outputs,
                    "totalCost": spent,
                    "status": "ready" if outputs else "pending",
                }
            )
        return results


__all__ = [
    "SeriesError",
    "anchors_for_series",
    "batch_export",
    "batch_generate",
    "create_episode",
    "create_prop",
    "create_series",
    "get_series",
    "list_series",
    "reuse_context",
]
