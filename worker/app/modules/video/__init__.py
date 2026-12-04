"""video 模块：M3 图生视频编排 + 消耗记账。"""

from .service import VideoError, generate_videos, list_videos

__all__ = ["VideoError", "generate_videos", "list_videos"]
