"""真实 provider 调用 / ControlNet 可选控制 / FFmpeg 合成的回归测试。"""

from __future__ import annotations

import base64
import io
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image

from app.config import Settings
from app.paths import file_uri_to_path
from app.modules.protocols import http_adapter
from app.modules.protocols.http_adapter import (
    AdapterConfig,
    HttpGenerationAdapter,
    _extract,
)
from app.modules.protocols.providers import (
    GEMINI_COMPATIBLE,
    OPENAI_COMPATIBLE,
    SD_WEBUI_LOCAL,
    get_preset,
    presets_for_role,
)
from app.modules.protocols.resolver import (
    ProviderResolver,
    ProviderSelectionError,
    get_port,
    init_resolver,
)


@pytest.fixture
async def client(tmp_path):
    """真实 app 的 ASGI 客户端（验证 HTTP 路由而非只测服务函数）。"""
    from app.db import dispose_engine, init_engine, init_schema
    from app.main import create_app

    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'api.db'}",
        media_output_dir=str(tmp_path / "media"),
    )
    init_engine(settings)
    await init_schema()
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    await dispose_engine()


def _png_base64() -> str:
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), (200, 30, 40)).save(buffer, "PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _mock_client(monkeypatch, handler):
    """把适配器内部的 httpx.AsyncClient 换成 MockTransport，验证真实请求内容。"""
    original = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original(*args, **kwargs)

    monkeypatch.setattr(http_adapter.httpx, "AsyncClient", factory)


# ---------- provider 选择 / 能力分层 ----------


def test_provider_presets_separate_understanding_image_video_and_controlnet():
    """三种能力独立可选；ControlNet 只是图像侧的可选能力，不绑定某一家。"""
    from app.contracts.production import ProviderCapability, ProviderRole

    image_ids = {p.id for p in presets_for_role(ProviderRole.image)}
    video_ids = {p.id for p in presets_for_role(ProviderRole.video)}
    assert "sd-webui-local" in image_ids
    assert "sd-webui-local" not in video_ids  # 视频不需要 ControlNet provider
    assert ProviderRole.llm not in SD_WEBUI_LOCAL.roles

    assert ProviderCapability.controlnet in SD_WEBUI_LOCAL.capabilities_for(ProviderRole.image)
    assert ProviderCapability.controlnet not in GEMINI_COMPATIBLE.capabilities_for(ProviderRole.image)
    assert ProviderCapability.image_to_video in GEMINI_COMPATIBLE.capabilities_for(ProviderRole.video)
    assert get_preset("nonexistent") is None
    assert _extract({"data": [{"url": "u"}]}, "data[0].url") == "u"


def test_resolver_selects_per_role_and_never_exposes_key(monkeypatch):
    """图像选真实 provider、视频仍为 mock；配置视图只有密钥引用名。"""
    from app.modules.protocols.mock import MockGenerationPort

    monkeypatch.setenv("TEST_IMAGE_KEY", "secret-value")
    resolver = ProviderResolver(Settings(media_output_dir="./data/media"))
    result = resolver.select(
        "image", "gemini-compatible",
        api_key_ref="env:TEST_IMAGE_KEY",
    )
    assert result.provider_id == "gemini-compatible"
    assert result.enabled is True

    image_port = resolver.resolve("image")
    video_port = resolver.resolve("video")
    assert isinstance(image_port, HttpGenerationAdapter)
    assert isinstance(video_port, MockGenerationPort)  # 图像/视频不强制绑定

    config = resolver.configs()["image"]
    assert config.api_key_ref == "env:TEST_IMAGE_KEY"
    assert "secret-value" not in str(config.model_dump(mode="json", by_alias=True))
    assert get_port("video") is video_port or isinstance(get_port("video"), MockGenerationPort)

    with pytest.raises(ProviderSelectionError):
        resolver.select("image", "gemini-compatible", api_key_ref="sk-plaintext-key")


def test_resolver_rejects_missing_key_and_unknown_role():
    resolver = ProviderResolver(Settings())
    with pytest.raises(ProviderSelectionError, match="缺少 API Key"):
        ProviderResolver(Settings(image_provider="gemini-compatible")).resolve("image")
    with pytest.raises(ProviderSelectionError):
        resolver.select("video", "sd-webui-local")  # 该预设只支持图像


# ---------- 真实 HTTP 适配器 ----------


@pytest.mark.asyncio
async def test_http_image_adapter_calls_provider_and_records_controlnet_degradation(
    monkeypatch, tmp_path
):
    """不支持 ControlNet 的图像 API：请求里不带控制图，并在 degradeReason 说明。"""
    from app.contracts.protocols import ImageControl, ImageGenerationRequest
    from app.db import dispose_engine, init_engine, init_schema

    init_engine(Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'http.db'}"))
    await init_schema()

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": [{"b64_json": _png_base64()}]})

    _mock_client(monkeypatch, handler)
    adapter = HttpGenerationAdapter(
        AdapterConfig(
            preset=OPENAI_COMPATIBLE,
            role="image",
            api_key="test-key",
            base_url="https://provider.test/v1",
            model="gpt-image-1",
            output_dir=tmp_path / "media",
        )
    )
    req = ImageGenerationRequest(
        prompt="a cat",
        refImages=[],
        aspectRatio="16:9",
        control=ImageControl(mode="sketch", imageUrl="mock://sketch"),
        idemKey="img-1",
    )
    job = await adapter.submit(req)

    assert job.status.value == "done"
    assert job.result_url.startswith("file://")
    assert file_uri_to_path(job.result_url).is_file()
    assert "ControlNet" in (job.degrade_reason or "")
    assert seen and seen[0].url.path == "/v1/images/generations"
    assert seen[0].headers["authorization"] == "Bearer test-key"
    assert "controlnet" not in (seen[0].content or b"").decode("utf-8", errors="ignore")

    polled = await adapter.poll(job.job_id)
    assert polled.status.value == "done"
    assert polled.degrade_reason == job.degrade_reason
    await dispose_engine()


@pytest.mark.asyncio
async def test_http_image_adapter_sends_controlnet_when_preset_supports_it(
    monkeypatch, tmp_path
):
    """需要精确控制时才使用 ControlNet（本地 SD WebUI 预设），且请求带控制图。"""
    from app.contracts.protocols import ImageControl, ImageGenerationRequest
    from app.db import dispose_engine, init_engine, init_schema

    init_engine(Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'cn.db'}"))
    await init_schema()

    control_path = tmp_path / "sketch.png"
    Image.new("RGB", (8, 8), (0, 0, 0)).save(control_path, "PNG")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"images": [_png_base64()]})

    _mock_client(monkeypatch, handler)
    adapter = HttpGenerationAdapter(
        AdapterConfig(
            preset=SD_WEBUI_LOCAL,
            role="image",
            api_key="",
            base_url="http://127.0.0.1:7860/sdapi/v1",
            model="sd-xl",
            output_dir=tmp_path / "media",
        )
    )
    job = await adapter.submit(
        ImageGenerationRequest(
            prompt="pose",
            refImages=[],
            aspectRatio="1:1",
            control=ImageControl(
                mode="pose", imageUrl=control_path.resolve().as_uri(), strength=0.7
            ),
            idemKey="cn-1",
        )
    )
    assert job.degrade_reason is None
    body = (seen[0].content or b"").decode("utf-8")
    assert "controlnet" in body and "input_image" in body
    assert seen[0].url.path == "/sdapi/v1/txt2img"
    await dispose_engine()


