"""系列化生产服务（M6 / FR-12）：系列 → 剧集 → VideoProject 三级管理、
跨集视觉锚点复用、按集批量生成与导出（ADR-9）。

规则：
- 系列持有统一画风与资产库；剧集只独立分镜，角色/场景/画风锚点来自系列共享真相。
- 批量生成只为已有 APPROVED 规格的剧集创建 WorkflowRun，逐镜/逐格审批门不变。
- 批量导出只读聚合每集已有产物与消耗并复制真实文件到导出目录，不重新生成、不改写规格快照。
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse
from uuid import uuid4

from sqlalchemy import select

from ...config import load_settings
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


def _safe_segment(value: str, max_len: int = 64) -> str:
    """把 id / jobId 收敛成安全目录与文件名片段。"""
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value).strip()).strip("._-")
    return (cleaned or "unnamed")[:max_len]


def _ratio_segment(aspect_ratio: str) -> str:
    """FR-12.4 多比例输出：每个比例一个独立导出目录。"""
    return {"16:9": "16x9", "9:16": "9x16"}.get(aspect_ratio, _safe_segment(aspect_ratio))


def _field(item: dict, *names: str) -> object:
    """兼容 Pydantic by_alias 快照的 camelCase 与 snake_case 字段。"""
    for name in names:
        value = item.get(name)
        if value not in (None, ""):
            return value
    return None


def _local_artifact_path(url: str | None) -> Path | None:
    """把产物 URL 解析为真实本地文件；mock:// / http(s):// 不是本地产物。"""
    if not url:
        return None
    if url.startswith("file://"):
        raw = unquote(urlparse(url).path)
        if re.match(r"^/[A-Za-z]:", raw):  # Windows file:///C:/...
            raw = raw[1:]
        path = Path(raw)
    elif url.startswith(("mock://", "http://", "https://")):
        return None
    else:
        path = Path(unquote(url))
        if not path.is_absolute():
            path = Path.cwd() / path
    return path if path.is_file() else None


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


