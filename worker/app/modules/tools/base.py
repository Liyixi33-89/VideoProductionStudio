"""LLM 内置工具的统一接口（供 chat_json_with_tools 的 tool_calls 循环调度）。"""

from __future__ import annotations

from typing import Any, Protocol


class LLMTool(Protocol):
    """可被 hy4-flash 通过 OpenAI function calling 调用的工具。

    name: 工具名，必须与模型返回的 tool_calls[].function.name 一致。
    build_spec(): OpenAI tools 声明。
    run(): 执行工具并返回 tool message 的 content（文本或 content parts）。
    """

    @property
    def name(self) -> str: ...

    def build_spec(self) -> dict[str, object]: ...

    async def run(self, arguments: dict[str, Any]) -> object: ...
