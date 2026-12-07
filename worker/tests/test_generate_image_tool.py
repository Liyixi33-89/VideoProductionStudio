"""generate_image 工具：文生图代理 + tool_calls 调度 + 草稿集成。"""

from __future__ import annotations

import base64
import io
import json
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image

from app.config import Settings
from app.modules.spec.llm import LLMConfig, chat_json_with_tools
from app.modules.tools import generate_image as gen_mod
from app.modules.tools.generate_image import GenerateImageError, GenerateImageTool
from app.modules.tools.read_image import ReadImageTool


def _png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), (12, 34, 56)).save(buffer, "PNG")
    return buffer.getvalue()


def _tool(tmp_path) -> GenerateImageTool:
    return GenerateImageTool(
        base_url="https://tokenhub.tencentmaas.com/v1",
        api_key="test-key",
        model="hy-image-v3.0",
        output_dir=tmp_path,
    )


# llm.py 与 generate_image.py 共用同一个 httpx 模块对象：补丁必须基于真实类，
# 且一个测试里只能打一次补丁（用 handler 按 URL 分流）。
_REAL_ASYNC_CLIENT = httpx.AsyncClient


def _mock_client(monkeypatch, module, handler) -> None:
    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return _REAL_ASYNC_CLIENT(*args, **kwargs)

    monkeypatch.setattr(module.httpx, "AsyncClient", factory)


# ---------- 配置与参数 ----------


def test_from_settings_uses_hy4_preset_and_shared_llm_key(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_API_KEY", "shared-key")
    monkeypatch.setenv("WORKER_MEDIA_OUTPUT_DIR", str(tmp_path))

    tool = GenerateImageTool.from_settings()

    assert tool.base_url == "https://tokenhub.tencentmaas.com/v1"
    assert tool.model == "hy-image-v3.0"
    assert tool.api_key == "shared-key"
    assert tool.output_dir == tmp_path


def test_missing_key_raises(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("HY4_API_KEY", raising=False)
    monkeypatch.delenv("IMAGE_API_KEY", raising=False)
    monkeypatch.delenv("IMAGE_API_KEY_HY4_IMAGE", raising=False)
    with pytest.raises(GenerateImageError, match="缺少生图密钥"):
        GenerateImageTool.from_settings(Settings(image_api_key="", image_base_url="", image_model=""))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments, match",
    [
        ({"prompt": "  "}, "prompt 不能为空"),
        ({"prompt": "一只猫", "size": "999x999"}, "不支持的尺寸"),
        ({"prompt": "x" * 1001}, "超过"),
    ],
)
async def test_invalid_arguments_rejected(tmp_path, arguments, match):
    with pytest.raises(GenerateImageError, match=match):
        await _tool(tmp_path).run(arguments)


# ---------- 生图请求 ----------


@pytest.mark.asyncio
async def test_run_posts_to_images_endpoint_and_returns_image_parts(monkeypatch, tmp_path):
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert str(request.url) == "https://tokenhub.tencentmaas.com/v1/images/generations"
        assert request.headers["Authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        assert body == {
            "model": "hy-image-v3.0",
            "prompt": "一只戴帽子的猫",
            "n": 1,
            "size": "1024x1024",
        }
        return httpx.Response(
            200,
            json={"data": [{"b64_json": base64.b64encode(_png_bytes()).decode("ascii")}]},
        )

    _mock_client(monkeypatch, gen_mod, handler)
    parts = await _tool(tmp_path).run({"prompt": "一只戴帽子的猫"})

    assert len(requests) == 1
    assert parts[0]["type"] == "text"
    assert parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert list(tmp_path.glob("hy4-image-*.png")), "生成的图片应落盘到媒体目录"


@pytest.mark.asyncio
async def test_run_downloads_url_asset(monkeypatch, tmp_path):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        if request.method == "POST":
            return httpx.Response(200, json={"data": [{"url": "https://img.test/out.png"}]})
        return httpx.Response(200, content=_png_bytes())

    _mock_client(monkeypatch, gen_mod, handler)
    parts = await _tool(tmp_path).run({"prompt": "城市夜景", "size": "1536x1024"})

    assert calls == ["POST", "GET"]
    assert parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


@pytest.mark.asyncio
async def test_run_surfaces_provider_errors(monkeypatch, tmp_path):
    modes = ["401", "empty"]

    def handler(request: httpx.Request) -> httpx.Response:
        if modes.pop(0) == "401":
            return httpx.Response(401, text="unauthorized")
        return httpx.Response(200, json={"data": []})

    _mock_client(monkeypatch, gen_mod, handler)
    with pytest.raises(GenerateImageError, match="生图服务返回 401"):
        await _tool(tmp_path).run({"prompt": "一只猫"})

    with pytest.raises(GenerateImageError, match="既没有 b64_json 也没有 url"):
        await _tool(tmp_path).run({"prompt": "一只猫"})


# ---------- 多工具调度 ----------


@pytest.mark.asyncio
async def test_chat_json_with_tools_dispatches_generate_image(monkeypatch, tmp_path):
    image = tmp_path / "ref.png"
    Image.new("RGB", (16, 16), (1, 2, 3)).save(image, "PNG")

    llm_requests: list[dict] = []

    def combined_handler(request: httpx.Request) -> httpx.Response:
        if "tokenhub.tencentmaas.com" in str(request.url):
            return httpx.Response(
                200,
                json={"data": [{"b64_json": base64.b64encode(_png_bytes()).decode("ascii")}]},
            )
        return llm_handler(request)

    def llm_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        llm_requests.append(body)
        if len(llm_requests) == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_gen",
                                        "type": "function",
                                        "function": {
                                            "name": "generate_image",
                                            "arguments": json.dumps({"prompt": "一只猫"}),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"ok": true}'}}]}
        )

    _mock_client(monkeypatch, gen_mod, combined_handler)
    tools: list = [ReadImageTool(allowed_roots=(tmp_path.resolve(),)), _tool(tmp_path)]
    config = LLMConfig("http://llm.test/v1", "k", "hy4-flash", api_kind="openai")

    result = await chat_json_with_tools(config, "system", "user", tools)

    assert result == {"ok": True}
    assert {spec["function"]["name"] for spec in llm_requests[0]["tools"]} == {
        "read_image",
        "generate_image",
    }
    tool_message = llm_requests[1]["messages"][-1]
    assert tool_message["role"] == "tool"
    assert tool_message["content"][1]["type"] == "image_url"


