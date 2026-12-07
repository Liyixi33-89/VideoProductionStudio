"""read_image：让 OpenAI 兼容 LLM（hy4-flash）通过 function calling 读取本地图片。

与 DSH 自带的 read_image 类似：读取磁盘上的图片并把图片本身交给模型看。
区别与边界：

- 这里是 **worker 侧工具**，由 LLM 在 chat/completions 的 tool_calls 里发起，
  worker 执行后把 base64 data URL 回灌给模型；不生成图片，也不能凭空造图。
- hy4-flash 端点只提供 /chat/completions（/images/generations 返回 404），
  所以"看图"能力必须靠本工具实现，而"生图"仍走 tokenhub 的独立端点。
- 安全：只允许读取白名单目录（媒体/渲染/导出产物目录，可用
  WORKER_READ_IMAGE_ALLOWED_DIRS 追加）内的图片；符号链接逃逸、目录穿越、
  非图片后缀、超大文件全部拒绝。
"""

from __future__ import annotations

import base64
import io
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

from ...config import Settings, load_settings

READ_IMAGE_TOOL_NAME = "read_image"
_SUPPORTED_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}


class ReadImageError(ValueError):
    """路径不合法 / 文件不可读 / 不是支持的图片。"""


def _is_within(path: Path, root: Path) -> bool:
    """path 是否位于 root 之内（两者都应是已 resolve 的绝对路径）。"""
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


@dataclass(frozen=True)
class ReadImageTool:
    """受目录白名单约束的本地图片读取工具。

    allowed_roots: 允许读取的根目录（绝对路径）。
    max_bytes: 源文件大小上限，默认 8 MiB，防止把超大文件塞进上下文。
    max_dimension: 长边上限，默认 1536 px，超限后用 LANCZOS 缩放。
    """

    allowed_roots: tuple[Path, ...]
    max_bytes: int = 8 * 1024 * 1024
    max_dimension: int = 1536

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> "ReadImageTool":
        """默认允许媒体/渲染/导出目录，并可用环境变量追加目录。"""
        settings = settings or load_settings()
        roots = [
            settings.media_output_dir,
            settings.render_output_dir,
            settings.export_output_dir,
        ]
        extra = os.getenv("WORKER_READ_IMAGE_ALLOWED_DIRS", "")
        roots.extend(part for part in extra.replace(";", ",").split(",") if part.strip())
        resolved = tuple(dict.fromkeys(Path(root).resolve() for root in roots if root))
        return cls(allowed_roots=resolved)

    @property
    def name(self) -> str:
        return READ_IMAGE_TOOL_NAME

    def build_spec(self) -> dict[str, object]:
        return build_tool_spec(self)

    async def run(self, arguments: dict[str, Any]) -> object:
        """LLMTool 接口：读取已有图片；纠偏交给调用方的错误回灌机制。"""
        return self.execute(str(arguments.get("path") or ""))

    def describe_roots(self) -> str:
        return "、".join(str(root) for root in self.allowed_roots) or "（未配置允许目录）"

    def is_allowed(self, path: str) -> bool:
        """路径是否落在允许目录内且是已存在的图片文件（不抛异常）。"""
        try:
            self._resolve(path)
            return True
        except ReadImageError:
            return False

    def _resolve(self, path: str) -> Path:
        if not isinstance(path, str) or not path.strip():
            raise ReadImageError("path 必须是非空字符串")
        candidate = Path(path).expanduser()
        if not candidate.is_absolute():
            # 相对路径逐个根目录尝试；必须是白名单内真实存在的文件
            matches = [root / candidate for root in self.allowed_roots if (root / candidate).is_file()]
            if not matches:
                raise ReadImageError(f"图片不存在或不在允许目录内: {path}")
            candidate = matches[0]
        # resolve() 会展开 .. 与符号链接，之后再校验白名单，杜绝逃逸
        resolved = candidate.resolve()
        if not any(_is_within(resolved, root) for root in self.allowed_roots):
            raise ReadImageError("路径不在允许目录内")
        if not resolved.is_file():
            raise ReadImageError(f"路径不是文件: {path}")
        if resolved.suffix.lower() not in _SUPPORTED_SUFFIXES:
            raise ReadImageError(f"不支持的图片格式: {resolved.suffix or '(无后缀)'}")
        if resolved.stat().st_size > self.max_bytes:
            raise ReadImageError(f"图片超过大小上限 {self.max_bytes} 字节")
        return resolved

    def execute(self, path: str) -> list[dict[str, object]]:
        """读取图片，返回 OpenAI tool message 的 content parts（文本 + image_url）。"""
        target = self._resolve(path)
        try:
            with Image.open(target) as probe:
                probe.verify()
            with Image.open(target) as image:
                original_size = image.size
                image.load()
                has_alpha = image.mode in ("RGBA", "LA") or (
                    image.mode == "P" and "transparency" in image.info
                )
                if max(image.size) > self.max_dimension:
                    image.thumbnail((self.max_dimension, self.max_dimension), Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                if has_alpha:
                    image.convert("RGBA").save(buffer, format="PNG")
                    mime = "image/png"
                else:
                    image.convert("RGB").save(buffer, format="JPEG", quality=85)
                    mime = "image/jpeg"
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise ReadImageError(f"无法解码图片: {exc}") from exc

        data_url = f"data:{mime};base64,{base64.b64encode(buffer.getvalue()).decode('ascii')}"
        resized = original_size != image.size
        return [
            {
                "type": "text",
                "text": (
                    f"已读取图片 {target.name}（原尺寸 {original_size[0]}x{original_size[1]}"
                    f"{'，已缩放' if resized else ''}）。图片内容见下一部分。"
                ),
            },
            {
                "type": "image_url",
                "image_url": {"url": data_url, "detail": "high"},
            },
        ]


def build_tool_spec(tool: ReadImageTool) -> dict[str, object]:
    """构造 OpenAI function-calling 工具声明（hy4-flash 支持 tools/tool_calls）。"""
    return {
        "type": "function",
        "function": {
            "name": READ_IMAGE_TOOL_NAME,
            "description": (
                "读取工作区内的本地图片文件并把图片返回给你，用于视觉理解或参考图比对。"
                "只能读取允许目录内的文件；支持 png/jpg/jpeg/webp/gif/bmp，"
                f"文件不超过 {tool.max_bytes} 字节，大图自动缩放。"
                f"允许目录：{tool.describe_roots()}。"
                "传入的 path 可以是这些目录内的绝对路径或相对路径。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "允许目录内的图片路径（绝对路径或相对路径）",
                    }
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    }
