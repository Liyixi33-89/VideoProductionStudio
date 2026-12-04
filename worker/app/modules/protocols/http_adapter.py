"""真实 HTTP Provider Adapter 骨架：把外部图像生成 API 映射到 GenerationPort。

设计：
  - 复用 mock 的「submit 幂等落库 + poll 状态机」模式（GenerationJobRow）。
  - submit 时真实调用外部 API（POST 图像生成），把返回的 job id / 结果存库。
  - 真实 provider 的异步轮询由 poll() 推进（或适配外部轮询端点）。

当前为骨架：submit 真实发 HTTP 请求，成功即 done（同步供应商）；异步供应商
需按外部 job id 二次 poll，此处留 TODO。真实接入前用 mock，本模块供自定义协议对接。
"""

from __future__ import annotations

from datetime import datetime, timezone

import httpx

from ...contracts.protocols import (
    Capabilities,
    CostEstimate,
    GenerationJob,
    ImageGenerationRequest,
    JobStatus,
)
from ...db import get_session
from ...models import GenerationJob as GenerationJobRow


class HttpAdapterError(RuntimeError):
    """真实供应商调用失败。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class HttpImageAdapter:
    """真实 HTTP 图像生成适配器（同步供应商，submit 即 done）。"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        caps: Capabilities,
        price_per_image: float,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._caps = caps
        self._price = price_per_image

    def capabilities(self) -> Capabilities:
        return self._caps

    def estimate_cost(self, _req: object) -> CostEstimate:
        return CostEstimate(amount=self._price, currency="USD")

    async def submit(self, req: ImageGenerationRequest) -> GenerationJob:
        key = f"http:image:{req.idem_key}"
        async with get_session() as session:
            existing = await session.get(GenerationJobRow, key)
            if existing is not None:
                return self._to_contract(existing)

            # 真实调用外部图像生成 API（各家端点不同，此处为 Anthropic 兼容 /v1/messages 占位）
            try:
                async with httpx.AsyncClient(timeout=120.0) as client:
                    resp = await client.post(
                        f"{self._base_url}/v1/messages",
                        headers={
                            "x-api-key": self._api_key,
                            "anthropic-version": "2023-06-01",
                            "content-type": "application/json",
                        },
                        json={
                            "model": self._model,
                            "max_tokens": 256,
                            "messages": [{"role": "user", "content": req.prompt}],
                        },
                    )
                if resp.status_code >= 400:
                    raise HttpAdapterError(f"provider returned {resp.status_code}: {resp.text[:200]}")
                result_url = f"http://asset/{key}"
            except (httpx.HTTPError, HttpAdapterError) as exc:
                raise HttpAdapterError(str(exc)) from exc

            now = _now()
            row = GenerationJobRow(
                job_key=key,
                kind="image",
                status=JobStatus.done.value,
                result_url=result_url,
                error=None,
                estimated_cost=self._price,
                actual_cost=self._price,
                polls=0,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            await session.commit()
            return self._to_contract(row)

    async def poll(self, job_id: str) -> GenerationJob:
        async with get_session() as session:
            row = await session.get(GenerationJobRow, job_id)
            if row is None:
                raise KeyError(f"Unknown job: {job_id}")
            return self._to_contract(row)

    async def cancel(self, job_id: str) -> None:
        async with get_session() as session:
            row = await session.get(GenerationJobRow, job_id)
            if row is not None and row.status != JobStatus.done.value:
                row.status = JobStatus.cancelled.value
                row.updated_at = _now()
                await session.commit()

    @staticmethod
    def _to_contract(row: GenerationJobRow) -> GenerationJob:
        return GenerationJob(
            jobId=row.job_key,
            status=JobStatus(row.status),
            resultUrl=row.result_url,
            error=row.error,
            estimatedCost=row.estimated_cost,
            actualCost=row.actual_cost,
        )
