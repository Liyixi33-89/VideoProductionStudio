"""compose 模块：M4 短剧合成 + SRT 字幕 + TTS 旁白。"""

from .service import ComposeError, compose_video

__all__ = ["ComposeError", "compose_video"]
