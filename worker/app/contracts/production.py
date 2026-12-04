"""生成能力分层契约：理解 / 图像生成 / 视频生成三层独立配置 + 媒体引擎。

核心原则：多模态理解、图像生成、视频生成是三种不同能力，可同一供应商提供，
也可分别接入；图片合成视频（播放+转场+字幕+配音）不需要视频生成模型。
"""

from __future__ import annotations

from enum import Enum

from pydantic import Field

from .protocols import StrictModel


class ProviderRole(str, Enum):
    llm = "llm"        # 多模态理解：剧本/画面/镜头/妆造
    image = "image"    # 图像生成与局部编辑
    video = "video"    # 图生视频 / 文生视频


class ProviderCapability(str, Enum):
    vision = "vision"                  # 多模态图片理解
    image_edit = "image_edit"          # 局部编辑 / 妆造适配
    ref_images = "ref_images"          # 参考图一致性（IP-Adapter 等）
    controlnet = "controlnet"          # 姿态/边缘/深度条件控制
    image_to_video = "image_to_video"  # 图生视频
    text_to_video = "text_to_video"    # 文生视频


class VideoProductionMode(str, Enum):
    slideshow = "slideshow"            # 静态图片合成视频：排序+转场+字幕+配音，无视频模型
    image_to_video = "image_to_video"  # 图片生成动态镜头，需视频生成模型
    hybrid = "hybrid"                  # 静态图片 + 关键镜头动态生成混合


class ProviderConfig(StrictModel):
    """单个配置中心：只存引用不存明文密钥（FR-1.5）。"""

    role: ProviderRole
    provider: str
    model_name: str = Field(alias="modelName")
    api_key_ref: str | None = Field(default=None, alias="apiKeyRef")
    base_url: str | None = Field(default=None, alias="baseUrl")
    enabled: bool = True
    capabilities: list[ProviderCapability] = Field(default_factory=list)


class ProviderPresetInfo(StrictModel):
    """可选供应商预设：供前端「provider 选择」下拉使用，不含密钥。"""

    id: str
    name: str
    roles: list[ProviderRole]
    auth_scheme: str = Field(alias="authScheme")
    default_models: dict[str, str] = Field(default_factory=dict, alias="defaultModels")
    key_env: dict[str, list[str]] = Field(default_factory=dict, alias="keyEnv")
    capabilities: list[ProviderCapability] = Field(default_factory=list)
    note: str | None = None


class ProviderSelectionRequest(StrictModel):
    """运行期切换 provider：只接受密钥引用名（env:XXX），不接受明文。"""

    role: ProviderRole
    provider_id: str = Field(alias="providerId")
    model: str | None = None
    base_url: str | None = Field(default=None, alias="baseUrl")
    api_key_ref: str | None = Field(default=None, alias="apiKeyRef")


class ProviderSelectionResult(StrictModel):
    role: ProviderRole
    provider_id: str = Field(alias="providerId")
    model: str
    api_key_ref: str | None = Field(default=None, alias="apiKeyRef")
    enabled: bool


class MediaEngineConfig(StrictModel):
    """媒体处理引擎：图片拼接、视频合并、转场、字幕、编码；不需要 API Key。"""

    ffmpeg_path: str = Field(alias="ffmpegPath")
    output_dir: str = Field(alias="outputDir")
    # 是否允许在引擎缺失时降级为 mock 输出（默认不允许，明确报错）
    allow_mock_fallback: bool = Field(default=False, alias="allowMockFallback")


class ProductionPlan(StrictModel):
    """生产方式可行性计划：把「是否需要视频生成模型」显式化。"""

    mode: VideoProductionMode
    steps: list[str]
    requires_video_model: bool = Field(alias="requiresVideoModel")
    requires_media_engine: bool = Field(alias="requiresMediaEngine")
    feasible: bool
    blocked_reason: str | None = Field(default=None, alias="blockedReason")
    used_providers: list[str] = Field(default_factory=list, alias="usedProviders")


__all__ = [
    "MediaEngineConfig",
    "ProductionPlan",
    "ProviderCapability",
    "ProviderConfig",
    "ProviderPresetInfo",
    "ProviderRole",
    "ProviderSelectionRequest",
    "ProviderSelectionResult",
    "VideoProductionMode",
]
