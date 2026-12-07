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
    """
    url, headers, body, text_path = _build_request(config, system, user, max_tokens)

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(url, headers=headers, json=body)
    except httpx.HTTPError as exc:
        raise LLMError(f"LLM 请求失败: {exc}") from exc

    if resp.status_code >= 400:
        raise LLMError(f"LLM 返回 {resp.status_code}: {resp.text[:200]}")

    data = resp.json()
    text = _extract_llm_text(data, config.api_kind, text_path)

    if not text:
        raise LLMOutputError("LLM 响应无 text 内容块")
    return _extract_json(text if isinstance(text, str) else str(text))
