"""生成契约（Pydantic 源），对齐 shared/src/ports/generation.ts 的 Zod 镜像。

wire 格式用 camelCase（与 Zod 一致），Python 内部用 snake_case；通过 alias 双向映射。
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    # alias 让线上 JSON 与 TS Zod 字段名一致；populate_by_name 允许内部 snake_case 构造
    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        serialize_by_alias=True,
        use_enum_values=True,
    )


class Capabilities(StrictModel):
    supports_ref_images: bool = Field(alias="supportsRefImages")
    max_ref_images: int | None = Field(default=None, alias="maxRefImages")
    supports_first_last_frame: bool | None = Field(default=None, alias="supportsFirstLastFrame")
    supports_image_to_video: bool = Field(alias="supportsImageToVideo")
    max_duration_sec: float | None = Field(default=None, alias="maxDurationSec")
    native_audio: bool | None = Field(default=None, alias="nativeAudio")
    supports_audio_input: bool | None = Field(default=None, alias="supportsAudioInput")
    supports_voice_cloning: bool | None = Field(default=None, alias="supportsVoiceCloning")
    supports_inpainting: bool | None = Field(default=None, alias="supportsInpainting")
    supports_outpainting: bool | None = Field(default=None, alias="supportsOutpainting")
    supports_controlnet: bool | None = Field(default=None, alias="supportsControlnet")


class Pricing(StrictModel):
    cost_per_image: float | None = Field(default=None, alias="costPerImage")
    cost_per_second: float | None = Field(default=None, alias="costPerSecond")
    cost_per_1k_chars: float | None = Field(default=None, alias="costPer1kChars")
    currency: str


class ProtocolMode(str, Enum):
    builtin = "builtin"
    custom = "custom"


class AuthScheme(str, Enum):
    bearer = "bearer"
    header = "header"
    none = "none"


class ProtocolDescriptor(StrictModel):
    id: str
    name: str
    mode: ProtocolMode
    base_url: str = Field(alias="baseUrl")
    auth_scheme: AuthScheme = Field(alias="authScheme")
    request_mapping: dict[str, Any] = Field(alias="requestMapping")
    response_mapping: dict[str, Any] = Field(alias="responseMapping")
    capabilities: Capabilities
    pricing: Pricing | None = None
    # 故障转移链：主协议不可用时，按顺序尝试备用协议（FR-11.4）
    fallback_protocol_ids: list[str] = Field(default_factory=list, alias="fallbackProtocolIds")


class ControlMode(str, Enum):
    """ControlNet 控制模式：草图垫图 / 骨架姿势 / 深度。"""

    sketch = "sketch"
    pose = "pose"
    depth = "depth"


class ImageControl(StrictModel):
    """ControlNet 控制参数：用草图/骨架/深度图精准控制机位与构图（P2）。"""

    mode: ControlMode
    image_url: str = Field(alias="imageUrl")
    strength: float | None = Field(default=None, ge=0, le=1)


class ImageGenerationRequest(StrictModel):
    prompt: str
    negative_prompt: str | None = Field(default=None, alias="negativePrompt")
    ref_images: list[str] = Field(default_factory=list, alias="refImages")
    aspect_ratio: str = Field(alias="aspectRatio")
    size: str | None = None
    control: ImageControl | None = None  # 不支持 ControlNet 的供应商忽略并记录
    idem_key: str = Field(alias="idemKey")


class VideoGenerationRequest(StrictModel):
    prompt: str
    negative_prompt: str | None = Field(default=None, alias="negativePrompt")
    keyframe_url: str | None = Field(default=None, alias="keyframeUrl")
    first_frame_url: str | None = Field(default=None, alias="firstFrameUrl")
    last_frame_url: str | None = Field(default=None, alias="lastFrameUrl")
    ref_images: list[str] = Field(default_factory=list, alias="refImages")
    aspect_ratio: str = Field(alias="aspectRatio")
    duration_sec: float = Field(gt=0, alias="durationSec")
    mute_generated_audio: bool = Field(default=True, alias="muteGeneratedAudio")
    idem_key: str = Field(alias="idemKey")


class TTSRequest(StrictModel):
    text: str
    voice_id: str = Field(alias="voiceId")
    speed: float | None = None
    emotion: str | None = None
    language: str | None = None
    authorized_for_cloning: bool | None = Field(default=None, alias="authorizedForCloning")
    idem_key: str = Field(alias="idemKey")


class MaskMode(str, Enum):
    replace = "replace"
    expand = "expand"


class InpaintRequest(StrictModel):
    """局部重绘：只重画 mask 区域，保留其余部分。"""

    source_image_url: str = Field(alias="sourceImageUrl")
    mask_image_url: str = Field(alias="maskImageUrl")
    prompt: str
    negative_prompt: str | None = Field(default=None, alias="negativePrompt")
    mask_mode: MaskMode = Field(default=MaskMode.replace, alias="maskMode")
    strength: float | None = Field(default=None, ge=0, le=1)
    ref_images: list[str] = Field(default_factory=list, alias="refImages")
    idem_key: str = Field(alias="idemKey")


class JobStatus(str, Enum):
    pending = "pending"
    queued = "queued"  # FR-21：排队中（供应商限流等）
    running = "running"
    retrying = "retrying"  # FR-21：重试中
    done = "done"
    failed = "failed"
    cancelled = "cancelled"


class GenerationJob(BaseModel):
    model_config = ConfigDict(serialize_by_alias=True)

    job_id: str = Field(alias="jobId")
    status: JobStatus
    result_url: str | None = Field(alias="resultUrl")
    error: str | None
    estimated_cost: float = Field(alias="estimatedCost")
    actual_cost: float | None = Field(alias="actualCost")
    # 能力降级说明：如供应商不支持 ControlNet 时已忽略控制图，而不是静默丢弃
    degrade_reason: str | None = Field(default=None, alias="degradeReason")


class CostEstimate(BaseModel):
    amount: float
    currency: str


class VisualEffectKind(str, Enum):
    """排版层视觉特效：集中线 / 速度线 / 拟声字贴纸（P2）。"""

    concentration_lines = "concentration_lines"
    speed_lines = "speed_lines"
    sfx_sticker = "sfx_sticker"


class VisualEffect(StrictModel):
    kind: VisualEffectKind
    intensity: float | None = Field(default=None, ge=0, le=1)
    text: str | None = None  # sfx_sticker 的拟声字，如「哗啦——」
    position: dict[str, float] | None = None


class TextBoxKind(str, Enum):
    """排版文本框类型：区分对白气泡、旁白矩形框、字幕条与拟声字贴纸。"""

    dialogue_bubble = "dialogue_bubble"
    narration_box = "narration_box"
    subtitle_bar = "subtitle_bar"
    sfx_sticker = "sfx_sticker"


class LayoutPanel(StrictModel):
    image_url: str = Field(alias="imageUrl")
    shape: str  # rect | tall | wide | circle
    bubble_text: list[str] | None = Field(default=None, alias="bubbleText")
    bubble_position: dict[str, float] | None = Field(default=None, alias="bubblePosition")
    bubble_type: str | None = Field(default=None, alias="bubbleType")
    text_box_kind: TextBoxKind | None = Field(default=None, alias="textBoxKind")
    effects: list[VisualEffect] = Field(default_factory=list)


class LayoutRequest(StrictModel):
    panels: list[LayoutPanel]
    page_size: str = Field(alias="pageSize")  # a4 | webtoon
    reading_direction: str = Field(alias="readingDirection")  # ltr | rtl | vertical
    format: str  # png | pdf
    idem_key: str = Field(alias="idemKey")


class LayoutResult(BaseModel):
    output_url: str = Field(alias="outputUrl")
    format: str
    effects_applied: list[str] = Field(default_factory=list, alias="effectsApplied")
    text_boxes_applied: list[str] = Field(default_factory=list, alias="textBoxesApplied")
