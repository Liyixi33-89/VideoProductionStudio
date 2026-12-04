"""M4 合成与导出服务：短剧成片合成 + SRT 字幕 + TTS 旁白。

流程（对应 architecture.md §6.3 / FR-8 / FR-8.5）：
  1. 从 APPROVED 规格读 ShotList（含 dialogue 台词）。
  2. 按 shot order 排序已生成的视频片段（VideoClip）。
  3. TTS 旁白：逐句拆分台词，经 mock_tts_port 配音（固定声线，FR-8.5.1）。
  4. 按台词与镜头时长推算 SRT 时间轴（FR-8.2）。
  5. 合成（mock 输出成片 URL）→ 落 RenderJob + 消耗记账。

视频片段来自 video Provider（file:// 真实资产）时，用媒体引擎真实合成 MP4；
素材仍是 mock:// 占位时保留 mock 输出，方便无 Key 的开发冒烟。SRT 始终真实生成。
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from ...config import Settings, load_settings
from ...db import get_session
from ...models import CostLedger, RenderJob, SpecVersion, VideoClip
from ..media.service import compose_slideshow, resolve_media_path
from ..production.service import build_media_config
from ..protocols.mock import mock_tts_port
from ..translation.service import get_translation


class ComposeError(ValueError):
    """合成失败：规格不存在/未审批/无视频片段。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _format_srt_timestamp(seconds: float) -> str:
    """秒 → SRT 时间戳 HH:MM:SS,mmm。"""
    ms = int(round(seconds * 1000))
    h, rem = divmod(ms, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _build_srt(shots: list[dict], clips: list[VideoClip]) -> str:
    """按台词与镜头时长推算 SRT 时间轴（FR-8.2）。"""
    clip_by_shot = {c.shot_id: c for c in clips}
    blocks: list[str] = []
    cursor = 0.0
    index = 1

    for shot in shots:
        shot_id = shot.get("id")
        clip = clip_by_shot.get(shot_id)
        duration = float(shot.get("durationSec") or (clip.duration_sec if clip else 4.0))
        dialogue = (shot.get("dialogue") or "").strip()
        if dialogue:
            start = cursor
            end = cursor + duration
            blocks.append(
                f"{index}\n{_format_srt_timestamp(start)} --> {_format_srt_timestamp(end)}\n{dialogue}\n"
            )
            index += 1
        cursor += duration

    return "\n".join(blocks)


async def _compose_render(
    spec_id: str,
    shots: list[dict],
    clips: list[VideoClip],
    srt: str,
    settings: Settings | None = None,
) -> tuple[str, str | None, str | None]:
    """真实素材 → FFmpeg MP4；mock 素材 → 保留 mock URL（含降级说明）。"""
    mock_url = f"mock://compose/{spec_id}.mp4"
    clip_by_shot = {clip.shot_id: clip for clip in clips}
    urls: list[str] = []
    durations: list[float] = []
    for shot in shots:
        clip = clip_by_shot.get(shot.get("id"))
        if clip is None or not clip.url:
            continue
        urls.append(clip.url)
        durations.append(float(shot.get("durationSec") or clip.duration_sec or 4.0))

    if not urls or any(resolve_media_path(url) is None for url in urls):
        return mock_url, "视频片段仍为 mock:// 占位或缺失；未执行 FFmpeg 合成", None

    media = build_media_config(settings or load_settings())
    result = await compose_slideshow(
        urls,
        durations,
        media,
        idem_key=f"{spec_id}:compose",
        srt_text=srt or None,
    )
    safe_key = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{spec_id}:compose")
    srt_path = str(Path(media.output_dir) / f"{safe_key}.srt")
    return result["outputUrl"], result.get("degradeReason"), srt_path if srt else None


async def compose_video(
    spec_id: str,
    language: str | None = None,
    settings: Settings | None = None,
) -> dict:
    """合成短剧成片：TTS 旁白 + SRT 字幕 + 合成落库。

    language 非空时取该语言译文（需先生成）用于 SRT 与 TTS（FR-12.5）。
    返回 { renderJobId, outputUrl, srt, narrationUrls, language, translationId }。
    """
    async with get_session() as session:
        spec = await session.get(SpecVersion, spec_id)
        if spec is None:
            raise ComposeError(f"spec '{spec_id}' not found")
        if spec.status != "APPROVED":
            raise ComposeError(f"spec '{spec_id}' must be APPROVED")
        if not spec.shot_list_json:
            raise ComposeError(f"spec '{spec_id}' has no shotList")

        shots = spec.shot_list_json.get("shots", [])
        # FR-12.5：目标语言译文不改写源规格，合成时覆盖到对白视图
        translation = await get_translation(spec_id, language) if language else None
        if language and translation is None:
            raise ComposeError(
                f"no {language} translation for spec '{spec_id}'; generate translations first"
            )
        localized_shots = shots
        if translation:
            translated = translation["shots"]
            localized_shots = [
                {**shot, "dialogue": translated[shot["id"]]}
                if shot.get("id") in translated else shot
                for shot in shots
            ]

        # 已生成的视频片段（按 shot_id 索引）
        clips = (
            await session.execute(
                select(VideoClip).where(VideoClip.id.like(f"{spec_id}:%"))
            )
        ).scalars().all()

        if not clips:
            raise ComposeError(f"spec '{spec_id}' has no video clips")

        # 释放读事务，避免 TTS 独立 session 写入时 SQLite 锁冲突
        await session.commit()

        # TTS 旁白：逐句配音（固定声线映射，FR-8.5.1）
        narration_urls: list[str] = []
        voice_id = "voice-narrator"
        for shot in localized_shots:
            dialogue = (shot.get("dialogue") or "").strip()
            if not dialogue:
                continue
            idem_key = f"{spec_id}:{shot.get('id')}:tts"
            req = _tts_request(dialogue, voice_id, idem_key, language)
            job = await mock_tts_port.submit(req)
            await mock_tts_port.poll(job.job_id)
            job = await mock_tts_port.poll(job.job_id)
            if job.status.value == "done" and job.result_url:
                narration_urls.append(job.result_url)

        # SRT 字幕（目标语言译文）
        srt = _build_srt(localized_shots, clips)

        # 合成：真实片段走 FFmpeg，mock 片段保留 mock URL
        render_id = f"{spec_id}:compose:v1"
        output_url, compose_degrade, srt_path = await _compose_render(
            spec_id, localized_shots, clips, srt, settings=settings
        )
        now = _now()

        row = RenderJob(
            id=render_id,
            project_id=spec.project_id,
            kind="video",
            status="done",
            output_url=output_url,
            created_at=now,
        )
        session.add(row)

        # 合成消耗记账（TTS + compose，简化统一记一笔）
        ledger = CostLedger(
            id=f"cost:{render_id}",
            run_id=spec_id,
            project_id=spec.project_id,
            shot_id=None,
            kind="compose",
            estimated=float(len(narration_urls) * 0.01),
            actual=float(len(narration_urls) * 0.01),
            currency="USD",
            created_at=now,
        )
        session.add(ledger)

        await session.commit()
        return {
            "renderJobId": render_id,
            "outputUrl": output_url,
            "srt": srt,
            "narrationUrls": narration_urls,
            "language": language,
            "translationId": translation["id"] if translation else None,
            "srtPath": srt_path,
            "degradeReason": compose_degrade,
        }


def _tts_request(
    text: str,
    voice_id: str,
    idem_key: str,
    language: str | None = None,
) -> object:
    from ...contracts.protocols import TTSRequest

    return TTSRequest(text=text, voiceId=voice_id, language=language, idemKey=idem_key)