@pytest.mark.asyncio
async def test_generate_spec_draft_registers_both_tools(monkeypatch, tmp_path):
    from app.modules.spec import service as spec_service

    monkeypatch.setenv("LLM_API_KEY", "shared-key")
    monkeypatch.setenv("WORKER_MEDIA_OUTPUT_DIR", str(tmp_path))
    captured: dict = {}

    async def fake_chat_structured(config, system, user, response_model, **kwargs):
        captured["tools"] = kwargs.get("tools")
        captured["system"] = system
        return {
            "storyBible": {
                "logline": "都市逆袭",
                "genre": "drama",
                "style": "anime-clean",
                "characters": [],
                "locations": [],
                "constraints": [],
            },
            "shotList": {
                "shots": [
                    {
                        "id": "s1",
                        "order": 0,
                        "durationSec": 4.0,
                        "characterIds": [],
                        "visualPrompt": "特写",
                        "motionPrompt": "推近",
                        "shotSize": "close_up",
                        "cameraMovement": "push_in",
                        "hook": "hook",
                    }
                ]
            },
        }

    monkeypatch.setattr(spec_service, "chat_structured", fake_chat_structured)
    config = LLMConfig("http://llm.test/v1", "k", "hy4-flash", api_kind="openai")

    await spec_service.generate_spec_draft(config, "drama", "idea", enable_image_generation=True)

    assert {tool.name for tool in captured["tools"]} == {"read_image", "generate_image"}
    assert "generate_image" in captured["system"]
    # 生图 prompt 约束：主体/画风/构图/光线色调，且与 storyBible.style 一致
    for keyword in ("主体与动作", "storyBible.style", "构图与景别", "光线色调"):
        assert keyword in captured["system"]


