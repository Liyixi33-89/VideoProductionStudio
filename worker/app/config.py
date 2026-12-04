"""Worker 配置：环境变量驱动，桌面端由 Electron 主进程注入。"""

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
    # LLM 接入（Anthropic 兼容协议，M1 对话收敛）
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    render_output_dir: str = "./data/renders"  # 真实排版渲染输出目录


def load_settings() -> Settings:
    return Settings(
        host=os.getenv("WORKER_HOST", "127.0.0.1"),
        port=int(os.getenv("WORKER_PORT", "4101")),
        database_url=os.getenv("WORKER_DATABASE_URL", "sqlite+aiosqlite:///./data/dev.db"),
        cors_origins=os.getenv("WORKER_CORS_ORIGINS", "*"),
        llm_base_url=os.getenv("ANTHROPIC_BASE_URL", ""),
        llm_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        llm_model=os.getenv("ANTHROPIC_MODEL", ""),
        render_output_dir=os.getenv("WORKER_RENDER_OUTPUT_DIR", "./data/renders"),
    )
