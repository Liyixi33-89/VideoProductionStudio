"""枚举语义归一化：把 LLM 输出的近似值映射回契约枚举。"""

from __future__ import annotations

# LLM 输出的 shape 别名 → 契约枚举（rect/tall/wide/circle）
SHAPE_ALIASES: dict[str, str] = {
    "vertical": "tall",
    "horizontal": "wide",
    "full_bleed": "wide",
    "fullbleed": "wide",
    "square": "rect",
    "portrait": "tall",
    "landscape": "wide",
    "round": "circle",
    "oval": "circle",
}

_VALID_SHAPES = frozenset({"rect", "tall", "wide", "circle"})


def normalize_panel_shape(value: object, fallback: str = "rect") -> str:
    """把任意 LLM 输出的画格形状归一化到契约枚举值。

    - 已是合法枚举 → 原样返回（统一小写）；
    - 命中别名表 → 映射；
    - 其余（含非字符串/空值）→ 回退 fallback。
    """
    if isinstance(value, str):
        low = value.strip().lower()
        if low in _VALID_SHAPES:
            return low
        if low in SHAPE_ALIASES:
            return SHAPE_ALIASES[low]
    return fallback


__all__ = ["SHAPE_ALIASES", "normalize_panel_shape"]