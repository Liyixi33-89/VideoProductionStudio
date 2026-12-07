"""config 模块：配置持久化（provider 选择 + 自定义协议，决策 #36）。"""

from .service import (
    delete_custom_protocol,
    load_custom_protocols,
    load_provider_selections,
    save_custom_protocol,
    save_provider_selection,
)

__all__ = [
    "delete_custom_protocol",
    "load_custom_protocols",
    "load_provider_selections",
    "save_custom_protocol",
    "save_provider_selection",
]
