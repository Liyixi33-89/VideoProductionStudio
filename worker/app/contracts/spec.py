"""规格契约（Pydantic 源）：系列 / 剧集 / 资产库 / StoryBible / ShotList / Shot。

对齐 shared/src/domain/spec.ts 的 Zod 镜像。wire 格式用 camelCase，内部 snake_case。
本模块承载 ADR-2（追溯链）、ADR-3（逐镜门）、ADR-9（系列层级）与智能分镜结构化字段。
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import Field

from .protocols import StrictModel


class PipelineKind(str, Enum):
    drama = "drama"
    manga = "manga"


class ShotSize(str, Enum):
    extreme_close_up = "extreme_close_up"
    close_up = "close_up"
    medium = "medium"
    medium_long = "medium_long"
    long = "long"
    extreme_long = "extreme_long"
    full = "full"


class CameraMovement(str, Enum):
    static = "static"
    push_in = "push_in"
    pull_out = "pull_out"
    pan = "pan"
    tilt = "tilt"
    track = "track"
    follow = "follow"
    handheld = "handheld"
    zoom = "zoom"


class HookType(str, Enum):
    hook = "hook"
    reversal = "reversal"
    cliffhanger = "cliffhanger"
    none = "none"


class IdentityProfile(StrictModel):
    """FR-14 固定身份特征：换妆造不可改。"""

    face_shape: str = Field(alias="faceShape")
    features: str  # 五官描述
    eye_color: str = Field(alias="eyeColor")
    skin_tone: str = Field(alias="skinTone")
    marks: list[str] = Field(default_factory=list)  # 痣/疤痕等标志
    voice: str | None = None


class Character(StrictModel):
    id: str
    name: str
    description: str
    appearance: str  # 外貌锚点（不变项）
    costume: str  # 服装与体型（不变项）
    reference_image_url: str | None = Field(default=None, alias="referenceImageUrl")
    voice_id: str | None = Field(default=None, alias="voiceId")
    emotion_tags: list[str] | None = Field(default=None, alias="emotionTags")
    identity_profile: IdentityProfile | None = Field(default=None, alias="identityProfile")


class CharacterLook(StrictModel):
    """FR-14 角色妆造：与身份特征分离的可变外观，换妆造不重建角色。"""

    id: str
    character_id: str = Field(alias="characterId")
    version: int = Field(gt=0)
    outfit: str
    makeup: str | None = None
    hairstyle: str | None = None
    accessories: list[str] = Field(default_factory=list)
    episode_range: str | None = Field(default=None, alias="episodeRange")
    reference_image_url: str | None = Field(default=None, alias="referenceImageUrl")
    superseded_by_id: str | None = Field(default=None, alias="supersededById")


class LocationStateReference(StrictModel):
    """FR-19 场景多状态参考图：不同时间/天气状态。"""

    state: str
    reference_image_url: str = Field(alias="referenceImageUrl")


class Location(StrictModel):
    id: str
    name: str
    description: str
    normalized_name: str = Field(alias="normalizedName")
    reference_image_url: str | None = Field(default=None, alias="referenceImageUrl")
    # FR-19 场景多状态维度
    type: str | None = None
    time_of_day: str | None = Field(default=None, alias="timeOfDay")
    weather: str | None = None
    architecture_style: str | None = Field(default=None, alias="architectureStyle")
    environment_color: str | None = Field(default=None, alias="environmentColor")
    light_direction: str | None = Field(default=None, alias="lightDirection")
    state_reference_images: list[LocationStateReference] = Field(
        default_factory=list, alias="stateReferenceImages"
    )


class StoryBible(StrictModel):
    id: str
    project_id: str = Field(alias="projectId")
    series_id: str | None = Field(default=None, alias="seriesId")  # 系列级真相（ADR-9）
    version: int = Field(gt=0)
    logline: str
    genre: str
    style: str  # 画风：自由文本，或引用 VisualStyle 预设 id（如 "anime-clean"）
    characters: list[Character]
    locations: list[Location]
    constraints: list[str]
    approved_at: str | None = Field(default=None, alias="approvedAt")
    superseded_by_id: str | None = Field(default=None, alias="supersededById")


class Shot(StrictModel):
    id: str
    order: int = Field(ge=0)
    duration_sec: float = Field(gt=0, alias="durationSec")
    location_id: str | None = Field(default=None, alias="locationId")
    character_ids: list[str] = Field(alias="characterIds")
    visual_prompt: str = Field(alias="visualPrompt")
    motion_prompt: str = Field(alias="motionPrompt")
    audio_cue: str | None = Field(default=None, alias="audioCue")
    dialogue: str | None = None
    # 智能分镜结构化维度（非自由文本）
    shot_size: ShotSize | None = Field(default=None, alias="shotSize")
    camera_movement: CameraMovement | None = Field(default=None, alias="cameraMovement")
    hook: HookType | None = None
    emotion: str | None = None  # 本镜主导情绪标签
    # ADR-2 追溯链 / ADR-3 逐镜门
    source_shot_id: str | None = Field(default=None, alias="sourceShotId")
    approved_keyframe_version_id: str | None = Field(default=None, alias="approvedKeyframeVersionId")


class ShotList(StrictModel):
    id: str
    project_id: str = Field(alias="projectId")
    bible_version_id: str = Field(alias="bibleVersionId")
    version: int = Field(gt=0)
    shots: list[Shot]


class PanelShape(str, Enum):
    rect = "rect"
    tall = "tall"
    wide = "wide"
    circle = "circle"


class BubbleType(str, Enum):
    """气泡类型：对话/独白/旁白/拟声（FR-10A 结构化分镜）。"""

    dialogue = "dialogue"
    monologue = "monologue"
    narration = "narration"
    sfx = "sfx"


class BubbleAnchor(str, Enum):
    """气泡锚点：画面预留空白的方位（构图留白控制）。"""

    top_left = "top_left"
    top_right = "top_right"
    bottom_left = "bottom_left"
    bottom_right = "bottom_right"
    center = "center"


class MangaPanel(StrictModel):
    id: str
    order: int = Field(ge=0)
    shape: PanelShape
    visual_prompt: str = Field(alias="visualPrompt")
    bubble_text: list[str] = Field(alias="bubbleText")
    shot_size: ShotSize | None = Field(default=None, alias="shotSize")
    hook: HookType | None = Field(default=None)  # 卡点：钩子/反转/悬念（阅读节奏）
    bubble_type: BubbleType | None = Field(default=None, alias="bubbleType")
    bubble_position: dict[str, float] | None = Field(default=None, alias="bubblePosition")
    bubble_anchor: BubbleAnchor | None = Field(default=None, alias="bubbleAnchor")
    layout_hint: dict[str, Any] | None = Field(default=None, alias="layoutHint")
    character_ids: list[str] = Field(default_factory=list, alias="characterIds")
    location_id: str | None = Field(default=None, alias="locationId")  # 场景锚点（FR-10A.2）
    control: dict[str, Any] | None = None  # ControlNet：{mode, imageUrl, strength}
    effects: list[dict[str, Any]] = Field(default_factory=list)  # 视觉特效贴纸（P2）
    image_url: str | None = Field(default=None, alias="imageUrl")
    approved_at: str | None = Field(default=None, alias="approvedAt")


class MangaPage(StrictModel):
    id: str
    project_id: str = Field(alias="projectId")
    index: int = Field(ge=0)
    panels: list[MangaPanel]
    layout_spec: dict[str, Any] = Field(alias="layoutSpec")


class PanelScript(StrictModel):
    id: str
    project_id: str = Field(alias="projectId")
    bible_version_id: str = Field(alias="bibleVersionId")
    version: int = Field(gt=0)
    reading_direction: str = Field(alias="readingDirection")  # ltr | rtl | vertical
    page_size: str = Field(alias="pageSize")  # a4 | webtoon
    pages: list[MangaPage]


class SeriesStatus(str, Enum):
    drafting = "drafting"
    producing = "producing"
    completed = "completed"
    archived = "archived"


class Series(StrictModel):
    id: str
    title: str
    genre: str
    style: str  # 全系列统一画风
    status: SeriesStatus
    created_at: str = Field(alias="createdAt")
    updated_at: str = Field(alias="updatedAt")


class EpisodeStatus(str, Enum):
    outline = "outline"
    scripted = "scripted"
    producing = "producing"
    completed = "completed"


class Episode(StrictModel):
    id: str
    series_id: str = Field(alias="seriesId")
    index: int = Field(ge=0)
    title: str
    synopsis: str
    project_id: str = Field(alias="projectId")
    status: EpisodeStatus


class PropKind(str, Enum):
    prop = "prop"
    costume = "costume"
    scene = "scene"
    vehicle = "vehicle"
    other = "other"


class Prop(StrictModel):
    id: str
    series_id: str = Field(alias="seriesId")
    kind: PropKind
    name: str
    description: str
    reference_image_url: str | None = Field(default=None, alias="referenceImageUrl")
    tags: list[str] = Field(default_factory=list)


class VisualStyleKind(str, Enum):
    anime = "anime"
    manhwa = "manhwa"
    guofeng = "guofeng"
    realistic3d = "realistic3d"
    cyberpunk = "cyberpunk"
    watercolor = "watercolor"
    chibi = "chibi"


class VisualStyle(StrictModel):
    """画风预设：可编辑模板，StoryBible.style 可引用其 id 保证系列调性一致。"""

    id: str
    name: str
    kind: VisualStyleKind
    description: str
    prompt_prefix: str = Field(alias="promptPrefix")  # 注入生成提示词前的画风固定前缀
    negative_prompt: str | None = Field(default=None, alias="negativePrompt")
    builtin: bool = True


__all__ = [
    "CameraMovement",
    "Character",
    "CharacterLook",
    "Episode",
    "EpisodeStatus",
    "HookType",
    "IdentityProfile",
    "Location",
    "LocationStateReference",
    "MangaPage",
    "MangaPanel",
    "PanelScript",
    "PanelShape",
    "PipelineKind",
    "Prop",
    "PropKind",
    "Series",
    "SeriesStatus",
    "Shot",
    "ShotList",
    "BubbleAnchor",
    "BubbleType",
    "ShotSize",
    "StoryBible",
    "VisualStyle",
    "VisualStyleKind",
]
