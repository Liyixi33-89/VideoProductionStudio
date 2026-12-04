"""真实 HTTP Provider Adapter：把外部图像/视频 API 映射到 GenerationPort。

设计要点：
- 三类能力各自独立：图像（含局部编辑/参考图/ControlNet）与视频（图生/文生）
  可来自不同供应商；未配置时由 resolver 回退到 mock，业务层零改动。
- 密钥只从环境变量注入，适配器不落明文、不打印请求头。
- submit 幂等落库；同步供应商 submit 即 done，异步供应商存外部 job id 到
  provider_jobs，poll 推进状态并落地真实资产（file://）。
- ControlNet 是可选条件控制：供应商不支持时忽略控制图并在 degradeReason 说明，
  不把 ControlNet 当成所有图像模型的必备组件。
"""

from __future__ import annotations

import base64
import binascii
import logging
import re
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from ...contracts.protocols import (
    Capabilities,
    CostEstimate,
    GenerationJob,
    ImageGenerationRequest,
    InpaintRequest,
    JobStatus,
    VideoGenerationRequest,
)
from ...db import get_session
from ...paths import file_uri_to_path
from ...models import GenerationJob as GenerationJobRow
from ...models import ProviderJob
from ...contracts.production import ProviderRole
from .providers import OPENAI_COMPATIBLE, ProviderPreset

LOGGER = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[^.\[\]]+")
_BASE64_RE = re.compile(r"^[A-Za-z0-9+/=\r\n]+$")


class HttpAdapterError(RuntimeError):
    """真实供应商调用失败。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _extract(data: Any, path: str | None) -> Any:
    """极简 JSONPath：data[0].url / candidates[0].content.parts[0].inlineData.data。"""
    if not path or data is None:
        return None
    current = data
    for token in _TOKEN_RE.findall(path):
        if isinstance(current, dict):
            if token not in current:
                return None
            current = current[token]
        elif isinstance(current, list) and token.isdigit():
            index = int(token)
            if index >= len(current):
                return None
            current = current[index]
        else:
            return None
    return current


def _to_contract(row: GenerationJobRow, degrade: str | None = None) -> GenerationJob:
    return GenerationJob(
        jobId=row.job_key,
        status=JobStatus(row.status),
        resultUrl=row.result_url,
        error=row.error,
        estimatedCost=row.estimated_cost,
        actualCost=row.actual_cost,
        degradeReason=degrade,
    )


def _local_bytes(url_or_path: str | None) -> bytes | None:
    """读取本地图片字节；mock:// 或远程 URL 返回 None。"""
    if not url_or_path:
        return None
    if url_or_path.startswith(("http://", "https://", "mock://", "data:")):
        return None
    path = file_uri_to_path(url_or_path)
    try:
        return path.read_bytes() if path.is_file() else None
    except OSError:
        return None


