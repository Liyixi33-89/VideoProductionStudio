"""style 模块：画风预设库（P2，支撑 FR-12.3 画风统一控制）。"""

from .presets import BUILTIN_STYLES, get_style, list_builtin_styles, prompt_prefix_for

__all__ = ["BUILTIN_STYLES", "get_style", "list_builtin_styles", "prompt_prefix_for"]