# ---------- hy4-flash / hy4-image 单独处理 ----------


def test_from_settings_falls_back_to_resolver_key(monkeypatch, tmp_path):
    """桌面端加密保存的 Key 不在进程环境里，应从 resolver（DB 预载）取。"""
    from app.modules.protocols import resolver as resolver_mod

    for name in ("LLM_API_KEY", "HY4_API_KEY", "IMAGE_API_KEY", "IMAGE_API_KEY_HY4_IMAGE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("WORKER_MEDIA_OUTPUT_DIR", str(tmp_path))

    fake_config = SimpleNamespace(
        api_key="db-preloaded-key",
        base_url="https://tokenhub.tencentmaas.com/v1",
        model="hy-image-v3.0",
    )
    monkeypatch.setattr(
        resolver_mod,
        "get_resolver",
        lambda: SimpleNamespace(resolve=lambda role: SimpleNamespace(config=fake_config)),
    )

    tool = GenerateImageTool.from_settings(Settings(image_api_key="", image_base_url="", image_model=""))
    assert tool.api_key == "db-preloaded-key"


@pytest.mark.asyncio
async def test_manga_image_submission_uses_generate_image_tool(monkeypatch, tmp_path):
    """hy4-image 画格走内置生图工具，不再走旧 HttpGenerationAdapter。"""
    from app.contracts.protocols import ImageGenerationRequest
    from app.modules.manga import service as manga_service
    from app.modules.tools import generate_image as gen_mod

    calls: list[tuple[str, str]] = []

    class FakeTool:
        async def generate_asset(self, prompt: str, size: str):
            calls.append((prompt, size))
            path = tmp_path / "panel.png"
            Image.new("RGB", (16, 16), (7, 8, 9)).save(path, "PNG")
            return path

    monkeypatch.setattr(
        gen_mod.GenerateImageTool,
        "from_settings",
        classmethod(lambda cls: FakeTool()),
    )
    port = SimpleNamespace(
        config=SimpleNamespace(preset=SimpleNamespace(id="hy4-image"))
    )
    req = ImageGenerationRequest(prompt="雨夜便利店", aspectRatio="16:9", idemKey="k1")

    job, reason = await manga_service._submit_image_with_fallback(port, req)

    assert reason is None
    assert job.result_url.startswith("file:///")
    assert calls == [("雨夜便利店", "1536x1024")]


@pytest.mark.asyncio
async def test_manga_image_submission_reports_real_tool_error(monkeypatch):
    """工具失败仍降级 mock，但 degradeReason 带真实异常信息，便于定位 401。"""
    from app.contracts.protocols import ImageGenerationRequest, JobStatus
    from app.modules.manga import service as manga_service
    from app.modules.tools import generate_image as gen_mod

    class BrokenTool:
        async def generate_asset(self, prompt: str, size: str):
            raise RuntimeError("生图服务返回 401: 密钥无效")

    class FakeJob:
        job_id = "mock-job"
        status = JobStatus.done
        result_url = "mock://asset/x"
        degrade_reason = None

    class FakeMockPort:
        async def submit(self, req):
            return FakeJob()

        async def poll(self, job_id):
            return FakeJob()

    monkeypatch.setattr(manga_service, "mock_image_port", FakeMockPort())
    monkeypatch.setattr(
        gen_mod.GenerateImageTool,
        "from_settings",
        classmethod(lambda cls: BrokenTool()),
    )
    port = SimpleNamespace(
        config=SimpleNamespace(preset=SimpleNamespace(id="hy4-image"))
    )
    req = ImageGenerationRequest(prompt="x", aspectRatio="1:1", idemKey="k2")

    job, reason = await manga_service._submit_image_with_fallback(port, req)

    assert "401" in reason and "密钥无效" in reason
    assert job.result_url.startswith("mock://")
