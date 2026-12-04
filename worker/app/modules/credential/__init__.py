"""credential 模块：用户凭证管理（FR-1.5，只存引用不明文）。"""

from .service import CredentialError, list_credentials, save_credential

__all__ = ["CredentialError", "list_credentials", "save_credential"]