@pytest.mark.asyncio
async def test_http_video_adapter_polls_async_operation_and_saves_asset(
    monkeypatch, tmp_path
):
    """异步图生视频：submit 存外部 job id，poll 下载真实视频资产。"""
    from app.contracts.protocols import VideoGenerationRequest
    from app.db import dispose_engine, init_engine, init_schema

    init_engine(Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'video.db'}"))
    await init_schema()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"name": "models/veo/operations/op1"})
        if request.url.path.endswith("operations/op1"):
            return httpx.Response(200, json={
                "done": True,
                "response": {
                    "generatedVideos": [{"video": {"uri": "https://provider.test/out.mp4"}}]
                },
            })
        return httpx.Response(200, content=b"\x00\x00\x00\x18ftypmp42mock-mp4")

    _mock_client(monkeypatch, handler)
    adapter = HttpGenerationAdapter(
        AdapterConfig(
            preset=GEMINI_COMPATIBLE,
            role="video",
            api_key="k",
            base_url="https://provider.test/v1beta",
            model="veo-3.0-generate-001",
            output_dir=tmp_path / "media",
        )
    )
    job = await adapter.submit(
        VideoGenerationRequest(
            prompt="walk",
            refImages=[],
            aspectRatio="16:9",
            durationSec=4,
            idemKey="vid-1",
        )
    )
    assert job.status.value == "pending"
    job = await adapter.poll(job.job_id)
    assert job.status.value == "done"
    assert job.result_url.startswith("file://")
    assert file_uri_to_path(job.result_url).read_bytes().startswith(b"\x00\x00\x00\x18ftyp")
    await dispose_engine()


# ---------- 媒体引擎 / FFmpeg ----------


def test_ffmpeg_static_is_available_without_path_configuration(tmp_path):
    """环境里没有系统 ffmpeg 时，自动探测 node_modules/ffmpeg-static。"""
    from app.modules.production.service import build_media_config, media_engine_available

    settings = Settings(media_output_dir=str(tmp_path / "media"))
    media = build_media_config(settings)
    assert media_engine_available(media) is True
    assert Path(media.ffmpeg_path).is_file()
    assert "ffmpeg" in Path(media.ffmpeg_path).name.lower()


