"""manga 模块：M4 动漫产线（逐格生成 + 逐格确认 + 排版导出）。"""

from .service import (
    MangaError,
    approve_panel,
    compose_pages,
    generate_panels,
    regenerate_panel,
    reject_panel,
)

__all__ = [
    "MangaError",
    "approve_panel",
    "compose_pages",
    "generate_panels",
    "regenerate_panel",
    "reject_panel",
]
