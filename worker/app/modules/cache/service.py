"""生成缓存服务（迭代一 FR-20）：命中不扣费，账本记 cacheHit。

cacheKey = hash(prompt + refImages + params + model)；命中返回既有产物并递增 hitCount。
资产版本更新时调用方需失效关联缓存（invalidate）。

真实接入点：在 provider adapter 的 submit 前调用 lookup_cache()，
命中则直接返回既有 assetUrl 并写 cacheHit 到 CostLedger，跳过真实生成。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import select

from ...db import get_session
from ...models import GenerationCache


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def compute_cache_key(prompt: str, ref_images: list[str], params: dict, model: str) -> str:
    """计算缓存键：prompt + 参考图 + 参数 + 模型 的稳定哈希。"""
    payload = json.dumps(
        {"prompt": prompt, "refImages": sorted(ref_images), "params": params, "model": model},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


async def lookup_cache(cache_key: str) -> dict | None:
    """命中则返回缓存视图并递增 hitCount；未命中返回 None。"""
    async with get_session() as session:
        row = await session.scalar(
            select(GenerationCache).where(GenerationCache.cache_key == cache_key)
        )
        if row is None:
            return None
        row.hit_count += 1
        await session.commit()
        return _cache_to_view(row)


async def put_cache(cache_key: str, asset_url: str, expires_at: str | None = None) -> dict:
    """写入缓存（幂等：同 key 覆盖 assetUrl）。"""
    async with get_session() as session:
        row = await session.scalar(
            select(GenerationCache).where(GenerationCache.cache_key == cache_key)
        )
        if row is None:
            row = GenerationCache(
                id=f"cache:{cache_key[:16]}",
                cache_key=cache_key,
                asset_url=asset_url,
                hit_count=0,
                expires_at=expires_at,
                created_at=_now(),
            )
            session.add(row)
        else:
            row.asset_url = asset_url
            row.expires_at = expires_at
        await session.commit()
        return _cache_to_view(row)


async def invalidate_cache(cache_key: str) -> bool:
    """手动失效：删除缓存条目。"""
    async with get_session() as session:
        row = await session.scalar(
            select(GenerationCache).where(GenerationCache.cache_key == cache_key)
        )
        if row is None:
            return False
        await session.delete(row)
        await session.commit()
        return True


def _cache_to_view(row: GenerationCache) -> dict:
    return {
        "id": row.id,
        "cacheKey": row.cache_key,
        "assetUrl": row.asset_url,
        "hitCount": row.hit_count,
        "expiresAt": row.expires_at,
        "createdAt": row.created_at,
    }
