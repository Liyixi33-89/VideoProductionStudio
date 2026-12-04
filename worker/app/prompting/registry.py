"""Prompt Registry：所有产品级 prompt 注册于此，服务层不内联 systemPrompt。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class PromptAsset:
    id: str
    version: int
    task_type: str
    system_prompt: str
    user_prompt: Callable[[Any], str]


class PromptRegistry:
    def __init__(self) -> None:
        self._assets: dict[str, PromptAsset] = {}

    def register(self, asset: PromptAsset) -> None:
        self._assets[f"{asset.id}@{asset.version}"] = asset

    def get(self, prompt_id: str, version: int | None = None) -> PromptAsset | None:
        if version is not None:
            return self._assets.get(f"{prompt_id}@{version}")
        prefix = f"{prompt_id}@"
        versions = [
            int(key[len(prefix) :])
            for key in self._assets
            if key.startswith(prefix)
        ]
        if not versions:
            return None
        return self._assets.get(f"{prompt_id}@{max(versions)}")

    def list(self) -> list[PromptAsset]:
        return list(self._assets.values())


prompt_registry = PromptRegistry()
