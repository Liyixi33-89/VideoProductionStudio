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


def load_settings() -> Settings:
    return Settings(
        host=os.getenv("WORKER_HOST", "127.0.0.1"),
        port=int(os.getenv("WORKER_PORT", "4101")),
        database_url=os.getenv("WORKER_DATABASE_URL", "sqlite+aiosqlite:///./data/dev.db"),
        cors_origins=os.getenv("WORKER_CORS_ORIGINS", "*"),
    )
