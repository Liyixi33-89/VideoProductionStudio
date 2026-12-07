"""密钥加密工具（决策 #37）：Fernet 对称加密，用于前端直填的 API Key 落库。

主密钥来源（优先级从高到低）：
1. WORKER_MASTER_KEY 环境变量（持久、跨重启可用，推荐个人用户设置）。
2. 未设置时，用「本机派生密钥」：基于机器名 + 用户名的确定性派生（本机可用、跨重启稳定）。

任何情况下都不把明文 Key 写入数据库；密文只在 worker 进程内解密用于出站调用。
"""

from __future__ import annotations

import base64
import hashlib
import os
import socket
import getpass

from cryptography.fernet import Fernet, InvalidToken


def _derive_key(seed: str) -> bytes:
    """把任意种子派生为 32 字节 Fernet 密钥（SHA256 → urlsafe base64）。"""
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def get_master_key() -> bytes:
    """返回 Fernet 主密钥：优先 WORKER_MASTER_KEY，否则本机派生。"""
    env_key = os.getenv("WORKER_MASTER_KEY", "").strip()
    if env_key:
        return _derive_key(env_key)
    # 本机派生：机器名 + 用户名（跨重启稳定，仅本机可解密）
    machine_seed = f"{socket.gethostname()}:{getpass.getuser()}"
    return _derive_key(machine_seed)


def encrypt_key(plaintext: str) -> str:
    """加密明文 Key → 密文字符串。"""
    f = Fernet(get_master_key())
    return f.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_key(ciphertext: str) -> str:
    """解密密文 → 明文 Key；密文损坏或密钥不匹配抛 InvalidToken。"""
    f = Fernet(get_master_key())
    return f.decrypt(ciphertext.encode("ascii")).decode("utf-8")


def is_usable() -> bool:
    """WORKER_MASTER_KEY 未设置时，密文仅本机可用；返回是否「持久可解密」。"""
    return bool(os.getenv("WORKER_MASTER_KEY", "").strip())


__all__ = ["decrypt_key", "encrypt_key", "get_master_key", "is_usable"]
