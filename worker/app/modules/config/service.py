"""配置持久化服务（决策 #36）：provider 选择与自定义协议落库，重启恢复。

Provider 选择存 ProviderSelection 表（按 role 唯一）；自定义协议存 ModelProtocol 表。
worker lifespan 启动时从 DB 恢复，实现「填 URL + Key → 直接用 → 下次还在」。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from ...db import get_session
from ...models import ModelProtocol, ProviderSelection


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def save_provider_selection(
    role: str,
    provider_id: str,
    model: str | None,
    base_url: str | None,
    api_key_ref: str | None,
) -> dict:
    """持久化某角色的 provider 选择（按 role 幂等覆盖）。"""
    async with get_session() as session:
        existing = await session.scalar(
            select(ProviderSelection).where(ProviderSelection.role == role)
        )
        if existing is not None:
            existing.provider_id = provider_id
            existing.model = model
            existing.base_url = base_url
            existing.api_key_ref = api_key_ref
            existing.updated_at = _now()
            row = existing
        else:
            row = ProviderSelection(
                id=f"sel:{role}",
                role=role,
                provider_id=provider_id,
                model=model,
                base_url=base_url,
                api_key_ref=api_key_ref,
                updated_at=_now(),
            )
            session.add(row)
        await session.commit()
        return {
            "role": row.role,
            "providerId": row.provider_id,
            "model": row.model,
            "baseUrl": row.base_url,
            "apiKeyRef": row.api_key_ref,
        }


async def load_provider_selections() -> list[dict]:
    """读取全部持久化的 provider 选择（供启动恢复）。"""
    async with get_session() as session:
        rows = (await session.execute(select(ProviderSelection))).scalars().all()
        return [
            {
                "role": r.role,
                "providerId": r.provider_id,
                "model": r.model,
                "baseUrl": r.base_url,
                "apiKeyRef": r.api_key_ref,
            }
            for r in rows
        ]


async def save_custom_protocol(descriptor: dict) -> None:
    """持久化自定义协议到 ModelProtocol 表（幂等：同 id 覆盖）。"""
    async with get_session() as session:
        existing = await session.get(ModelProtocol, descriptor["id"])
        if existing is not None:
            existing.name = descriptor.get("name", existing.name)
            existing.base_url = descriptor.get("baseUrl", existing.base_url)
            existing.auth_scheme = descriptor.get("authScheme", existing.auth_scheme)
            existing.request_mapping = descriptor.get("requestMapping", {})
            existing.response_mapping = descriptor.get("responseMapping", {})
            existing.capabilities = descriptor.get("capabilities", {})
            existing.pricing = descriptor.get("pricing")
            existing.updated_at = _now()
        else:
            row = ModelProtocol(
                id=descriptor["id"],
                name=descriptor.get("name", ""),
                mode=descriptor.get("mode", "custom"),
                base_url=descriptor.get("baseUrl", ""),
                auth_scheme=descriptor.get("authScheme", "bearer"),
                request_mapping=descriptor.get("requestMapping", {}),
                response_mapping=descriptor.get("responseMapping", {}),
                capabilities=descriptor.get("capabilities", {}),
                pricing=descriptor.get("pricing"),
                created_at=_now(),
                updated_at=_now(),
            )
            session.add(row)
        await session.commit()


async def load_custom_protocols() -> list[dict]:
    """读取持久化的自定义协议（供启动恢复）。"""
    async with get_session() as session:
        rows = (
            await session.execute(select(ModelProtocol).where(ModelProtocol.mode == "custom"))
        ).scalars().all()
        return [
            {
                "id": r.id,
                "name": r.name,
                "mode": r.mode,
                "baseUrl": r.base_url,
                "authScheme": r.auth_scheme,
                "requestMapping": r.request_mapping,
                "responseMapping": r.response_mapping,
                "capabilities": r.capabilities,
                "pricing": r.pricing,
            }
            for r in rows
        ]


async def delete_custom_protocol(protocol_id: str) -> bool:
    """删除持久化的自定义协议。"""
    async with get_session() as session:
        row = await session.get(ModelProtocol, protocol_id)
        if row is None:
            return False
        await session.delete(row)
        await session.commit()
        return True
