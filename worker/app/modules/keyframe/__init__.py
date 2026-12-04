"""keyframe 模块：M2 关键帧生成 + 逐镜强制确认（ADR-3）。"""

from .service import (
    KeyframeError,
    approve_keyframe,
    generate_keyframes,
    get_keyframe,
    reject_keyframe,
    regenerate_keyframe,
)

__all__ = [
    "KeyframeError",
    "approve_keyframe",
    "generate_keyframes",
    "get_keyframe",
    "reject_keyframe",
    "regenerate_keyframe",
]