async def _save_asset(value: Any, key: str, ext: str, output_dir: Path) -> str:
    """把供应商返回的 base64 / URL / file:// 落成真实本地资产。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    safe_key = re.sub(r"[^A-Za-z0-9_.-]", "_", key)
    path = output_dir / f"{safe_key}.{ext}"

    if isinstance(value, str) and value.startswith("file://"):
        return value
    if isinstance(value, str) and value.startswith("data:"):
        header, _, body = value.partition(",")
        if ";base64" in header:
            path.write_bytes(base64.b64decode(body))
            return path.resolve().as_uri()
    if isinstance(value, str) and len(value) > 64 and _BASE64_RE.match(value):
        try:
            path.write_bytes(base64.b64decode(value))
            return path.resolve().as_uri()
        except (binascii.Error, ValueError) as exc:
            raise HttpAdapterError(f"provider returned invalid base64 asset: {exc}") from exc
    if isinstance(value, str) and value.startswith(("http://", "https://")):
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.get(value)
            resp.raise_for_status()
            path.write_bytes(resp.content)
            return path.resolve().as_uri()
        except httpx.HTTPError as exc:
            raise HttpAdapterError(f"download provider asset failed: {exc}") from exc
    if isinstance(value, (bytes, bytearray)):
        path.write_bytes(value)
        return path.resolve().as_uri()
    raise HttpAdapterError("provider response has no downloadable asset")


@dataclass(frozen=True)
class AdapterConfig:
    preset: ProviderPreset
    role: ProviderRole
    api_key: str
    base_url: str
    model: str
    output_dir: Path


class HttpGenerationAdapter:
    """供应商无关的真实 HTTP 适配器（GenerationPort 实现）。"""

    def __init__(self, config: AdapterConfig) -> None:
        self.config = config
        self._preset = config.preset
        self._kind = "video" if config.role == ProviderRole.video else "image"
        self._price = 0.5 if self._kind == "video" else 0.04

    # ---------- GenerationPort ----------

    def capabilities(self) -> Capabilities:
        return self._preset.capabilities

    def estimate_cost(self, req: object) -> CostEstimate:
        if isinstance(req, VideoGenerationRequest):
            return CostEstimate(amount=req.duration_sec * 0.1, currency="USD")
        if isinstance(req, InpaintRequest):
            return CostEstimate(amount=0.02, currency="USD")
        return CostEstimate(amount=self._price, currency="USD")

    def _job_key(self, idem_key: str) -> str:
        return f"{self._preset.id}:{self._kind}:{idem_key}"

    def _headers(self) -> dict[str, str]:
        headers = {"content-type": "application/json"}
        if self._preset.auth_scheme.value == "bearer":
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        elif self._preset.auth_scheme.value == "header" and self._preset.auth_header:
            headers[self._preset.auth_header] = self.config.api_key
        if self._preset.api_kind == "anthropic":
            headers["anthropic-version"] = "2023-06-01"
        return headers

    def _url(self, endpoint_key: str, **fmt: str) -> str:
        template = self._preset.endpoints.get(endpoint_key)
        if not template:
            raise HttpAdapterError(f"preset '{self._preset.id}' has no '{endpoint_key}' endpoint")
        base = self.config.base_url or self._preset.base_url
        if not base:
            raise HttpAdapterError(
                f"preset '{self._preset.id}' needs an explicit base URL (IMAGE_BASE_URL/VIDEO_BASE_URL)"
            )
        fmt.setdefault("model", self.config.model)
        return base.rstrip("/") + template.format(**fmt)

    @staticmethod
    def _size(aspect_ratio: str) -> str:
        return {
            "1:1": "1024x1024",
            "16:9": "1536x1024",
            "9:16": "1024x1536",
            "4:3": "1024x768",
            "3:4": "768x1024",
        }.get(aspect_ratio, "1024x1024")

    def _build_image_payload(self, req: ImageGenerationRequest) -> tuple[dict, str | None]:
        degrade: str | None = None
        control = req.control
        if control is not None and not self._preset.capabilities.supports_controlnet:
            degrade = (
                f"{self._preset.id} 不支持 ControlNet（{getattr(control.mode, 'value', control.mode)}）；已忽略控制图"
            )
            control = None

        if self._preset.api_kind == "sdwebui":
            payload: dict[str, Any] = {
                "prompt": req.prompt,
                "negative_prompt": req.negative_prompt or "",
                "width": 1024,
                "height": 1024,
            }
            if control is not None:
                image_bytes = _local_bytes(control.image_url)
                if image_bytes:
                    payload["controlnet"] = [{
                        "input_image": base64.b64encode(image_bytes).decode("ascii"),
                        "module": getattr(control.mode, "value", control.mode),
                        "weight": control.strength if control.strength is not None else 1.0,
                    }]
                else:
                    degrade = _append_degrade(degrade, "控制图不是本地文件；ControlNet 已忽略")
            return payload, degrade

        if self._preset.api_kind == "gemini":
            parts: list[dict] = [{"text": req.prompt}]
            if req.ref_images and self._preset.capabilities.supports_ref_images:
                max_refs = self._preset.capabilities.max_ref_images or 0
                for url in req.ref_images[:max_refs]:
                    raw = _local_bytes(url)
                    if raw:
                        parts.append({"inlineData": {"mimeType": "image/png", "data": base64.b64encode(raw).decode("ascii")}})
                    else:
                        degrade = _append_degrade(degrade, f"参考图 {url[:32]} 非本地文件；已忽略")
            return {"contents": [{"parts": parts}]}, degrade

        # OpenAI 兼容图像生成：refImages / ControlNet 需图像编辑端点，生成端点不支持时降级
        if req.ref_images or control is not None:
            degrade = _append_degrade(
                degrade,
                f"{self._preset.id} 生成端点不支持参考图/ControlNet；如需精确控制请改用 sd-webui-local",
            )
        return {
            "model": self.config.model,
            "prompt": req.prompt,
            "n": 1,
            "size": self._size(req.aspect_ratio),
        }, degrade

    def _build_inpaint_payload(self, req: InpaintRequest) -> tuple[dict, str | None]:
        degrade: str | None = None
        if self._preset.api_kind == "sdwebui":
            raw = _local_bytes(req.source_image_url)
            mask = _local_bytes(req.mask_image_url)
            payload: dict[str, Any] = {
                "prompt": req.prompt,
                "negative_prompt": req.negative_prompt or "",
                "init_images": [base64.b64encode(raw).decode("ascii")] if raw else [],
                "mask": base64.b64encode(mask).decode("ascii") if mask else None,
                "mask_blur": 4,
            }
            if not raw or not mask:
                degrade = "局部重绘素材必须是本地 file:// 图片；已按无遮罩处理"
            return payload, degrade

        if self._preset.api_kind == "gemini":
            parts: list[dict] = [{"text": req.prompt}]
            for url in (req.source_image_url, req.mask_image_url):
                raw = _local_bytes(url)
                if raw:
                    parts.append({"inlineData": {"mimeType": "image/png", "data": base64.b64encode(raw).decode("ascii")}})
                else:
                    degrade = _append_degrade(degrade, f"修补素材 {url[:32]} 非本地文件；已忽略")
            return {"contents": [{"parts": parts}]}, degrade

        # OpenAI 兼容：需要 multipart 上传（在 _post 里处理）
        source = _local_bytes(req.source_image_url)
        mask = _local_bytes(req.mask_image_url)
        if not source or not mask:
            degrade = "OpenAI 兼容 edits 端点需要本地 source/mask 文件；已跳过素材"
        return {
            "model": self.config.model,
            "prompt": req.prompt,
            "n": 1,
            "size": "1024x1024",
            "_files": {
                "image": ("source.png", source or b""),
                "mask": ("mask.png", mask or b""),
            },
        }, degrade

    def _build_video_payload(self, req: VideoGenerationRequest) -> tuple[dict, str | None]:
        degrade: str | None = None
        frame = req.first_frame_url or req.keyframe_url
        raw = _local_bytes(frame)
        if frame and not raw:
            degrade = f"首帧 {frame[:32]} 非本地文件；图生视频已退化为文生视频"

        if self._preset.api_kind == "gemini":
            instance: dict[str, Any] = {"prompt": req.prompt}
            if raw:
                instance["image"] = {
                    "bytesBase64Encoded": base64.b64encode(raw).decode("ascii"),
                    "mimeType": "image/png",
                }
            if req.last_frame_url:
                degrade = _append_degrade(degrade, "当前预设不支持尾帧插值；已忽略尾帧")
            return {
                "instances": [instance],
                "parameters": {"durationSeconds": int(req.duration_sec)},
            }, degrade

        payload: dict[str, Any] = {
            "model": self.config.model,
            "prompt": req.prompt,
            "seconds": int(req.duration_sec),
            "size": self._size(req.aspect_ratio),
        }
        if raw:
            payload["image"] = base64.b64encode(raw).decode("ascii")
        if req.last_frame_url:
            degrade = _append_degrade(degrade, "当前预设不支持尾帧插值；已忽略尾帧")
        return payload, degrade

    async def _request(
        self,
        method: str,
        url: str,
        payload: dict | None = None,
    ) -> dict:
        files = payload.pop("_files", None) if payload else None
        kwargs: dict[str, Any] = {}
        if files is not None:
            kwargs["files"] = files
            kwargs["data"] = {
                k: str(v) for k, v in (payload or {}).items()
            }
            headers = self._headers()
            headers.pop("content-type", None)
            kwargs["headers"] = headers
        else:
            kwargs["json"] = payload or {}
            kwargs["headers"] = self._headers()

        try:
            async with httpx.AsyncClient(timeout=180.0) as client:
                resp = await client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise HttpAdapterError(f"provider request failed: {exc}") from exc
        if resp.status_code >= 400:
            raise HttpAdapterError(f"provider returned {resp.status_code}: {resp.text[:200]}")
        if not resp.content:
            return {}
        try:
            data = resp.json()
        except ValueError as exc:
            raise HttpAdapterError(f"provider returned invalid JSON: {exc}") from exc
        return data if isinstance(data, dict) else {"value": data}

    def _pick_result(self, data: dict, kind: str) -> Any:
        paths = self._preset.response_paths
        keys = ("image", "image_url", "video_url") if kind == "image" else ("video_url", "image")
        for key in keys:
            value = _extract(data, paths.get(key))
            if value is not None:
                return value
        # 自定义协议可只声明一个通用 result 路径
        return _extract(data, paths.get("result"))

    async def submit(
        self,
        req: ImageGenerationRequest | VideoGenerationRequest | InpaintRequest | object,
    ) -> GenerationJob:
        key = self._job_key(getattr(req, "idem_key"))
        async with get_session() as session:
            existing = await session.get(GenerationJobRow, key)
            if existing is not None:
                provider_job = await session.get(ProviderJob, key)
                return _to_contract(existing, provider_job.degrade_reason if provider_job else None)

        if isinstance(req, InpaintRequest):
            payload, degrade = self._build_inpaint_payload(req)
            endpoint = "image_edit"
            ext = "png"
        elif isinstance(req, VideoGenerationRequest):
            payload, degrade = self._build_video_payload(req)
            endpoint = "video"
            ext = "mp4"
        elif isinstance(req, ImageGenerationRequest):
            payload, degrade = self._build_image_payload(req)
            endpoint = "image"
            ext = "png"
        else:
            raise HttpAdapterError(f"unsupported request: {type(req).__name__}")

        data = await self._request("POST", self._url(endpoint), payload)
        result = self._pick_result(data, self._kind)
        external_id = None
        status = JobStatus.pending
        result_url = None
        actual_cost = None

        if result is not None:
            result_url = await _save_asset(result, key, ext, self.config.output_dir)
            status = JobStatus.done
            actual_cost = self.estimate_cost(req).amount
        else:
            external_id = _extract(data, self._preset.response_paths.get("job_id"))
            if not external_id:
                raise HttpAdapterError("provider response has neither result nor job id")
            external_id = str(external_id)

        now = _now()
        row = GenerationJobRow(
            job_key=key,
            kind=self._kind,
            status=status.value,
            result_url=result_url,
            error=None,
            estimated_cost=self.estimate_cost(req).amount,
            actual_cost=actual_cost,
            polls=0,
            created_at=now,
            updated_at=now,
        )
        provider_job = ProviderJob(
            job_key=key,
            provider_id=self._preset.id,
            external_id=external_id,
            degrade_reason=degrade,
            created_at=now,
        )
        async with get_session() as session:
            session.add(row)
            session.add(provider_job)
            await session.commit()
        return _to_contract(row, degrade)

    async def poll(self, job_id: str) -> GenerationJob:
        async with get_session() as session:
            row = await session.get(GenerationJobRow, job_id)
            if row is None:
                raise KeyError(f"Unknown job: {job_id}")
            provider_job = await session.get(ProviderJob, job_id)
            degrade = provider_job.degrade_reason if provider_job else None
            if row.status in (
                JobStatus.done.value, JobStatus.failed.value, JobStatus.cancelled.value
            ):
                return _to_contract(row, degrade)
            if provider_job is None or not provider_job.external_id:
                row.status = JobStatus.failed.value
                row.error = "provider job mapping missing"
                row.updated_at = _now()
                await session.commit()
                return _to_contract(row, degrade)

            external_id = provider_job.external_id
            data = await self._request(
                "GET", self._url("video_poll", jobId=quote(external_id, safe=""))
            )

            status = _extract(data, self._preset.response_paths.get("status"))
            is_done = status is True or (
                isinstance(status, str)
                and status.lower() in {"done", "succeeded", "success", "completed", "complete"}
            )
            is_failed = isinstance(status, str) and status.lower() in {
                "failed", "error", "cancelled", "canceled"
            }
            row.polls += 1
            row.updated_at = _now()
            if is_done:
                result = self._pick_result(data, self._kind)
                if result is None:
                    raise HttpAdapterError("completed provider job has no result asset")
                ext = "mp4" if self._kind == "video" else "png"
                row.result_url = await _save_asset(result, job_id, ext, self.config.output_dir)
                row.status = JobStatus.done.value
                row.actual_cost = row.estimated_cost
            elif is_failed:
                row.status = JobStatus.failed.value
                row.error = f"provider job {external_id} failed"
            else:
                row.status = JobStatus.running.value
            await session.commit()
            return _to_contract(row, degrade)

    async def cancel(self, job_id: str) -> None:
        async with get_session() as session:
            row = await session.get(GenerationJobRow, job_id)
            if row is not None and row.status not in (
                JobStatus.done.value, JobStatus.failed.value
            ):
                row.status = JobStatus.cancelled.value
                row.updated_at = _now()
                await session.commit()


def _append_degrade(current: str | None, extra: str) -> str:
    return f"{current}; {extra}" if current else extra


class HttpImageAdapter(HttpGenerationAdapter):
    """兼容旧签名：HttpImageAdapter(base_url, api_key, model, caps, price)。"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        caps: Capabilities,
        price_per_image: float,
    ) -> None:
        preset = replace(OPENAI_COMPATIBLE, capabilities=caps)
        super().__init__(
            AdapterConfig(
                preset=preset,
                role=ProviderRole.image,
                api_key=api_key,
                base_url=base_url,
                model=model,
                output_dir=Path("./data/media"),
            )
        )
        self._legacy_price = price_per_image

    def estimate_cost(self, req: object) -> CostEstimate:
        return CostEstimate(amount=self._legacy_price, currency="USD")


__all__ = [
    "AdapterConfig",
    "HttpAdapterError",
    "HttpGenerationAdapter",
    "HttpImageAdapter",
    "_extract",
]
