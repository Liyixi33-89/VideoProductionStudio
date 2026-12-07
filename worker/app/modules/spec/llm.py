"""LLM 客户端：M1 对话收敛的结构化输出（多模态理解层）。

支持 anthropic / openai / gemini 三种兼容协议，由 LLM_PROVIDER 选择；
本模块只负责「发请求 + 从响应提取 JSON」，不落库、不做业务校验。

LLM 输出协议：要求模型返回严格 JSON（spec 草稿），不做自由文本；
提取失败（无 JSON / 解析失败）抛 LLMOutputError，交由上层重试或提示。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

import httpx

from ..protocols.http_adapter import _extract
from ..tools.base import LLMTool
from ..tools.read_image import ReadImageTool


class LLMError(RuntimeError):
    """LLM 调用失败（网络/认证/状态码非 2xx）。"""


class LLMOutputError(ValueError):
    """LLM 返回无法解析为 JSON（输出协议违约）。"""


@dataclass(frozen=True)
class LLMConfig:
    base_url: str
    api_key: str
    model: str
    api_kind: str = "anthropic"


_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)
# 尾随逗号：LLM 常输出 {...,} / [...,]，标准 json.loads 会失败
_TRAILING_COMMA_RE = re.compile(r",(\s*[}\]])")


def _strip_trailing_commas(text: str) -> str:
    """去除 JSON 中的尾随逗号（不改字符串内逗号，仅对象/数组收尾前的逗号）。"""
    return _TRAILING_COMMA_RE.sub(r"\1", text)


def _extract_json(text: str) -> dict:
    """从 LLM 文本输出中提取 JSON 对象。

    兼容三种形态：纯 JSON、```json ... ``` 代码块、夹在前后缀中的 JSON。
    解析链：标准 json.loads → 去尾随逗号 → json5 容错（容忍缺逗号/单引号/注释）。
    """
    if not text or not text.strip():
        raise LLMOutputError("LLM 返回空文本")

    # 优先取代码块
    fenced = _JSON_FENCE_RE.search(text)
    candidate = fenced.group(1) if fenced else text

    def _parse(s: str):
        # 1) 标准 JSON
        try:
            return json.loads(s)
        except json.JSONDecodeError:
            pass
        # 2) 去尾随逗号
        try:
            return json.loads(_strip_trailing_commas(s))
        except json.JSONDecodeError:
            pass
        # 3) json5 容错（缺逗号/单引号/尾随逗号/注释）
        try:
            import json5

            return json5.loads(s)
        except Exception:
            raise

    # 直接尝试解析
    try:
        parsed = _parse(candidate)
    except Exception:
        # 夹在前后缀中：截取第一个 { 到最后一个 }
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise LLMOutputError("LLM 输出无 JSON 对象")
        try:
            parsed = _parse(candidate[start : end + 1])
        except Exception as exc:
            raise LLMOutputError(f"JSON 解析失败: {exc}") from exc

    if not isinstance(parsed, dict):
        raise LLMOutputError("LLM 输出 JSON 不是对象")
    return parsed


def _build_request(
    config: LLMConfig, system: str, user: str, max_tokens: int
) -> tuple[str, dict[str, str], dict, str]:
    """按 provider 协议构造 (url, headers, body, textPath)。"""
    base = config.base_url.rstrip("/")
    if config.api_kind == "openai":
        return (
            base + "/chat/completions",
            {
                "Authorization": f"Bearer {config.api_key}",
                "content-type": "application/json",
            },
            {
                "model": config.model,
                "max_tokens": max_tokens,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            "choices[0].message.content",
        )
    if config.api_kind == "gemini":
        return (
            base + f"/models/{config.model}:generateContent",
            {"x-goog-api-key": config.api_key, "content-type": "application/json"},
            {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {"maxOutputTokens": max_tokens},
            },
            "candidates[0].content.parts[0].text",
        )
    return (
        base + "/v1/messages",
        {
            "x-api-key": config.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        {
            "model": config.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        },
        "content[0].text",
    )


# OpenAI 兼容供应商的响应字段并不统一：推理模型常把文本放在 reasoning_content，
# 流式网关可能用 delta.content；主字段为空时依次回退，避免误判为「无响应」。
_OPENAI_TEXT_CANDIDATES = (
    "choices[0].message.content",
    "choices[0].message.reasoning_content",
    "choices[0].delta.content",
    "choices[0].text",
    "text",
)


def _extract_llm_text(data: Any, api_kind: str, text_path: str) -> str:
    if api_kind == "anthropic":
        blocks = data.get("content", []) if isinstance(data, dict) else []
        return "".join(
            str(block.get("text", ""))
            for block in blocks
            if isinstance(block, dict) and block.get("type", "text") == "text"
        )
    if api_kind == "gemini":
        return str(_extract(data, text_path) or "")
    seen: set[str] = set()
    for path in (text_path, *_OPENAI_TEXT_CANDIDATES):
        if path in seen:
            continue
        seen.add(path)
        value = _extract(data, path)
        if isinstance(value, str) and value.strip():
            return value
        if isinstance(value, list):
            joined = "".join(
                str(part.get("text", "")) for part in value if isinstance(part, dict)
            )
            if joined.strip():
                return joined
    return ""


async def chat_raw(config: LLMConfig, system: str, user: str, max_tokens: int = 64) -> tuple[int, str]:
    """最小认证/连通性测试：返回 (HTTP 状态码, 文本片段)，不要求模型输出 JSON。"""
    url, headers, body, text_path = _build_request(config, system, user, max_tokens)
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, headers=headers, json=body)
    except httpx.HTTPError as exc:
        raise LLMError(f"LLM 请求失败: {exc}") from exc
    if resp.status_code >= 400:
        raise LLMError(f"LLM 返回 {resp.status_code}: {resp.text[:200]}")
    try:
        data = resp.json()
    except ValueError as exc:
        raise LLMOutputError("LLM 响应不是 JSON") from exc
    text = _extract_llm_text(data, config.api_kind, text_path)
    return resp.status_code, str(text)[:500]


async def chat_json(config: LLMConfig, system: str, user: str, max_tokens: int = 8192) -> dict:
    """调用 LLM 并返回结构化 JSON（dict）。

    - 认证按 api_kind 选择；明文密钥只进请求头，不落日志。
    - 状态码非 2xx 抛 LLMError；输出非 JSON 抛 LLMOutputError。
    - 这是 Instructor 不可用时的兜底通道（json5 容错解析）。
    """
    text = await _request_text(config, system, user, max_tokens, timeout=120.0)
    return _extract_json_any(text)


async def _request_text(
    config: LLMConfig, system: str, user: str, max_tokens: int, timeout: float
) -> str:
    """发请求并取回文本内容（供 chat_json / chat_structured 共用）。"""
    url, headers, body, text_path = _build_request(config, system, user, max_tokens)

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, headers=headers, json=body)
    except httpx.HTTPError as exc:
        raise LLMError(f"LLM 请求失败: {exc}") from exc

    if resp.status_code >= 400:
        raise LLMError(f"LLM 返回 {resp.status_code}: {resp.text[:200]}")

    data = resp.json()
    text = _extract_llm_text(data, config.api_kind, text_path)
    if not text:
        raise LLMOutputError("LLM 响应无 text 内容块")
    return text if isinstance(text, str) else str(text)


def _extract_json_any(text: str) -> dict:
    """从文本提取 JSON dict（json5 容错兜底，独立于 Instructor）。"""
    return _extract_json(text)


async def chat_json_with_tools(
    config: LLMConfig,
    system: str,
    user: str,
    tools: LLMTool | list[LLMTool],
    max_tokens: int = 8192,
    max_rounds: int = 4,
    timeout: float = 120.0,
) -> dict:
    """OpenAI 兼容 chat/completions + tool_calls 循环（可调度多个内置工具）。

    流程：带上 tools 声明发请求 → 模型返回 tool_calls → worker 按工具名调度执行，
    把图片/文本以 tool message 回灌 → 下一轮请求 → 直到模型输出 JSON。

    - 仅支持 api_kind=openai（hy4-flash 的 supportsToolCall=true）；其它协议抛 LLMError。
    - 每轮工具的异常以 {"error": ...} 回灌给模型，让它自行纠正参数，而不是直接中断。
    - max_rounds 防止模型反复调用工具造成死循环。
    - 输出仍走既有的 json5 容错解析，失败语义与 chat_json 一致。
    """
    if config.api_kind != "openai":
        raise LLMError("内置工具仅支持 openai 兼容 provider")

    tool_list = list(tools) if isinstance(tools, (list, tuple)) else [tools]
    if not tool_list:
        raise LLMError("未提供任何内置工具")
    by_name = {tool.name: tool for tool in tool_list}
    specs = [tool.build_spec() for tool in tool_list]

    url, headers, _body, text_path = _build_request(config, system, user, max_tokens)
    messages: list[dict[str, object]] = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]

    for _round in range(max_rounds):
        body: dict[str, object] = {
            "model": config.model,
            "max_tokens": max_tokens,
            "messages": messages,
            "tools": specs,
            "tool_choice": "auto",
        }
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.post(url, headers=headers, json=body)
        except httpx.HTTPError as exc:
            raise LLMError(f"LLM 请求失败: {exc}") from exc
        if resp.status_code >= 400:
            raise LLMError(f"LLM 返回 {resp.status_code}: {resp.text[:200]}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise LLMOutputError("LLM 响应不是 JSON") from exc

        message = _extract(data, "choices[0].message")
        if not isinstance(message, dict):
            raise LLMOutputError("LLM 响应无 message 内容块")
        tool_calls = message.get("tool_calls") or []
        if not isinstance(tool_calls, list) or not tool_calls:
            text = _extract_llm_text(data, config.api_kind, text_path)
            if not text:
                raise LLMOutputError("LLM 响应无 text 内容块")
            return _extract_json_any(text)

        # 必须先回显 assistant 的 tool_calls，再逐条附上 tool 结果（OpenAI 协议要求）
        messages.append(
            {
                "role": "assistant",
                "content": message.get("content") or "",
                "tool_calls": tool_calls,
            }
        )
        for call in tool_calls:
            if not isinstance(call, dict):
                continue
            call_id = str(call.get("id") or "")
            function = call.get("function") or {}
            name = function.get("name")
            selected = by_name.get(name)
            if selected is None:
                content: object = {"error": f"未知工具: {name}"}
            else:
                try:
                    arguments = function.get("arguments") or "{}"
                    args = json.loads(arguments) if isinstance(arguments, str) else arguments
                    content = await selected.run(args if isinstance(args, dict) else {})
                except ValueError as exc:
                    content = {"error": str(exc)}
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": content,
                }
            )

    raise LLMError(f"工具调用超过 {max_rounds} 轮仍未返回 JSON")


async def chat_structured(
    config: LLMConfig,
    system: str,
    user: str,
    response_model: type,
    max_tokens: int = 8192,
    max_retries: int = 2,
    tool: ReadImageTool | None = None,
    max_rounds: int = 4,
    tools: list[LLMTool] | None = None,
) -> dict:
    """结构化输出通道（Instructor）：用 Pydantic schema 约束生成并在校验失败时自动重试。

    设计要点：
    - 走原生 HTTP（_build_request），保持多 provider 适配不变，不引入 openai SDK 的
      端点假设；Instructor 仅用其 schema 渲染 + 校验重试能力。
    - Instructor 不可用/调用失败时回退到 chat_json（json5 兜底），保证可用性。
    - 传入 tool / tools（read_image、generate_image）时改走 chat_json_with_tools 的
      tool_calls 循环，schema 仍注入 system 提示词；这条路径仅支持 openai 兼容 provider。
    - 返回 dict（camelCase wire 格式），交由上层 validators 注入元数据 + 契约校验。

    失败语义与 chat_json 一致：LLMError / LLMOutputError。
    """
    schema_json = _render_schema(response_model)
    augmented_system = (
        system
        + "\n\n必须严格输出一个满足以下 JSON Schema 的 JSON 对象（只输出 JSON，不要代码块或解释）：\n"
        + schema_json
    )

    active_tools = list(tools or []) + ([tool] if tool is not None else [])
    if active_tools:
        return await chat_json_with_tools(
            config, augmented_system, user, active_tools, max_tokens=max_tokens, max_rounds=max_rounds
        )

    try:
        from instructor import from_openai
        from openai import AsyncOpenAI
    except Exception as exc:  # noqa: BLE001 - instructor 未安装时回退
        raise LLMOutputError(f"instructor 不可用: {exc}") from exc

    # Instructor 的 OpenAI 兼容客户端：把 base_url 指向配置端点
    client = AsyncOpenAI(api_key=config.api_key, base_url=config.base_url.rstrip("/"))
    try:
        patched = from_openai(client)
        result = await patched.chat.completions.create(
            model=config.model,
            response_model=response_model,
            max_retries=max_retries,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": augmented_system},
                {"role": "user", "content": user},
            ],
        )
        if hasattr(result, "model_dump"):
            return result.model_dump(mode="json", by_alias=True)
        return dict(result)
    except Exception as exc:  # noqa: BLE001 - 任何失败回退到 json5 通道
        try:
            await client.close()
        except Exception:  # noqa: BLE001
            pass
        # 回退：原生 HTTP + json5 兜底解析
        text = await _request_text(config, augmented_system, user, max_tokens, timeout=120.0)
        return _extract_json_any(text)


def _render_schema(response_model: type) -> str:
    """把 Pydantic 模型渲染为 JSON Schema 文本（供提示词注入）。"""
    try:
        schema = response_model.model_json_schema(by_alias=True)
        return json.dumps(schema, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        return "{}"
