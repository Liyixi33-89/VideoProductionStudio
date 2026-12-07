"""LLM 草稿契约（Instructor response_model 专用）。

与 `contracts/spec.py` 的区别：这里的模型**不含服务端元数据字段**
（id / projectId / version / bibleVersionId），因为这些字段由服务端生成，
不该让 LLM 编造。Instructor 用这些模型约束生成，服务端拿到后再注入元数据。

枚举字段直接复用 spec 契约枚举，保证生成时就受限（非法值触发 Instructor 重试）。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .spec import (
    BubbleType,
    CameraMovement,
    HookType,
    IdentityProfile,
    PanelShape,
    ShotSize,
)


class DraftCharacter(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str
    description: str
    appearance: str
    costume: str
    reference_image_url: str | None = Field(default=None, alias="referenceImageUrl")
    voice_id: str | None = Field(default=None, alias="voiceId")
    emotion_tags: list[str] | None = Field(default=None, alias="emotionTags")
    identity_profile: IdentityProfile | None = Field(default=None, alias="identityProfile")


class DraftLocation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str
    description: str
    normalized_name: str = Field(alias="normalizedName")
    reference_image_url: str | None = Field(default=None, alias="referenceImageUrl")
    type: str | None = None
    time_of_day: str | None = Field(default=None, alias="timeOfDay")
    weather: str | None = None


class DraftStoryBible(BaseModel):
    """对话收敛输出的故事圣经（无 id/projectId/version）。"""

    model_config = ConfigDict(extra="ignore")

    logline: str
    genre: str
    style: str
    characters: list[DraftCharacter] = Field(default_factory=list)
    locations: list[DraftLocation] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)


class DraftShot(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    order: int = Field(ge=0)
    duration_sec: float = Field(gt=0, alias="durationSec")
    location_id: str | None = Field(default=None, alias="locationId")
    character_ids: list[str] = Field(default_factory=list, alias="characterIds")
    visual_prompt: str = Field(alias="visualPrompt")
    motion_prompt: str = Field(alias="motionPrompt")
    audio_cue: str | None = Field(default=None, alias="audioCue")
    dialogue: str | None = None
    shot_size: ShotSize | None = Field(default=None, alias="shotSize")
    camera_movement: CameraMovement | None = Field(default=None, alias="cameraMovement")
    hook: HookType | None = None
    emotion: str | None = None


class DraftShotList(BaseModel):
    """分镜表（无 id/projectId/bibleVersionId/version）。"""

    model_config = ConfigDict(extra="ignore")

    shots: list[DraftShot] = Field(default_factory=list)


class DraftMangaPanel(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    order: int = Field(ge=0)
    shape: PanelShape = PanelShape.rect
    visual_prompt: str = Field(alias="visualPrompt")
    bubble_text: list[str] = Field(default_factory=list, alias="bubbleText")
    shot_size: ShotSize | None = Field(default=None, alias="shotSize")
    hook: HookType | None = Field(default=None)
    bubble_type: BubbleType | None = Field(default=None, alias="bubbleType")
    character_ids: list[str] = Field(default_factory=list, alias="characterIds")
    location_id: str | None = Field(default=None, alias="locationId")


class DraftMangaPage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    index: int = Field(ge=0)
    panels: list[DraftMangaPanel] = Field(default_factory=list)
    layout_spec: dict[str, Any] = Field(default_factory=dict, alias="layoutSpec")


class DraftPanelScript(BaseModel):
    """分格脚本（无 id/projectId/bibleVersionId/version）。"""

    model_config = ConfigDict(extra="ignore")

    reading_direction: str = Field(default="rtl", alias="readingDirection")
    page_size: str = Field(default="webtoon", alias="pageSize")
    pages: list[DraftMangaPage] = Field(default_factory=list)


class DramaDraft(BaseModel):
    """drama 产线草稿：storyBible + shotList。"""

    model_config = ConfigDict(extra="ignore")

    story_bible: DraftStoryBible = Field(alias="storyBible")
    shot_list: DraftShotList = Field(alias="shotList")


class MangaDraft(BaseModel):
    """manga 产线草稿：storyBible + panelScript。"""

    model_config = ConfigDict(extra="ignore")

    story_bible: DraftStoryBible = Field(alias="storyBible")
    panel_script: DraftPanelScript = Field(alias="panelScript")


__all__ = [
    "DraftCharacter",
    "DraftLocation",
    "DraftMangaPage",
    "DraftMangaPanel",
    "DraftPanelScript",
    "DraftShot",
    "DraftShotList",
    "DraftStoryBible",
    "DramaDraft",
    "MangaDraft",
]