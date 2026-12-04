"""角色视觉资产：身份板 / 三视图 / 表情表的生成与复用。"""

from .service import (
    CharacterAssetError,
    generate_reference_asset,
    list_reference_assets,
    resolve_reference_images,
)

__all__ = [
    "CharacterAssetError",
    "generate_reference_asset",
    "list_reference_assets",
    "resolve_reference_images",
]