async def validate_series_consistency(series_id: str) -> dict:
    """跨集一致性校验（FR-12 验收）：画风统一、角色形象锚点一致、身份板不重复生成。

    只读检查系列内已有 APPROVED 规格的剧集；不修改规格快照，不重新生成资产。
    consistent 只由 error 级检查决定；warning 表示覆盖不足（缺少已批准规格）。
    """
    async with get_session() as session:
        series = await session.get(Series, series_id)
        if series is None:
            raise SeriesError(f"series '{series_id}' not found")
        series_style = str(series.style or "").strip()
        episodes = (
            await session.execute(
                select(Episode).where(Episode.series_id == series_id).order_by(Episode.index)
            )
        ).scalars().all()

        episode_reports: list[dict] = []
        for episode in episodes:
            spec = (
                await session.execute(
                    select(SpecVersion)
                    .where(
                        SpecVersion.project_id == episode.project_id,
                        SpecVersion.status == "APPROVED",
                    )
                    .order_by(SpecVersion.created_at.desc())
                )
            ).scalars().first()
            bible = (spec.story_bible_json or {}) if spec else {}
            characters: list[dict] = []
            for raw in bible.get("characters") or []:
                if not isinstance(raw, dict):
                    continue
                characters.append(
                    {
                        "id": str(raw.get("id") or ""),
                        "name": str(raw.get("name") or ""),
                        "appearance": str(_field(raw, "appearance") or ""),
                        "costume": str(_field(raw, "costume") or ""),
                        "referenceImageUrl": str(
                            _field(raw, "referenceImageUrl", "reference_image_url") or ""
                        ),
                    }
                )
            episode_reports.append(
                {
                    **_episode_view(episode),
                    "specId": spec.id if spec else None,
                    "style": str(bible.get("style") or "") if spec else None,
                    "characters": characters,
                }
            )

        character_ids = sorted(
            {c["id"] for report in episode_reports for c in report["characters"] if c["id"]}
        )
        assets: list[CharacterAsset] = []
        if character_ids:
            assets = (
                await session.execute(
                    select(CharacterAsset)
                    .where(
                        CharacterAsset.character_id.in_(character_ids),
                        CharacterAsset.superseded_by_id.is_(None),
                    )
                    .order_by(
                        CharacterAsset.character_id,
                        CharacterAsset.kind,
                        CharacterAsset.version.desc(),
                    )
                )
            ).scalars().all()

    checks: list[dict] = []

    def add_check(
        code: str,
        passed: bool,
        message: str,
        episodes: list[int],
        severity: str = "error",
        **details: object,
    ) -> None:
        checks.append(
            {
                "code": code,
                "passed": bool(passed),
                "severity": severity,
                "message": message,
                "episodes": episodes,
                **details,
            }
        )

    checked = [report for report in episode_reports if report["specId"]]
    unverified = [report["index"] for report in episode_reports if not report["specId"]]

    style_mismatches = [
        {"episode": report["index"], "style": report["style"]}
        for report in checked
        if (report["style"] or "").strip() != series_style
    ]
    add_check(
        "style_match",
        not style_mismatches,
        "各集故事圣经画风须与系列统一画风一致",
        [item["episode"] for item in style_mismatches],
        expected=series_style,
        mismatches=style_mismatches,
    )

    sets_by_episode = {
        report["index"]: {c["id"] for c in report["characters"] if c["id"]} for report in checked
    }
    expected_characters = set().union(*sets_by_episode.values()) if sets_by_episode else set()
    character_set_drift = [
        {"episode": index, "missing": sorted(expected_characters - ids)}
        for index, ids in sets_by_episode.items()
        if ids != expected_characters
    ]
    add_check(
        "character_set_match",
        not character_set_drift,
        "同一系列各集主角角色集合须一致",
        [item["episode"] for item in character_set_drift],
        expected=sorted(expected_characters),
        mismatches=character_set_drift,
    )

    latest_assets: dict[tuple[str, str], CharacterAsset] = {}
    for asset in assets:
        latest_assets.setdefault((asset.character_id, asset.kind), asset)
    shared_images: dict[str, str] = {}
    for (character_id, kind), asset in latest_assets.items():
        if kind in ("identity_board", "three_view") and asset.image_url:
            shared_images.setdefault(character_id, asset.image_url)

    anchor_drift: list[dict] = []
    for report in checked:
        for character in report["characters"]:
            shared = shared_images.get(character["id"])
            actual = character["referenceImageUrl"]
            if shared and actual and actual != shared:
                anchor_drift.append(
                    {
                        "episode": report["index"],
                        "characterId": character["id"],
                        "reason": "角色 referenceImageUrl 未使用系列级身份板/三视图",
                        "expected": shared,
                        "actual": actual,
                    }
                )
    signatures: dict[str, dict[int, tuple[str, str, str]]] = {}
    for report in checked:
        for character in report["characters"]:
            if not character["id"]:
                continue
            signatures.setdefault(character["id"], {})[report["index"]] = (
                character["appearance"],
                character["costume"],
                character["referenceImageUrl"],
            )
    for character_id, by_episode in signatures.items():
        if len(by_episode) < 2 or len(set(by_episode.values())) < 2:
            continue
        anchor_drift.append(
            {
                "episode": min(by_episode),
                "episodes": sorted(by_episode),
                "characterId": character_id,
                "reason": "角色五官/发型/服饰或参考图跨集不一致",
                "values": {str(index): list(signature) for index, signature in by_episode.items()},
            }
        )
    add_check(
        "character_anchor_match",
        not anchor_drift,
        "主角形象锚点（外貌/服饰/参考图）跨集须一致且绑定系列资产",
        sorted({item["episode"] for item in anchor_drift}),
        mismatches=anchor_drift,
    )

    duplicate_assets: list[dict] = []
    for (character_id, kind), asset in latest_assets.items():
        if kind not in ("identity_board", "three_view"):
            continue
        active = [
            row
            for row in assets
            if row.character_id == character_id
            and row.kind == kind
            and row.superseded_by_id is None
            and row.image_url
        ]
        if len(active) > 1:
            duplicate_assets.append(
                {"characterId": character_id, "kind": kind, "activeCount": len(active)}
            )
    add_check(
        "no_duplicate_identity_board",
        not duplicate_assets,
        "身份板/三视图须系列内复用，不得逐集重复生成",
        [],
        mismatches=duplicate_assets,
    )

    if len(checked) < 2:
        add_check(
            "coverage",
            True,
            "已批准规格不足两集，跨集对比不充分",
            [],
            severity="warning",
            checkedEpisodes=[report["index"] for report in checked],
            unverifiedEpisodes=unverified,
        )
    elif unverified:
        add_check(
            "coverage",
            True,
            f"{len(unverified)} 集尚无已批准规格，未参与一致性对比",
            unverified,
            severity="warning",
            checkedEpisodes=[report["index"] for report in checked],
            unverifiedEpisodes=unverified,
        )

    issues = [check for check in checks if not check["passed"]]
    return {
        "seriesId": series_id,
        "style": series_style,
        "consistent": not issues,
        "verified": len(checked) >= 2,
        "checkedEpisodes": [report["index"] for report in checked],
        "unverifiedEpisodes": unverified,
        "episodes": episode_reports,
        "checks": checks,
        "issues": issues,
        "warnings": [check for check in checks if check["severity"] == "warning"],
        "checkedAt": _now(),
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


async def batch_export(series_id: str, aspect_ratio: str = "16:9") -> list[dict]:
    """按集导出真实产物，落盘到 <export_output_dir>/<系列>/<比例>/。

    目录约定（与 media/renders 一致，由 WORKER_EXPORT_OUTPUT_DIR 指定根）：
      <root>/<series>/<16x9|9x16>/manifest.json         全系列导出清单 + 一致性摘要
      <root>/<series>/<16x9|9x16>/episode-NN/episode.json  单集清单
      <root>/<series>/<16x9|9x16>/episode-NN/<真实文件>     从 RenderJob.outputUrl 复制

    只读聚合已有产物与消耗，不重新生成；mock:// 与远程 URL 不是本地产物，记 skipped。
    """
    if aspect_ratio not in ("16:9", "9:16"):
        raise SeriesError(f"unsupported aspect ratio '{aspect_ratio}'")

    consistency = await validate_series_consistency(series_id)  # 不存在则抛 SeriesError
    settings = load_settings()
    export_root = Path(settings.export_output_dir)
    run_dir = export_root / _safe_segment(series_id) / _ratio_segment(aspect_ratio)

    async with get_session() as session:
        series = await session.get(Series, series_id)
        episodes = (
            await session.execute(
                select(Episode).where(Episode.series_id == series_id).order_by(Episode.index)
            )
        ).scalars().all()
        series_title = series.title if series else series_id
        series_style = series.style if series else ""
        items: list[dict] = []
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
            costs = (
                await session.execute(
                    select(CostLedger.estimated, CostLedger.actual).where(
                        CostLedger.project_id == episode.project_id
                    )
                )
            ).all()
            spent = sum(
                float(actual if actual is not None else estimated) for estimated, actual in costs
            )
            outputs = [
                {
                    "renderJobId": render.id,
                    "kind": render.kind,
                    "status": render.status,
                    "outputUrl": render.output_url,
                }
                for render in renders
                if render.output_url
            ]
            items.append(
                {
                    **_episode_view(episode),
                    "specId": spec.id if spec else None,
                    "runStatus": run.status if run else None,
                    "outputs": outputs,
                    "totalCost": spent,
                    "status": "ready" if outputs else "pending",
                }
            )

    # 导出目录由本功能独占，重建以保证每次导出是干净快照（幂等）。
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    exported_at = _now()
    consistency_by_episode = {
        report["index"]: report for report in consistency["episodes"]
    }

    results: list[dict] = []
    for item in items:
        episode_dir = run_dir / f"episode-{item['index']:02d}"
        episode_dir.mkdir(parents=True, exist_ok=True)
        artifacts: list[dict] = []
        for output in item["outputs"]:
            source = _local_artifact_path(output["outputUrl"])
            if source is None:
                artifacts.append(
                    {
                        **output,
                        "exportStatus": "skipped",
                        "reason": "非本地产物（mock/远程），不落盘",
                    }
                )
                continue
            target = episode_dir / f"{_safe_segment(output['renderJobId'])}{source.suffix or '.bin'}"
            try:
                shutil.copy2(source, target)
            except OSError as exc:
                artifacts.append({**output, "exportStatus": "failed", "reason": str(exc)})
                continue
            artifacts.append(
                {
                    **output,
                    "exportStatus": "exported",
                    "path": str(target.resolve()),
                    "relativePath": target.relative_to(export_root).as_posix(),
                    "sizeBytes": target.stat().st_size,
                }
            )

        episode_report = consistency_by_episode.get(item["index"], {})
        episode_manifest = {
            "seriesId": series_id,
            "episodeId": item["id"],
            "index": item["index"],
            "title": item["title"],
            "projectId": item["projectId"],
            "specId": item["specId"],
            "runStatus": item["runStatus"],
            "aspectRatio": aspect_ratio,
            "totalCost": item["totalCost"],
            "consistency": {
                "checked": episode_report.get("specId") is not None,
                "style": episode_report.get("style"),
                "characterCount": len(episode_report.get("characters") or []),
            },
            "artifacts": artifacts,
            "exportedAt": exported_at,
        }
        episode_manifest_path = episode_dir / "episode.json"
        episode_manifest_path.write_text(
            json.dumps(episode_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        exported_count = sum(
            1 for artifact in artifacts if artifact["exportStatus"] == "exported"
        )
        results.append(
            {
                **item,
                "artifacts": artifacts,
                "exportedCount": exported_count,
                "exportPath": str(episode_manifest_path.resolve()),
            }
        )

    manifest = {
        "seriesId": series_id,
        "title": series_title,
        "style": series_style,
        "aspectRatio": aspect_ratio,
        "exportedAt": exported_at,
        "outputDir": str(run_dir.resolve()),
        "consistency": {
            "consistent": consistency["consistent"],
            "verified": consistency["verified"],
            "checkedEpisodes": consistency["checkedEpisodes"],
            "unverifiedEpisodes": consistency["unverifiedEpisodes"],
            "checks": consistency["checks"],
            "issues": consistency["issues"],
        },
        "episodes": [
            {
                "index": item["index"],
                "episodeId": item["id"],
                "title": item["title"],
                "manifest": f"episode-{item['index']:02d}/episode.json",
                "exportedCount": item["exportedCount"],
                "status": item["status"],
            }
            for item in results
        ],
        "artifactCount": sum(item["exportedCount"] for item in results),
    }
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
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
    "validate_series_consistency",
]
