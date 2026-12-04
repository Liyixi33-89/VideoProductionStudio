"""用户凭证管理（FR-1.5）：worker 只存密钥引用，不明文落库。

架构（tech-stack.md §密钥存储）：
  TS 侧用 Electron safeStorage（Windows DPAPI）加密 API Key，得到密文；
  本服务只保存 `apiKeyRef`（引用标识），明文永不进入 worker / 数据库 / 事件 / 日志。

防线（FR-1.5 验收「日志与事件中找不到明文」）：
  save_credential 拒绝看起来像明文的 apiKeyRef（长度 > 64 或含明显 Key 前缀），
  强制调用方传入「引用标识」而非真实密钥。
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy import select

from ...db import get_session
from ...models import UserCredential


class CredentialError(ValueError):
    """凭证保存失败：引用非法（疑似明文）。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# 疑似明文 Key 的启发式：真实 API Key 通常长且无空格；引用应是短标识或 "ref:" 前缀
_PLAINTEXT_KEY_RE = re.compile(r"^(sk-|key-|AKIA|ghp_|xox[bap]-)", re.IGNORECASE)
_MAX_REF_LENGTH = 64


def _validate_ref(api_key_ref: str) -> None:
    """拒绝疑似明文 Key 的引用（FR-1.5 密钥 hygiene）。"""
    if not api_key_ref or not api_key_ref.strip():
        raise CredentialError("apiKeyRef must not be empty")
    ref = api_key_ref.strip()
    if len(ref) > _MAX_REF_LENGTH:
        raise CredentialError("apiKeyRef too long; looks like a plaintext key, use a reference instead")
    if _PLAINTEXT_KEY_RE.match(ref):
        raise CredentialError("apiKeyRef looks like a plaintext key; use a reference instead")


async def save_credential(
    protocol_id: str,
    api_key_ref: str,
    model_id: str,
) -> dict:
    """保存凭证引用（不明文）。幂等：同 protocol_id 覆盖。"""
    _validate_ref(api_key_ref)

    async with get_session() as session:
        existing = await session.scalar(
            select(UserCredential).where(UserCredential.protocol_id == protocol_id)
        )
        now = _now()
        if existing is not None:
            existing.api_key_ref = api_key_ref.strip()
            existing.model_id = model_id
            row = existing
        else:
            row = UserCredential(
                id=f"cred:{protocol_id}",
                protocol_id=protocol_id,
                api_key_ref=api_key_ref.strip(),
                model_id=model_id,
                created_at=now,
            )
            session.add(row)
        await session.commit()
        return _credential_to_view(row)


async def list_credentials() -> list[dict]:
    """凭证列表（投影，不含明文；apiKeyRef 本身就是引用）。"""
    async with get_session() as session:
        rows = (await session.execute(select(UserCredential))).scalars().all()
        return [_credential_to_view(r) for r in rows]


def _credential_to_view(row: UserCredential) -> dict:
    return {
        "id": row.id,
        "protocolId": row.protocol_id,
        "apiKeyRef": row.api_key_ref,  # 引用标识，非明文
        "modelId": row.model_id,
        "createdAt": row.created_at,
    }
