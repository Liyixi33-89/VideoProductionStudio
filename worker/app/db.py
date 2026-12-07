"""SQLAlchemy 异步引擎与会话工厂。Python 是唯一业务数据所有者（ADR-8）。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from .config import Settings

_engine = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def init_engine(settings: Settings) -> None:
    """按配置创建引擎。SQLite 需确保父目录存在。"""
    global _engine, _session_factory
    url = settings.database_url
    if url.startswith("sqlite") and ":///" in url:
        path = url.split(":///", 1)[1]
        if path and path != ":memory:":
            import os

            parent = os.path.dirname(os.path.abspath(path))
            if parent:
                os.makedirs(parent, exist_ok=True)
    _engine = create_async_engine(url, echo=False)
    _session_factory = async_sessionmaker(_engine, expire_on_commit=False)

    # SQLite 启用 WAL：允许读写并发，避免「database is locked」
    if url.startswith("sqlite"):
        from sqlalchemy import event

        @event.listens_for(_engine.sync_engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):  # noqa: ANN001
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()


async def init_schema() -> None:
    """M0 用 create_all 建表；生产演进用 Alembic 迁移。

    轻量列迁移：create_all 不会 ALTER 已有表，故对「新增列」做幂等补列，
    避免老库缺列导致启动即 500（如 user_credentials.encrypted_key）。
    """
    assert _engine is not None, "init_engine() must be called first"
    from . import models  # noqa: F401  注册映射

    async with _engine.begin() as conn:
        await conn.run_sync(models.Base.metadata.create_all)
        await _apply_light_migrations(conn)


async def _apply_light_migrations(conn) -> None:
    """幂等补列：检测缺列则 ALTER TABLE ADD COLUMN（仅 SQLite）。"""
    from sqlalchemy import text

    url = str(_engine.url) if _engine is not None else ""
    if not url.startswith("sqlite"):
        return

    migrations: dict[str, dict[str, str]] = {
        "user_credentials": {
            "encrypted_key": "VARCHAR",
        },
    }

    for table, columns in migrations.items():
        # 读取现有列
        existing = set()
        result = await conn.execute(text(f"PRAGMA table_info({table})"))
        for row in result:
            existing.add(row[1])  # name 是第 2 列
        for col_name, col_type in columns.items():
            if col_name not in existing:
                await conn.execute(
                    text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}")
                )


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None


def session_factory() -> async_sessionmaker[AsyncSession]:
    assert _session_factory is not None, "init_engine() must be called first"
    return _session_factory


@asynccontextmanager
async def get_session() -> AsyncIterator[AsyncSession]:
    async with session_factory()() as session:
        yield session
