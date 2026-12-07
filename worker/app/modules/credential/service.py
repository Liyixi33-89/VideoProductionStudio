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
    # "encrypted:" 是直填模式的占位标记，回传 None 表示「非引用、走密文」
    ref = row.api_key_ref if row.api_key_ref != "encrypted:" else None
    return {
        "id": row.id,
        "protocolId": row.protocol_id,
        "apiKeyRef": ref,  # 引用标识或 None（直填模式），非明文
        "hasEncryptedKey": row.encrypted_key is not None,  # 只回传「是否有密文」，绝不回传密文/明文
        "modelId": row.model_id,
        "createdAt": row.created_at,
    }


# ---------- 决策 #37：前端直填 Key 加密存储 ----------


async def save_plaintext_credential(
    protocol_id: str,
    api_key: str,
    model_id: str,
) -> dict:
    """前端直填 Key：worker 用 Fernet 加密后落 encrypted_key，永不落明文。

    幂等：同 protocol_id 覆盖；保存后返回视图（不含明文/密文）。
    """
    if not api_key or not api_key.strip():
        raise CredentialError("apiKey must not be empty")

    from ...crypto import encrypt_key, is_usable

    ciphertext = encrypt_key(api_key.strip())

    async with get_session() as session:
        existing = await session.scalar(
            select(UserCredential).where(UserCredential.protocol_id == protocol_id)
        )
        now = _now()
        if existing is not None:
            existing.api_key_ref = "encrypted:"  # 直填模式：引用位用占位标记（兼容老库 NOT NULL）
            existing.encrypted_key = ciphertext
            existing.model_id = model_id
            row = existing
        else:
            row = UserCredential(
                id=f"cred:{protocol_id}",
                protocol_id=protocol_id,
                api_key_ref="encrypted:",  # 占位标记，表示走 encrypted_key
                encrypted_key=ciphertext,
                model_id=model_id,
                created_at=now,
            )
            session.add(row)
        await session.commit()

    view = _credential_to_view(row)
    view["persistent"] = is_usable()  # WORKER_MASTER_KEY 未设时仅本机可用
    return view


async def resolve_plaintext_key(protocol_id: str) -> str | None:
    """解密并返回明文 Key（仅用于出站调用，绝不返回给前端/日志）。"""
    from ...crypto import decrypt_key

    async with get_session() as session:
        row = await session.scalar(
            select(UserCredential).where(UserCredential.protocol_id == protocol_id)
        )
        if row is None or row.encrypted_key is None:
            return None
        return decrypt_key(row.encrypted_key)


async def load_all_plaintext_keys() -> dict[str, str]:
    """决策 #37：启动时批量解密所有直填 Key，返回 {protocol_id: 明文}。

    仅在 worker 进程内使用，供 resolver.preload_db_keys() 加载；绝不出站。
    """
    from ...crypto import decrypt_key

    async with get_session() as session:
        rows = (
            await session.execute(
                select(UserCredential).where(UserCredential.encrypted_key.is_not(None))
            )
        ).scalars().all()
        result: dict[str, str] = {}
        for row in rows:
            try:
                result[row.protocol_id] = decrypt_key(row.encrypted_key)
            except Exception:  # noqa: BLE001 - 单个密文损坏不应阻断其他
                continue
        return result