@pytest.mark.asyncio
async def test_compose_slideshow_really_runs_ffmpeg(tmp_path):
    """图片合成视频：落地 manifest + 真实执行 FFmpeg，产出可播放的 MP4。"""
    from app.modules.media.service import compose_slideshow
    from app.modules.production.service import build_media_config

    media = build_media_config(Settings(media_output_dir=str(tmp_path / "media")))
    result = await compose_slideshow(
        ["mock://shot-1", "mock://shot-2"],
        [1.0, 1.0],
        media,
        "smoke",
        srt_text="1\n00:00:00,000 --> 00:00:01,000\nmock subtitle\n",
    )

    assert result["outputUrl"].startswith("file://")
    output = file_uri_to_path(result["outputUrl"])
    assert output.is_file() and output.stat().st_size > 1000
    assert output.read_bytes()[4:8] == b"ftyp"
    assert result["command"][0] == media.ffmpeg_path
    assert "-c:s" in result["command"] and "mov_text" in result["command"]
    assert result["degradeReason"] is None


@pytest.mark.asyncio
async def test_compose_render_uses_ffmpeg_for_real_clips(tmp_path):
    """成片合成：真实 file:// 片段走 FFmpeg，mock 片段仍可降级冒烟。"""
    from app.modules.compose.service import _compose_render

    image = tmp_path / "frame.png"
    Image.new("RGB", (64, 36), (10, 20, 30)).save(image, "PNG")
    shots = [
        {"id": "s1", "durationSec": 1.0},
        {"id": "s2", "durationSec": 1.0},
    ]
    clips = [
        SimpleNamespace(shot_id="s1", url=image.resolve().as_uri(), duration_sec=1.0),
        SimpleNamespace(shot_id="s2", url=image.resolve().as_uri(), duration_sec=1.0),
    ]
    output, degrade, srt_path = await _compose_render(
        "spec-1", shots, clips, "1\n00:00:00,000 --> 00:00:01,000\nhi\n"
    )
    assert output.startswith("file://")
    assert file_uri_to_path(output).is_file()
    assert degrade is None
    assert srt_path and Path(srt_path).is_file()

    mock_clips = [
        SimpleNamespace(shot_id="s1", url="mock://asset/a", duration_sec=1.0)
    ]
    output, degrade, _ = await _compose_render("spec-2", shots[:1], mock_clips, "")
    assert output == "mock://compose/spec-2.mp4"
    assert "mock://" in (degrade or "")


def test_production_plan_does_not_require_video_model_for_slideshow(tmp_path):
    """规则：图片合成视频不要求视频生成模型；图生视频才要求。"""
    from app.contracts.production import VideoProductionMode
    from app.modules.production.service import (
        build_media_config,
        build_provider_configs,
        plan_production,
    )

    settings = Settings(media_output_dir=str(tmp_path / "media"))
    configs = build_provider_configs(settings)
    media = build_media_config(settings)

    slideshow = plan_production(VideoProductionMode.slideshow, configs, media)
    assert slideshow.feasible is True
    assert slideshow.requires_video_model is False

    i2v = plan_production(VideoProductionMode.image_to_video, configs, media)
    assert i2v.requires_video_model is True
    assert i2v.feasible is False
    assert "未配置图生视频" in (i2v.blocked_reason or "")


# ---------- HTTP 路由 ----------


@pytest.mark.asyncio
async def test_config_endpoints_and_provider_selection(client, monkeypatch):
    """配置中心接口：三层角色 + 可选预设 + 媒体引擎可用性；切换只传引用。"""
    monkeypatch.setenv("TEST_SELECT_KEY", "hidden-secret")

    configs = await client.get("/config/providers")
    assert configs.status_code == 200
    roles = {item["role"] for item in configs.json()["items"]}
    assert roles == {"llm", "image", "video"}
    assert any(p["id"] == "sd-webui-local" for p in configs.json()["presets"])
    assert "hidden-secret" not in configs.text

    media = await client.get("/config/media")
    assert media.status_code == 200
    assert media.json()["available"] is True

    selected = await client.post("/config/providers/select", json={
        "role": "image",
        "providerId": "gemini-compatible",
        "apiKeyRef": "env:TEST_SELECT_KEY",
    })
    assert selected.status_code == 200
    assert selected.json()["providerId"] == "gemini-compatible"
    after = await client.get("/config/providers")
    by_role = {item["role"]: item for item in after.json()["items"]}
    assert by_role["image"]["apiKeyRef"] == "env:TEST_SELECT_KEY"
    assert by_role["video"]["enabled"] is False  # 图像切换不影响视频
    assert "hidden-secret" not in after.text

    plan = await client.post("/production/plan", json={"mode": "slideshow"})
    assert plan.status_code == 200
    assert plan.json()["feasible"] is True
    assert plan.json()["requiresVideoModel"] is False


@pytest.mark.asyncio
async def test_media_slideshow_endpoint_creates_mp4(client):
    """POST /media/slideshow 走真实 FFmpeg，返回可访问的 file:// MP4。"""
    response = await client.post("/media/slideshow", json={
        "imageUrls": ["mock://a", "mock://b"],
        "durations": [1.0, 1.0],
        "idemKey": "endpoint-smoke",
        "srtText": "1\n00:00:00,000 --> 00:00:01,000\nhello\n",
    })
    assert response.status_code == 200
    payload = response.json()
    assert payload["outputUrl"].startswith("file://")
    assert file_uri_to_path(payload["outputUrl"]).is_file()
    assert payload["degradeReason"] is None

