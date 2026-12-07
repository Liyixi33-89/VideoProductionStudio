"""M6 验收回归：跨集一致性校验 + 真实批量导出产物落盘。"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.db import dispose_engine, get_session, init_engine, init_schema
from app.main import create_app
from app.models import CharacterAsset, Episode, RenderJob, Series, SpecVersion, VideoProject

SERIES_ID = "series:m6"
HERO_ID = "char:hero"


def _bible(project_id: str, *, style: str, appearance: str, reference_url: str) -> dict:
    return {
        "id": f"bible:{project_id}",
        "projectId": project_id,
        "seriesId": SERIES_ID,
        "version": 1,
        "logline": "同一系列的两集",
        "genre": "短剧",
        "style": style,
        "characters": [
            {
                "id": HERO_ID,
                "name": "主角",
                "description": "系列主角",
                "appearance": appearance,
                "costume": "红色外套",
                "referenceImageUrl": reference_url,
            }
        ],
        "locations": [],
        "constraints": [],
    }


@pytest.fixture
async def m6_env(tmp_path, monkeypatch):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'm6.db'}",
        export_output_dir=str(tmp_path / "exports"),
        media_output_dir=str(tmp_path / "media"),
    )
    monkeypatch.setenv("WORKER_EXPORT_OUTPUT_DIR", settings.export_output_dir)
    init_engine(settings)
    await init_schema()

    hero_image = tmp_path / "media" / "hero-identity.png"
    hero_image.parent.mkdir(parents=True, exist_ok=True)
    hero_image.write_bytes(b"hero-identity-board")
    hero_url = hero_image.as_uri()

    clip = tmp_path / "media" / "ep01.mp4"
    clip.write_bytes(b"real-mp4-bytes")

    async with get_session() as session:
        session.add(
            Series(
                id=SERIES_ID,
                title="测试系列",
                genre="短剧",
                style="anime-clean",
                status="drafting",
                created_at="2026-01-01T00:00:00+00:00",
                updated_at="2026-01-01T00:00:00+00:00",
            )
        )
        for index in (1, 2):
            project_id = f"ep:{SERIES_ID}:{index:02d}"
            session.add(
                VideoProject(
                    id=project_id,
                    source_text="梗概",
                    status="APPROVED",
                    created_at="2026-01-01T00:00:00+00:00",
                    updated_at="2026-01-01T00:00:00+00:00",
                )
            )
            session.add(
                Episode(
                    id=f"episode:{SERIES_ID}:{index:02d}",
                    series_id=SERIES_ID,
                    index=index,
                    title=f"第{index}集",
                    synopsis="梗概",
                    project_id=project_id,
                    status="ready",
                    created_at="2026-01-01T00:00:00+00:00",
                )
            )
            session.add(
                SpecVersion(
                    id=f"spec:{index}",
                    project_id=project_id,
                    version=1,
                    kind="story_bible",
                    story_bible_json=_bible(
                        project_id,
                        style="anime-clean",
                        appearance="黑色短发、圆眼",
                        reference_url=hero_url,
                    ),
                    status="APPROVED",
                    approved_at="2026-01-01T00:00:00+00:00",
                    created_at="2026-01-01T00:00:00+00:00",
                )
            )
        session.add(
            CharacterAsset(
                id="asset:hero:identity:1",
                character_id=HERO_ID,
                series_id=SERIES_ID,
                kind="identity_board",
                version=1,
                prompt="hero identity",
                ref_images=[],
                image_url=hero_url,
                protocol_id="mock",
                model_id="mock",
                created_at="2026-01-01T00:00:00+00:00",
            )
        )
        session.add(
            RenderJob(
                id="render:ep01",
                project_id=f"ep:{SERIES_ID}:01",
                kind="video",
                status="done",
                output_url=str(clip),
                created_at="2026-01-01T00:00:00+00:00",
            )
        )
        session.add(
            RenderJob(
                id="render:ep02",
                project_id=f"ep:{SERIES_ID}:02",
                kind="video",
                status="done",
                output_url="mock://asset/ep02",
                created_at="2026-01-01T00:00:00+00:00",
            )
        )
        await session.commit()

    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, settings, tmp_path
    await dispose_engine()


@pytest.mark.asyncio
async def test_consistency_passes_when_series_anchors_are_shared(m6_env):
    client, _, _ = m6_env
    response = await client.get(f"/series/{SERIES_ID}/consistency")
    assert response.status_code == 200
    report = response.json()
    assert report["consistent"] is True
    assert report["verified"] is True
    assert [check["code"] for check in report["checks"]] == [
        "style_match",
        "character_set_match",
        "character_anchor_match",
        "no_duplicate_identity_board",
    ]
    assert report["issues"] == []
    assert report["warnings"] == []


@pytest.mark.asyncio
async def test_consistency_detects_style_anchor_drift_and_duplicate_identity_board(m6_env):
    client, _, tmp_path = m6_env
    async with get_session() as session:
        spec = await session.get(SpecVersion, "spec:2")
        bible = dict(spec.story_bible_json)
        bible["style"] = "cyberpunk-neon"
        character = dict(bible["characters"][0])
        character["appearance"] = "金色长发、方脸"
        character["referenceImageUrl"] = (tmp_path / "media" / "drift.png").as_uri()
        bible["characters"] = [character]
        spec.story_bible_json = bible
        session.add(
            CharacterAsset(
                id="asset:hero:identity:2",
                character_id=HERO_ID,
                series_id=SERIES_ID,
                kind="identity_board",
                version=2,
                prompt="drifted identity",
                ref_images=[],
                image_url=(tmp_path / "media" / "drift.png").as_uri(),
                protocol_id="mock",
                model_id="mock",
                created_at="2026-01-02T00:00:00+00:00",
            )
        )
        await session.commit()

    response = await client.get(f"/series/{SERIES_ID}/consistency")
    assert response.status_code == 200
    report = response.json()
    assert report["consistent"] is False
    codes = {issue["code"] for issue in report["issues"]}
    assert codes == {"style_match", "character_anchor_match", "no_duplicate_identity_board"}
    anchor = next(c for c in report["checks"] if c["code"] == "character_anchor_match")
    assert any(
        item["characterId"] == HERO_ID and 2 in item.get("episodes", [item.get("episode")])
        for item in anchor["mismatches"]
    )


@pytest.mark.asyncio
async def test_batch_export_writes_real_artifacts_and_manifest(m6_env):
    client, settings, tmp_path = m6_env
    response = await client.post(
        f"/series/{SERIES_ID}/batch",
        json={"action": "export", "aspectRatio": "9:16"},
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["index"] for item in items] == [1, 2]

    first = items[0]
    assert first["exportedCount"] == 1
    exported = first["artifacts"][0]
    assert exported["exportStatus"] == "exported"
    assert exported["relativePath"] == "series_m6/9x16/episode-01/render_ep01.mp4"
    target = Path(exported["path"])
    assert target.is_file()
    assert target.read_bytes() == b"real-mp4-bytes"
    assert Path(first["exportPath"]).is_file()

    second = items[1]
    assert second["exportedCount"] == 0
    assert second["artifacts"][0]["exportStatus"] == "skipped"

    run_dir = Path(settings.export_output_dir) / "series_m6" / "9x16"
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["seriesId"] == SERIES_ID
    assert manifest["aspectRatio"] == "9:16"
    assert manifest["artifactCount"] == 1
    assert manifest["consistency"]["consistent"] is True
    assert [ep["index"] for ep in manifest["episodes"]] == [1, 2]
    episode_manifest = json.loads(
        (run_dir / "episode-01" / "episode.json").read_text(encoding="utf-8")
    )
    assert episode_manifest["artifacts"][0]["sizeBytes"] == len(b"real-mp4-bytes")

    # 再次导出幂等：目录重建，不产生重复文件
    again = await client.post(
        f"/series/{SERIES_ID}/batch",
        json={"action": "export", "aspectRatio": "9:16"},
    )
    assert again.status_code == 200
    assert len(list((run_dir / "episode-01").glob("render_ep01*"))) == 1


@pytest.mark.asyncio
async def test_batch_export_rejects_unsupported_aspect_ratio(m6_env):
    client, _, _ = m6_env
    response = await client.post(
        f"/series/{SERIES_ID}/batch",
        json={"action": "export", "aspectRatio": "4:3"},
    )
    assert response.status_code == 400
    assert response.json()["error"] == "INVALID_BATCH_ACTION"
