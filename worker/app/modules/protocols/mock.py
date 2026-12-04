"""Mock 生成端口：submit 幂等 + poll 状态机，落 SQLite（业务数据在 Python 侧）。

真实 provider 接入后替换本模块，Port 契约不变。
"""

from __future__ import annotations

from datetime import datetime, timezone

from ...contracts.protocols import (
    Capabilities,
    CostEstimate,
    GenerationJob,
    ImageGenerationRequest,
    InpaintRequest,
    JobStatus,
    LayoutRequest,
    LayoutResult,
    TTSRequest,
    VideoGenerationRequest,
)
from ...db import get_session
from ...models import GenerationJob as GenerationJobRow


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _to_contract(row: GenerationJobRow) -> GenerationJob:
    return GenerationJob(
        jobId=row.job_key,
        status=JobStatus(row.status),
        resultUrl=row.result_url,
        error=row.error,
        estimatedCost=row.estimated_cost,
        actualCost=row.actual_cost,
    )


class MockGenerationPort:
    def __init__(self, kind: str, caps: Capabilities, price_per_unit: float) -> None:
        self.kind = kind
        self._caps = caps
        self._price = price_per_unit

    def capabilities(self) -> Capabilities:
        return self._caps

    def estimate_cost(self, _req: object) -> CostEstimate:
        return CostEstimate(amount=self._price, currency="USD")

    def job_key(self, idem_key: str) -> str:
        return f"mock:{self.kind}:{idem_key}"

    async def submit(
        self, req: ImageGenerationRequest | VideoGenerationRequest | TTSRequest | InpaintRequest
    ) -> GenerationJob:
        key = self.job_key(req.idem_key)
        async with get_session() as session:
            existing = await session.get(GenerationJobRow, key)
            if existing is not None:
                return _to_contract(existing)  # 幂等：重复提交返回同一作业

            now = _now()
            row = GenerationJobRow(
                job_key=key,
                kind=self.kind,
                status=JobStatus.pending.value,
                result_url=None,
                error=None,
                estimated_cost=self._price,
                actual_cost=None,
                polls=0,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            await session.commit()
            return _to_contract(row)

    async def poll(self, job_id: str) -> GenerationJob:
        async with get_session() as session:
            row = await session.get(GenerationJobRow, job_id)
            if row is None:
                raise KeyError(f"Unknown job: {job_id}")
            if row.status in (JobStatus.done.value, JobStatus.failed.value, JobStatus.cancelled.value):
                return _to_contract(row)

            row.polls += 1
            row.updated_at = _now()
            if row.polls == 1:
                row.status = JobStatus.running.value
            else:
                row.status = JobStatus.done.value
                row.result_url = f"mock://asset/{job_id}"
                row.actual_cost = row.estimated_cost
            await session.commit()
            return _to_contract(row)

    async def cancel(self, job_id: str) -> None:
        async with get_session() as session:
            row = await session.get(GenerationJobRow, job_id)
            if row is not None and row.status != JobStatus.done.value:
                row.status = JobStatus.cancelled.value
                row.updated_at = _now()
                await session.commit()

    async def find_by_idem(self, idem_key: str) -> GenerationJob | None:
        """提交端点返回 jobId 后，也可用 idemKey 回查（幂等辅助）。"""
        key = self.job_key(idem_key)
        async with get_session() as session:
            row = await session.get(GenerationJobRow, key)
            return _to_contract(row) if row is not None else None


image_caps = Capabilities(
    supportsRefImages=True,
    maxRefImages=14,
    supportsImageToVideo=False,
    nativeAudio=False,
    supportsVoiceCloning=False,
    supportsControlnet=True,  # P2：mock 端口声明 ControlNet，便于端到端冒烟
)
video_caps = Capabilities(
    supportsRefImages=True,
    maxRefImages=3,
    supportsFirstLastFrame=True,
    supportsImageToVideo=True,
    maxDurationSec=15,
    nativeAudio=True,
    supportsVoiceCloning=False,
)
tts_caps = Capabilities(
    supportsRefImages=False,
    maxRefImages=0,
    supportsImageToVideo=False,
    supportsVoiceCloning=False,
)
inpaint_caps = Capabilities(
    supportsRefImages=True,
    maxRefImages=1,
    supportsImageToVideo=False,
    supportsInpainting=True,
    supportsOutpainting=True,
)

mock_image_port = MockGenerationPort("image", image_caps, 0.04)
mock_video_port = MockGenerationPort("video", video_caps, 0.5)
mock_tts_port = MockGenerationPort("tts", tts_caps, 0.01)
mock_inpaint_port = MockGenerationPort("inpaint", inpaint_caps, 0.02)


async def compose_layout(req: LayoutRequest) -> LayoutResult:
    """Layout mock：无状态，按 idemKey 生成输出 URL，并回显实际应用的视觉特效（P2）。

    真实排版实现应按 effects 的 kind/intensity/position 绘制集中线、速度线与拟声字贴纸；
    mock 阶段先声明「哪些特效被消费」，让契约与链路可验证。
    """
    applied: list[str] = []
    text_boxes: list[str] = []
    for panel in req.panels:
        for effect in panel.effects:
            kind = getattr(effect.kind, "value", effect.kind)
            if kind not in applied:
                applied.append(kind)
        if panel.text_box_kind is not None:
            box_kind = getattr(panel.text_box_kind, "value", panel.text_box_kind)
            if box_kind not in text_boxes:
                text_boxes.append(box_kind)
    return LayoutResult(
        outputUrl=f"mock://layout/{req.idem_key}.{req.format}",
        format=req.format,
        effectsApplied=applied,
        textBoxesApplied=text_boxes,
    )


# 供 /mock/jobs/:jobId 查询所有端口的作业
ALL_MOCK_PORTS = (mock_image_port, mock_video_port, mock_tts_port, mock_inpaint_port)
