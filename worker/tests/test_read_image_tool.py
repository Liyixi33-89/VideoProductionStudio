"""read_image 工具：本地读取 + OpenAI tool_calls 回灌 + 草稿生成集成。"""

from __future__ import annotations

import json
from dataclasses import replace

import httpx
import pytest
from PIL import Image

from app.modules.spec import llm as llm_mod
from app.modules.spec.llm import LLMConfig, LLMError, chat_json_with_tools
from app.modules.tools.read_image import ReadImageError, ReadImageTool


def _make_image(path, size=(16, 16), mode="RGB") -> None:
    Image.new(mode, size, (10, 20, 30)).save(path, "PNG")


# ---------- 工具本身 ----------


def test_read_image_execute_returns_text_and_image_parts(tmp_path):
    target = tmp_path / "ref.png"
    _make_image(target, mode="RGBA")
    tool = ReadImageTool(allowed_roots=(tmp_path.resolve(),))

    parts = tool.execute(str(target))

    assert [part["type"] for part in parts] == ["text", "image_url"]
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert "ref.png" in parts[0]["text"]


def test_read_image_accepts_relative_path(tmp_path):
    target = tmp_path / "ref.png"
    _make_image(target)
    tool = ReadImageTool(allowed_roots=(tmp_path.resolve(),))

    parts = tool.execute("ref.png")

    assert parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_read_image_rejects_traversal_and_outside_files(tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "secret.png"
    _make_image(outside)
    tool = ReadImageTool(allowed_roots=(allowed.resolve(),))

    with pytest.raises(ReadImageError):
        tool.execute(str(allowed / ".." / "secret.png"))
    with pytest.raises(ReadImageError):
        tool.execute(str(outside))


def test_read_image_rejects_non_image_and_oversize(tmp_path):
    note = tmp_path / "note.txt"
    note.write_text("not an image", encoding="utf-8")
    big = tmp_path / "big.png"
    _make_image(big)
    tool = ReadImageTool(allowed_roots=(tmp_path.resolve(),))

    with pytest.raises(ReadImageError):
        tool.execute(str(note))
    with pytest.raises(ReadImageError):
        replace(tool, max_bytes=1).execute(str(big))


# ---------- tool_calls 循环 ----------


@pytest.mark.asyncio
async def test_chat_json_with_tools_feeds_image_back_and_parses_json(monkeypatch, tmp_path):
    image = tmp_path / "panel.png"
    _make_image(image)
    tool = ReadImageTool(allowed_roots=(tmp_path.resolve(),))
    requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) == 1:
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
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "read_image",
                                            "arguments": json.dumps({"path": str(image)}),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": '{"ok": true}'}}]}
        )

    original = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original(*args, **kwargs)

    monkeypatch.setattr(llm_mod.httpx, "AsyncClient", factory)
    config = LLMConfig("http://llm.test/v1", "k", "hy4-flash", api_kind="openai")

    result = await chat_json_with_tools(config, "system", "user", tool)

    assert result == {"ok": True}
    assert len(requests) == 2
    assert requests[0]["tools"][0]["function"]["name"] == "read_image"
    assert requests[0]["tool_choice"] == "auto"
    assert requests[1]["messages"][-2]["role"] == "assistant"
    tool_message = requests[1]["messages"][-1]
    assert tool_message["role"] == "tool"
    assert tool_message["tool_call_id"] == "call_1"
    assert tool_message["content"][1]["type"] == "image_url"


@pytest.mark.asyncio
async def test_chat_json_with_tools_reports_tool_errors_and_limits_rounds(monkeypatch, tmp_path):
    tool = ReadImageTool(allowed_roots=(tmp_path.resolve(),))
    requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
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
                                    "id": f"call_{len(requests)}",
                                    "type": "function",
                                    "function": {
                                        "name": "read_image",
                                        "arguments": json.dumps({"path": "missing.png"}),
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
        )

    original = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original(*args, **kwargs)

    monkeypatch.setattr(llm_mod.httpx, "AsyncClient", factory)
    config = LLMConfig("http://llm.test/v1", "k", "hy4-flash", api_kind="openai")

    with pytest.raises(LLMError, match="工具调用超过"):
        await chat_json_with_tools(config, "system", "user", tool, max_rounds=2)

    assert len(requests) == 2
    assert "error" in requests[1]["messages"][-1]["content"]


@pytest.mark.asyncio
async def test_chat_json_with_tools_rejects_non_openai_provider(tmp_path):
    config = LLMConfig("http://llm.test/v1", "k", "claude", api_kind="anthropic")
    tool = ReadImageTool(allowed_roots=(tmp_path.resolve(),))
    with pytest.raises(LLMError, match="仅支持 openai"):
        await chat_json_with_tools(config, "system", "user", tool)


# ---------- 草稿生成集成 ----------


@pytest.mark.asyncio
async def test_generate_spec_draft_enables_tool_for_openai_provider(monkeypatch, tmp_path):
    from app.modules.spec import service as spec_service

    image = tmp_path / "ref.png"
    _make_image(image)
    monkeypatch.setenv("WORKER_READ_IMAGE_ALLOWED_DIRS", str(tmp_path))
    captured: dict = {}

    async def fake_chat_structured(config, system, user, response_model, **kwargs):
        captured["system"] = system
        captured["tools"] = kwargs.get("tools")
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

    draft = await spec_service.generate_spec_draft(config, "drama", "idea", image_paths=[str(image)])

    assert draft["storyBible"]["style"] == "anime-clean"
    assert isinstance(captured["tools"], list)
    assert isinstance(captured["tools"][0], ReadImageTool)
    assert str(image) in captured["system"]
    # 解读约束：要求按角色/场景/构图/画风四维解读并落到既有字段
    for keyword in ("角色外观", "场景环境", "构图与镜头", "氛围与画风", "character.appearance"):
        assert keyword in captured["system"]
