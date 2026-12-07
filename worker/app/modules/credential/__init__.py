"""credential 模块：用户凭证管理（FR-1.5，引用 + 直填加密存储）。"""

from .service import (
    CredentialError,
    list_credentials,
    load_all_plaintext_keys,
    resolve_plaintext_key,
    save_credential,
    save_plaintext_credential,
)

__all__ = [
    "CredentialError",
    "list_credentials",
    "load_all_plaintext_keys",
    "resolve_plaintext_key",
    "save_credential",
    "save_plaintext_credential",
]
