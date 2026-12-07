"""generate_image：让 hy4-flash 通过 function calling 调用生图模型。

与 read_image 配对：

- read_image  = 看已有图片（本地文件 → 模型）
- generate_image = 生成新图片（文字 prompt → tokenhub 生图端点 → 本地资产 → 模型）

hy4-flash 自己的端点（tokenmanns.woa.com/api）只有 /chat/completions，
没有 /images/generations；生图必须使用同一套 TokenHub 密钥在
tokenhub.tencentmaas.com/v1/images/generations（hy-image-v3.0）上完成。
模型在 tool_calls 里给出 prompt，worker 代理调用后把图片回灌给模型。
"""

from __future__ import annotations

import base64
import binascii
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from ...config import Settings, load_settings
from ...contracts.production import ProviderRole
from ..protocols.providers import HY4_IMAGE
from .read_image import ReadImageTool

GENERATE_IMAGE_TOOL_NAME = "generate_image"
_ALLOWED_SIZES = frozenset(
    {"1024x1024", "1536x1024", "1024x1536", "1024x768", "768x1024"}
)


class GenerateImageError(ValueError):
    """生图参数非法 / 服务调用失败 / 响应没有图片资产。"""


@dataclass(frozen=True)
class GenerateImageTool:
    """文生图工具：代理调用 OpenAI 兼容 /images/generations 并落盘。

    base_url/api_key/model 默认取 hy4-image 预设（与 hy4-flash 共用密钥），
    可用 IMAGE_BASE_URL / IMAGE_API_KEY / IMAGE_MODEL 覆盖。
    """

    base_url: str
    api_key: str
    model: str
    output_dir: Path
    timeout: float = 180.0
    max_prompt_chars: int = 1000

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> "GenerateImageTool":
        settings = settings or load_settings()
        api_key = (
            settings.image_api_key
            or os.getenv("LLM_API_KEY", "").strip()
            or os.getenv("HY4_API_KEY", "").strip()
        )
        base_url = settings.image_base_url or HY4_IMAGE.base_url
        model = settings.image_model or HY4_IMAGE.models.get(
            ProviderRole.image, "hy-image-v3.0"
        )
        # hy4-flash 单独处理：worker 的 Key 可能来自桌面端加密存储（DB 预载），
        # 不在进程环境里。走 resolver 拿到与主 LLM/图像 provider 相同的凭据。
        if not api_key:
            try:
                from ..protocols.resolver import get_resolver

                config = getattr(get_resolver().resolve(ProviderRole.image), "config", None)
                if config is not None:
                    api_key = api_key or getattr(config, "api_key", "")
                    base_url = base_url or getattr(config, "base_url", "")
                    model = model or getattr(config, "model", "")
            except Exception:  # noqa: BLE001 - 解析失败时按缺少密钥处理
                pass
        if not api_key:
            raise GenerateImageError("缺少生图密钥：请设置 IMAGE_API_KEY 或 LLM_API_KEY")
        return cls(
            base_url=base_url,
            api_key=api_key,
            model=model,
            output_dir=Path(settings.media_output_dir),
        )

    @property
    def name(self) -> str:
        return GENERATE_IMAGE_TOOL_NAME

    def build_spec(self) -> dict[str, object]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": (
                    "根据文字描述生成一张新图片并返回给模型查看（文生图）。"
                    "当用户要求画图、生成插画、生成参考图或分镜画面时使用；"
                    "只读取已有图片请用 read_image。"
                    f"支持尺寸：{'、'.join(sorted(_ALLOWED_SIZES))}；默认 1024x1024。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "prompt": {
                            "type": "string",
                            "description": "画面描述，中英文均可",
                        },
                        "size": {
                            "type": "string",
                            "enum": sorted(_ALLOWED_SIZES),
                            "description": "可选，输出尺寸",
                        },
                    },
                    "required": ["prompt"],
                    "additionalProperties": False,
                },
            },
        }

    async def generate_asset(self, prompt: str, size: str = "1024x1024") -> Path:
        """文生图并落盘，返回本地文件路径（供工具与产线共用）。"""
        clean_prompt = str(prompt or "").strip()
        if not clean_prompt:
            raise GenerateImageError("prompt 不能为空")
        if len(clean_prompt) > self.max_prompt_chars:
            raise GenerateImageError(f"prompt 超过 {self.max_prompt_chars} 字符上限")
        if size not in _ALLOWED_SIZES:
            raise GenerateImageError(f"不支持的尺寸: {size}")

        endpoint = self.base_url.rstrip("/") + HY4_IMAGE.endpoints["image"]
        payload = {"model": self.model, "prompt": clean_prompt, "n": 1, "size": size}
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "content-type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(endpoint, headers=headers, json=payload)
        except httpx.HTTPError as exc:
            raise GenerateImageError(f"生图请求失败: {exc}") from exc
        if resp.status_code >= 400:
            raise GenerateImageError(f"生图服务返回 {resp.status_code}: {resp.text[:200]}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise GenerateImageError("生图服务响应不是 JSON") from exc

        raw, ext = await self._extract_asset(data)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        path = self.output_dir / f"hy4-image-{uuid.uuid4().hex[:12]}.{ext}"
        path.write_bytes(raw)
        return path

    async def run(self, arguments: dict[str, Any]) -> list[dict[str, object]]:
        """LLMTool 接口：文生图 → 本地资产 → image_url content parts。"""
        size = str(arguments.get("size") or "1024x1024")
        path = await self.generate_asset(str(arguments.get("prompt") or ""), size)

        # 复用 read_image 的编码/缩放逻辑，把生成的图片作为 image_url 回灌给模型
        reader = ReadImageTool(allowed_roots=(self.output_dir.resolve(),))
        parts = reader.execute(str(path))
        parts[0]["text"] = (
            f"已按 prompt 生成图片并保存到 {path.resolve().as_uri()}"
            f"（模型 {self.model}，尺寸 {size}）。{parts[0]['text']}"
        )
        return parts

    async def _extract_asset(self, data: Any) -> tuple[bytes, str]:
        """从 data[0].b64_json / data[0].url 取出图片字节。"""
        items = data.get("data") if isinstance(data, dict) else None
        first = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else {}
        b64 = first.get("b64_json")
        if isinstance(b64, str) and b64:
            try:
                return base64.b64decode(b64, validate=True), "png"
            except (binascii.Error, ValueError) as exc:
                raise GenerateImageError(f"生图服务返回非法 base64: {exc}") from exc
        url = first.get("url")
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    resp = await client.get(url)
                resp.raise_for_status()
                return resp.content, "png"
            except httpx.HTTPError as exc:
                raise GenerateImageError(f"下载生图资产失败: {exc}") from exc
        raise GenerateImageError("生图响应既没有 b64_json 也没有 url")
