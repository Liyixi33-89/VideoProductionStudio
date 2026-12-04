"""协议连接测试（FR-1.1）：对协议 base_url 做连通性探测。

真实实现应发一个最小请求（如 GET /models 或 POST /v1/messages）验证认证与模型。
当前做基础 HTTP 连通性探测，返回可达性 + 状态码；真实供应商接入后替换探测逻辑。
"""

from __future__ import annotations

import httpx

from ...contracts.protocols import ProtocolDescriptor


class ConnectionTestError(ValueError):
    """连接测试失败（网络错误）。"""


async def test_connection(descriptor: ProtocolDescriptor, timeout: float = 10.0) -> dict:
    """探测协议 base_url 连通性。

    返回 { reachable, statusCode, latencyMs }。
    不泄露 apiKey（探测请求可用最小匿名请求，避免把密钥发出去）。
    """
    base_url = descriptor.base_url.rstrip("/")
    url = f"{base_url}/"

    import time

    start = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(url)
        latency_ms = int((time.perf_counter() - start) * 1000)
        return {
            "reachable": resp.status_code < 500,  # 4xx 也算「可达」（端点存在）
            "statusCode": resp.status_code,
            "latencyMs": latency_ms,
        }
    except httpx.HTTPError as exc:
        latency_ms = int((time.perf_counter() - start) * 1000)
        return {
            "reachable": False,
            "statusCode": None,
            "latencyMs": latency_ms,
            "error": str(exc),
        }
