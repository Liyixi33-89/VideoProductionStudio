"""M0 验证：submit→poll 幂等 + 契约 + 协议注册表。"""

from __future__ import annotations

import pytest
import httpx

from app.config import Settings
from app.db import dispose_engine, init_engine, init_schema
from app.main import create_app
from app.contracts.protocols import ImageGenerationRequest, ProtocolDescriptor


@pytest.fixture
async def client(tmp_path):
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    init_engine(settings)
    await init_schema()
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    await dispose_engine()


@pytest.mark.asyncio
async def test_health(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json()["service"] == "vps-worker"


@pytest.mark.asyncio
async def test_submit_poll_idempotent(client):
    payload = {
        "prompt": "a cat",
        "refImages": [],
        "aspectRatio": "16:9",
        "idemKey": "idem-1",
    }
    r1 = await client.post("/mock/image/submit", json=payload)
    r2 = await client.post("/mock/image/submit", json=payload)
    assert r1.status_code == 202 and r2.status_code == 202
    assert r1.json()["jobId"] == r2.json()["jobId"]  # 幂等：同一作业

    job_id = r1.json()["jobId"]
    p1 = await client.get(f"/mock/jobs/{job_id}")
    assert p1.json()["status"] == "running"
    p2 = await client.get(f"/mock/jobs/{job_id}")
    assert p2.json()["status"] == "done"
    assert p2.json()["actualCost"] == p2.json()["estimatedCost"]

    # 终态后再次 poll 不变
    p3 = await client.get(f"/mock/jobs/{job_id}")
    assert p3.json()["status"] == "done"


@pytest.mark.asyncio
async def test_contract_rejects_extra_and_accepts_camel(client):
    # extra 字段被拒（strict）
    with pytest.raises(Exception):
        ImageGenerationRequest.model_validate(
            {"prompt": "x", "refImages": [], "aspectRatio": "1:1", "idemKey": "k", "surprise": 1}
        )
    # camelCase 别名生效
    ok = ImageGenerationRequest.model_validate(
        {"prompt": "x", "negativePrompt": "blur", "refImages": [], "aspectRatio": "1:1", "idemKey": "k"}
    )
    assert ok.negative_prompt == "blur"
    assert ok.model_dump(by_alias=True)["idemKey"] == "k"


@pytest.mark.asyncio
async def test_protocols_builtin_and_custom(client):
    r = await client.get("/protocols")
    ids = [p["id"] for p in r.json()["items"]]
    assert "openai-compatible" in ids and "gemini-compatible" in ids

    descriptor = ProtocolDescriptor.model_validate({
        "id": "custom-x",
        "name": "Custom X",
        "mode": "custom",
        "baseUrl": "https://x.example/v1",
        "authScheme": "bearer",
        "requestMapping": {},
        "responseMapping": {},
        "capabilities": {
            "supportsRefImages": False,
            "supportsImageToVideo": False,
        },
    })
    r2 = await client.post("/protocols", json=descriptor.model_dump(mode="json", by_alias=True))
    assert r2.status_code == 201

    # 内置预设不可删除
    r3 = await client.delete("/protocols/openai-compatible")
    assert r3.status_code == 404
    r4 = await client.delete("/protocols/custom-x")
    assert r4.status_code == 204
