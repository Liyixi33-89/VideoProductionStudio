"""生成端口协议：统一 mock 与真实 Provider Adapter 的接口契约。

所有生成端口（image/video/tts/layout）都实现 GenerationPort 协议，
业务层（keyframe/video/compose/manga）只依赖此协议，不感知 mock 还是真实。
真实 provider 接入后替换 mock，业务层零改动（ADR-4「Port + Adapter」）。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ...contracts.protocols import (
    Capabilities,
    CostEstimate,
    GenerationJob,
    ImageGenerationRequest,
    InpaintRequest,
    TTSRequest,
    VideoGenerationRequest,
)


@runtime_checkable
class GenerationPort(Protocol):
    """供应商无关的生成接口。"""

    def capabilities(self) -> Capabilities: ...

    def estimate_cost(self, req: object) -> CostEstimate: ...

    async def submit(
        self,
        req: ImageGenerationRequest | VideoGenerationRequest | TTSRequest | InpaintRequest,
    ) -> GenerationJob: ...

    async def poll(self, job_id: str) -> GenerationJob: ...

    async def cancel(self, job_id: str) -> None: ...
