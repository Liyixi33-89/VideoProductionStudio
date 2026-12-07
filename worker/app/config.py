"""Worker 配置：环境变量驱动，桌面端由 Electron 主进程注入。

密钥只以「引用名」形式出现在查询接口；明文仅通过环境变量注入进程，
不落库、不进日志（tech-stack.md §4.3 / FR-1.5）。

三层能力各自独立，可同一家供应商也可分别接入：
- 多模态理解：LLM_PROVIDER / LLM_*（兼容 ANTHROPIC_* 旧变量）
- 图像生成/编辑/ControlNet：IMAGE_PROVIDER / IMAGE_*
- 图生视频/文生视频：VIDEO_PROVIDER / VIDEO_*
媒体处理引擎（ffmpeg）不需要 API Key，路径可自动探测随包分发的 ffmpeg-static。
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 4101
    # 默认 SQLite（桌面版）；服务端可切 postgresql+asyncpg
    database_url: str = "sqlite+aiosqlite:///./data/dev.db"
    cors_origins: str = "*"
    # ---- 多模态理解（LLM） ----
    llm_provider: str = "hy4-flash"  # 测试默认：腾讯 HY4 flash（OpenAI 兼容）
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    # ---- 图像生成 / 局部编辑 / 参考图 / ControlNet ----
    image_provider: str = ""
    image_model: str = ""
    image_base_url: str = ""
    image_api_key: str = ""
    # ---- 图生视频 / 文生视频 ----
    video_provider: str = ""
    video_model: str = ""
    video_base_url: str = ""
    video_api_key: str = ""
    # ---- 媒体引擎：无需 API Key ----
    media_ffmpeg_path: str = ""  # 空 = 自动探测 PATH / node_modules/ffmpeg-static
    media_output_dir: str = "./data/media"
    media_allow_mock_fallback: bool = False
    render_output_dir: str = "./data/renders"  # 真实排版渲染输出目录
    export_output_dir: str = "./data/exports"  # M6 批量导出产物落盘根目录


def _first_env(*names: str, default: str = "") -> str:
    """按优先级取第一个非空环境变量。"""
    for name in names:
        value = os.getenv(name, "").strip()
        if value:
            return value
    return default


def load_settings() -> Settings:
    # ANTHROPIC_* 旧变量只在 anthropic-compatible 下生效，避免覆盖测试默认 provider 的端点/模型。
    llm_provider = _first_env("LLM_PROVIDER", default="hy4-flash")
    legacy_anthropic = llm_provider == "anthropic-compatible"
    return Settings(
        host=os.getenv("WORKER_HOST", "127.0.0.1"),
        port=int(os.getenv("WORKER_PORT", "4101")),
        database_url=os.getenv("WORKER_DATABASE_URL", "sqlite+aiosqlite:///./data/dev.db"),
        cors_origins=os.getenv("WORKER_CORS_ORIGINS", "*"),
        # LLM：通用 LLM_* 优先；ANTHROPIC_* 仅作旧变量兼容
        llm_provider=llm_provider,
        llm_base_url=_first_env("LLM_BASE_URL") or (_first_env("ANTHROPIC_BASE_URL") if legacy_anthropic else ""),
        llm_api_key=_first_env("LLM_API_KEY") or (_first_env("ANTHROPIC_API_KEY") if legacy_anthropic else ""),
        llm_model=_first_env("LLM_MODEL") or (_first_env("ANTHROPIC_MODEL") if legacy_anthropic else ""),
        # 图像 / 视频：通用变量优先，其次按 provider 名取专用变量
        image_provider=os.getenv("IMAGE_PROVIDER", "").strip(),
        image_model=os.getenv("IMAGE_MODEL", "").strip(),
        image_base_url=os.getenv("IMAGE_BASE_URL", "").strip(),
        image_api_key=_first_env(
            "IMAGE_API_KEY",
            f"IMAGE_API_KEY_{os.getenv('IMAGE_PROVIDER', '').upper()}",
        ),
        video_provider=os.getenv("VIDEO_PROVIDER", "").strip(),
        video_model=os.getenv("VIDEO_MODEL", "").strip(),
        video_base_url=os.getenv("VIDEO_BASE_URL", "").strip(),
        video_api_key=_first_env(
            "VIDEO_API_KEY",
            f"VIDEO_API_KEY_{os.getenv('VIDEO_PROVIDER', '').upper()}",
        ),
        media_ffmpeg_path=os.getenv("WORKER_FFMPEG_PATH", "").strip(),
        media_output_dir=os.getenv("WORKER_MEDIA_OUTPUT_DIR", "./data/media"),
        media_allow_mock_fallback=os.getenv(
            "WORKER_ALLOW_MOCK_FALLBACK", "false"
        ).strip().lower() in {"1", "true", "yes", "on"},
        render_output_dir=os.getenv("WORKER_RENDER_OUTPUT_DIR", "./data/renders"),
        export_output_dir=os.getenv("WORKER_EXPORT_OUTPUT_DIR", "./data/exports"),
    )
