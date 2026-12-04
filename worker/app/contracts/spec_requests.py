"""对话收敛契约（Pydantic 源）：对齐 shared/src/domain/spec-requests.ts。

LLM 产出的结构化草稿（SpecDraft）不携带 id/projectId/version 等由服务端生成的字段；
这些字段由 commit_spec 落库时补全。GenerateSpecRequest 是对话收敛的入参。
"""

from __future__ import annotations

from enum import Enum

from pydantic import Field

from .protocols import StrictModel
from .spec import PanelScript, ShotList, StoryBible


class ChatRole(str, Enum):
    user = "user"
    assistant = "assistant"


class ChatMessage(StrictModel):
    role: ChatRole
    content: str


class GenerateSpecRequest(StrictModel):
    project_id: str = Field(alias="projectId")
    kind: str  # drama | manga（校验放 service 层）
    idea: str = Field(min_length=1)
    history: list[ChatMessage] = Field(default_factory=list)


# LLM 草稿字段：StoryBible 去掉服务端生成字段
class StoryBibleDraft(StrictModel):
    logline: str
    genre: str
    style: str
    characters: list
    locations: list
    constraints: list[str] = Field(default_factory=list)


class ShotListDraft(StrictModel):
    shots: list


class PanelScriptDraft(StrictModel):
    reading_direction: str = Field(alias="readingDirection")
    page_size: str = Field(alias="pageSize")
    pages: list


class SpecDraft(StrictModel):
    story_bible: StoryBibleDraft = Field(alias="storyBible")
    shot_list: ShotListDraft | None = Field(default=None, alias="shotList")
    panel_script: PanelScriptDraft | None = Field(default=None, alias="panelScript")


__all__ = [
    "ChatMessage",
    "ChatRole",
    "GenerateSpecRequest",
    "SpecDraft",
]
