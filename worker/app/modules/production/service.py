"""生成能力分层服务：三层 Provider 独立配置 + 可选视频生产方式规划。

关键点（架构决策）：
- 多模态理解 / 图像生成 / 视频生成是三种能力，各自独立配置，互不强制绑定。
- MediaEngine 不需要 API Key；图片合成视频不需要视频生成模型。
- 图生视频与图片合成视频是两条不同链路，按 mode 显式选择。
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from ...config import Settings
from ...contracts.production import (
    MediaEngineConfig,
    ProductionPlan,
    ProviderCapability,
    ProviderConfig,
    ProviderRole,
    VideoProductionMode,
)
from ..protocols.resolver import ProviderResolver

__all__ = [
    "build_media_config",
    "build_provider_configs",
    "media_engine_available",
    "plan_production",
    "resolve_ffmpeg_path",
]


def build_provider_configs(settings: Settings) -> dict[ProviderRole, ProviderConfig]:
    """从配置构造三个独立配置中心；密钥只保留引用名，不明文。"""
    return ProviderResolver(settings).configs()


def _bundled_ffmpeg_candidates() -> list[Path]:
    """随包分发的 ffmpeg-static（pnpm add -Dw ffmpeg-static 已下载二进制）。"""
    root = Path(__file__).resolve().parents[4]
    names = ("ffmpeg.exe", "ffmpeg", "ffmpeg-linux-x64", "ffmpeg-mac-x64")
    paths: list[Path] = []
    for base in (
        root / "node_modules" / "ffmpeg-static",
        root / "vendor",
    ):
        for name in names:
            paths.append(base / name)
    return paths


def resolve_ffmpeg_path(settings: Settings) -> str:
    """探测 ffmpeg：显式配置 > PATH > 随包 ffmpeg-static。"""
    configured = settings.media_ffmpeg_path.strip()
    if configured:
        if Path(configured).is_absolute():
            return configured
        found = shutil.which(configured)
        return found or configured

    for candidate in _bundled_ffmpeg_candidates():
        if candidate.is_file():
            return str(candidate.resolve())

    found = shutil.which("ffmpeg") or shutil.which("ffmpeg.exe")
    return found or "ffmpeg"


def build_media_config(settings: Settings) -> MediaEngineConfig:
    """媒体引擎独立配置：不含 API Key。"""
    return MediaEngineConfig(
        ffmpegPath=resolve_ffmpeg_path(settings),
        outputDir=settings.media_output_dir,
        allowMockFallback=settings.media_allow_mock_fallback,
    )


def media_engine_available(media: MediaEngineConfig) -> bool:
    """探测 ffmpeg 是否可用（PATH 名称或绝对路径）。"""
    candidate = media.ffmpeg_path
    if not candidate:
        return False
    if os.path.isabs(candidate) or Path(candidate).is_absolute():
        return Path(candidate).is_file()
    return shutil.which(candidate) is not None


def _has_capability(config: ProviderConfig, cap: ProviderCapability) -> bool:
    value = cap.value
    return any(getattr(item, "value", item) == value for item in config.capabilities)


def plan_production(
    mode: VideoProductionMode,
    configs: dict[ProviderRole, ProviderConfig],
    media: MediaEngineConfig,
    media_available: bool | None = None,
) -> ProductionPlan:
    """按生产方式规划链路与可行性，不把视频模型设为必选项。"""
    available = media_engine_available(media) if media_available is None else media_available
    video = configs[ProviderRole.video]
    llm = configs[ProviderRole.llm]
    used: list[str] = []
    if llm.enabled:
        used.append(llm.provider)

    if mode is VideoProductionMode.slideshow:
        steps = ["图片排序", "转场", "字幕/配音", "FFmpeg 编码"]
        requires_video_model = False
        feasible = available
        blocked = None if available else f"媒体引擎不可用：ffmpeg '{media.ffmpeg_path}' 未安装或未配置"
    elif mode is VideoProductionMode.image_to_video:
        steps = ["图片锚点", "图生视频", "媒体合并", "字幕/配音"]
        requires_video_model = True
        can_generate = video.enabled and _has_capability(video, ProviderCapability.image_to_video)
        feasible = can_generate and available
        if can_generate:
            used.append(video.provider)
        blocked = (
            None if feasible else
            ("未配置图生视频 Provider" if not can_generate else
             f"媒体引擎不可用：ffmpeg '{media.ffmpeg_path}' 未安装或未配置")
        )
    else:  # hybrid
        steps = ["关键镜头标记", "静态图合成", "关键镜头图生视频", "混合媒体合并", "字幕/配音"]
        requires_video_model = True
        can_generate = video.enabled and _has_capability(video, ProviderCapability.image_to_video)
        feasible = can_generate and available
        if can_generate:
            used.append(video.provider)
        blocked = (
            None if feasible else
            ("未配置图生视频 Provider" if not can_generate else
             f"媒体引擎不可用：ffmpeg '{media.ffmpeg_path}' 未安装或未配置")
        )

    return ProductionPlan(
        mode=mode,
        steps=steps,
        requiresVideoModel=requires_video_model,
        requiresMediaEngine=True,
        feasible=feasible,
        blockedReason=blocked,
        usedProviders=used,
    )
