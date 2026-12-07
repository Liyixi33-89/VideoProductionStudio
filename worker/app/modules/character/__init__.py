"""character 模块：角色视觉资产 + 妆造管理（FR-14）+ 一致性检测（FR-17）。"""

from .service import (
    CharacterAssetError,
    CharacterError,
    check_character_consistency,
    create_look,
    generate_reference_asset,
    list_looks,
    list_reference_assets,
    resolve_reference_images,
)

__all__ = [
    "CharacterAssetError",
    "CharacterError",
    "check_character_consistency",
    "create_look",
    "generate_reference_asset",
    "list_looks",
    "list_reference_assets",
    "resolve_reference_images",
]
