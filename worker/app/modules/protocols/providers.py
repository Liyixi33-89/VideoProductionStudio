"""供应商预设目录：provider 选择只决定「用哪家 API」，不强制三家绑定。

三类能力（理解 / 图像 / 视频）各有独立预设。ControlNet 只是图像侧的**可选**
条件控制能力：模型内置参考图/姿态控制时直接用模型能力，否则可接本地
sd-webui（原生 ControlNet）；不支持时请求会被降级（忽略控制图并记录），
而不是把 ControlNet 当成所有图像模型的必备组件。

预设是「可编辑模板」：用户可在 ProtocolRegistry 注册自定义协议，
也可用 IMAGE_BASE_URL / VIDEO_BASE_URL 覆盖 custom-* 预设的端点。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ...contracts.production import ProviderCapability, ProviderRole
from ...contracts.protocols import AuthScheme, Capabilities


@dataclass(frozen=True)
class ProviderPreset:
    id: str
    name: str
    roles: tuple[ProviderRole, ...]
    api_kind: str  # anthropic | openai | gemini | sdwebui
    base_url: str
    auth_scheme: AuthScheme
    auth_header: str  # bearer 时忽略；header 时使用的头名
    key_env: dict[ProviderRole, tuple[str, ...]]
    models: dict[ProviderRole, str]
    endpoints: dict[str, str]
    response_paths: dict[str, str]
    capabilities: Capabilities
    note: str | None = None
    capabilities_by_role: dict[ProviderRole, tuple[ProviderCapability, ...]] = field(
        default_factory=dict
    )

    def capabilities_for(self, role: ProviderRole) -> tuple[ProviderCapability, ...]:
        return self.capabilities_by_role.get(role, ())


def _caps(**kwargs: object) -> Capabilities:
    values: dict[str, object] = {
        "supportsRefImages": False,
        "supportsImageToVideo": False,
    }
    values.update(kwargs)
    return Capabilities(**values)  # type: ignore[arg-type]


ANTHROPIC = ProviderPreset(
    id="anthropic-compatible",
    name="Anthropic 兼容（多模态理解）",
    roles=(ProviderRole.llm,),
    api_kind="anthropic",
    base_url="https://api.anthropic.com/v1",
    auth_scheme=AuthScheme.header,
    auth_header="x-api-key",
    key_env={ProviderRole.llm: ("LLM_API_KEY", "ANTHROPIC_API_KEY")},
    models={ProviderRole.llm: "claude-sonnet-4-5"},
    endpoints={"llm": "/messages"},
    response_paths={"llm_text": "content[0].text"},
    capabilities=_caps(supportsRefImages=True, maxRefImages=4),
    capabilities_by_role={
        ProviderRole.llm: (ProviderCapability.vision,),
    },
)

OPENAI_COMPATIBLE = ProviderPreset(
    id="openai-compatible",
    name="OpenAI 兼容（图像 / 视频）",
    roles=(ProviderRole.image, ProviderRole.video),
    api_kind="openai",
    base_url="https://api.openai.com/v1",
    auth_scheme=AuthScheme.bearer,
    auth_header="Authorization",
    key_env={
        ProviderRole.image: ("IMAGE_API_KEY", "IMAGE_API_KEY_OPENAI", "OPENAI_API_KEY"),
        ProviderRole.video: ("VIDEO_API_KEY", "VIDEO_API_KEY_OPENAI", "OPENAI_API_KEY"),
    },
    models={ProviderRole.image: "gpt-image-1", ProviderRole.video: "sora-2"},
    endpoints={
        "image": "/images/generations",
        "image_edit": "/images/edits",
        "video": "/videos",
        "video_poll": "/videos/{jobId}",
    },
    response_paths={
        "image": "data[0].b64_json",
        "image_url": "data[0].url",
        "job_id": "id",
        "video_url": "video_url",
        "status": "status",
    },
    capabilities=_caps(supportsInpainting=True, supportsImageToVideo=True),
    capabilities_by_role={
        ProviderRole.image: (
            ProviderCapability.image_edit,
        ),
        ProviderRole.video: (
            ProviderCapability.image_to_video,
            ProviderCapability.text_to_video,
        ),
    },
    note="Images API 走 /images/generations；视频需供应商提供 /v1/videos 兼容端点。",
)

GEMINI_COMPATIBLE = ProviderPreset(
    id="gemini-compatible",
    name="Gemini 兼容（图像 / 视频）",
    roles=(ProviderRole.image, ProviderRole.video),
    api_kind="gemini",
    base_url="https://generativelanguage.googleapis.com/v1beta",
    auth_scheme=AuthScheme.header,
    auth_header="x-goog-api-key",
    key_env={
        ProviderRole.image: ("IMAGE_API_KEY", "IMAGE_API_KEY_GEMINI", "GEMINI_API_KEY"),
        ProviderRole.video: ("VIDEO_API_KEY", "VIDEO_API_KEY_GEMINI", "GEMINI_API_KEY"),
    },
    models={ProviderRole.image: "gemini-2.5-flash-image", ProviderRole.video: "veo-3.0-generate-001"},
    endpoints={
        "image": "/models/{model}:generateContent",
        "image_edit": "/models/{model}:generateContent",
        "video": "/models/{model}:predictLongRunning",
        "video_poll": "/{jobId}",
    },
    response_paths={
        "image": "candidates[0].content.parts[0].inlineData.data",
        "image_url": "candidates[0].content.parts[0].fileData.fileUri",
        "job_id": "name",
        "video_url": "response.generatedVideos[0].video.uri",
        "status": "done",
    },
    capabilities=_caps(
        supportsRefImages=True,
        maxRefImages=14,
        supportsFirstLastFrame=True,
        supportsImageToVideo=True,
        maxDurationSec=8,
        supportsInpainting=True,
    ),
    capabilities_by_role={
        ProviderRole.image: (
            ProviderCapability.image_edit,
            ProviderCapability.ref_images,
        ),
        ProviderRole.video: (
            ProviderCapability.image_to_video,
            ProviderCapability.text_to_video,
        ),
    },
    note="图像走 generateContent（inlineData），视频走 predictLongRunning + operations 轮询。",
)

SD_WEBUI_LOCAL = ProviderPreset(
    id="sd-webui-local",
    name="本地 SD WebUI（原生 ControlNet）",
    roles=(ProviderRole.image,),
    api_kind="sdwebui",
    base_url="http://127.0.0.1:7860/sdapi/v1",
    auth_scheme=AuthScheme.none,
    auth_header="",
    key_env={ProviderRole.image: ("IMAGE_API_KEY_LOCAL",)},
    models={ProviderRole.image: "sd-xl"},
    endpoints={"image": "/txt2img", "image_edit": "/img2img"},
    response_paths={"image": "images[0]"},
    capabilities=_caps(
        supportsRefImages=True,
        maxRefImages=1,
        supportsInpainting=True,
        supportsControlnet=True,
    ),
    capabilities_by_role={
        ProviderRole.image: (
            ProviderCapability.controlnet,
            ProviderCapability.image_edit,
            ProviderCapability.ref_images,
        ),
    },
    note="ControlNet 不是通用必备组件；需要草图/骨架/深度精确控制时可选本地 SD WebUI。",
)

CUSTOM_OPENAI = ProviderPreset(
    id="custom-openai",
    name="自定义 OpenAI 兼容端点",
    roles=(ProviderRole.image, ProviderRole.video),
    api_kind="openai",
    base_url="",  # 必填 IMAGE_BASE_URL / VIDEO_BASE_URL
    auth_scheme=AuthScheme.bearer,
    auth_header="Authorization",
    key_env={
        ProviderRole.image: ("IMAGE_API_KEY", "IMAGE_API_KEY_CUSTOM"),
        ProviderRole.video: ("VIDEO_API_KEY", "VIDEO_API_KEY_CUSTOM"),
    },
    models={ProviderRole.image: "gpt-image-1", ProviderRole.video: "sora-2"},
    endpoints=dict(OPENAI_COMPATIBLE.endpoints),
    response_paths=dict(OPENAI_COMPATIBLE.response_paths),
    capabilities=_caps(supportsInpainting=True, supportsImageToVideo=True),
    capabilities_by_role=dict(OPENAI_COMPATIBLE.capabilities_by_role),
    note="中转/自建服务：用 IMAGE_BASE_URL、VIDEO_BASE_URL 指向其 OpenAI 兼容路径。",
)

# 测试默认：腾讯 HY4 flash（OpenAI 兼容 chat/completions）。
# apiKey 留空由用户自行填写：环境变量 LLM_API_KEY（或桌面端加密保存同名变量）。
HY4_FLASH = ProviderPreset(
    id="hy4-flash",
    name="HY4 flash（腾讯 · OpenAI 兼容）",
    roles=(ProviderRole.llm,),
    api_kind="openai",
    base_url="http://tokenmanns.woa.com/api",
    auth_scheme=AuthScheme.bearer,
    auth_header="Authorization",
    key_env={ProviderRole.llm: ("LLM_API_KEY", "HY4_API_KEY")},
    models={ProviderRole.llm: "hy4-flash"},
    endpoints={"llm": "/chat/completions"},
    response_paths={"llm_text": "choices[0].message.content"},
    capabilities=_caps(supportsRefImages=True, maxRefImages=4),
    capabilities_by_role={
        ProviderRole.llm: (ProviderCapability.vision,),  # supportsImages=true
    },
    note="supportsToolCall=true（本工作流当前不消费工具调用）；Key 由 LLM_API_KEY 环境变量注入。",
)

CUSTOM_GEMINI = ProviderPreset(
    id="custom-gemini",
    name="自定义 Gemini 兼容端点",
    roles=(ProviderRole.image, ProviderRole.video),
    api_kind="gemini",
    base_url="",  # 必填 IMAGE_BASE_URL / VIDEO_BASE_URL
    auth_scheme=AuthScheme.header,
    auth_header="x-goog-api-key",
    key_env={
        ProviderRole.image: ("IMAGE_API_KEY", "IMAGE_API_KEY_CUSTOM"),
        ProviderRole.video: ("VIDEO_API_KEY", "VIDEO_API_KEY_CUSTOM"),
    },
    models=dict(GEMINI_COMPATIBLE.models),
    endpoints=dict(GEMINI_COMPATIBLE.endpoints),
    response_paths=dict(GEMINI_COMPATIBLE.response_paths),
    capabilities=GEMINI_COMPATIBLE.capabilities,
    capabilities_by_role=dict(GEMINI_COMPATIBLE.capabilities_by_role),
    note="中转/自建服务：用 IMAGE_BASE_URL、VIDEO_BASE_URL 指向其 Gemini 兼容路径。",
)

# 腾讯混元生图：与 hy4-flash 同一套 TokenHub 密钥，无需单独配置 IMAGE_API_KEY。
# 同步 OpenAI 兼容端点（tokenhub.tencentmaas.com/v1/images/generations，模型 hy-image-v3.0）。
HY4_IMAGE = ProviderPreset(
    id="hy4-image",
    name="HY4 生图（腾讯 · 复用 LLM Key）",
    roles=(ProviderRole.image,),
    api_kind="openai",
    base_url="https://tokenhub.tencentmaas.com/v1",
    auth_scheme=AuthScheme.bearer,
    auth_header="Authorization",
    key_env={ProviderRole.image: ("LLM_API_KEY", "HY4_API_KEY")},
    models={ProviderRole.image: "hy-image-v3.0"},
    endpoints={"image": "/images/generations"},
    response_paths=dict(OPENAI_COMPATIBLE.response_paths),
    capabilities=_caps(supportsRefImages=True, maxRefImages=4),
    note="复用 LLM_API_KEY（与 hy4-flash 同密钥）；需该 Key 已开通生图模型权限，否则自动降级 mock。",
)

BUILTIN_PROVIDER_PRESETS: tuple[ProviderPreset, ...] = (
    HY4_FLASH,
    HY4_IMAGE,
    ANTHROPIC,
    OPENAI_COMPATIBLE,
    GEMINI_COMPATIBLE,
    SD_WEBUI_LOCAL,
    CUSTOM_OPENAI,
    CUSTOM_GEMINI,
)

_PRESET_BY_ID = {p.id: p for p in BUILTIN_PROVIDER_PRESETS}


def get_preset(provider_id: str) -> ProviderPreset | None:
    return _PRESET_BY_ID.get(provider_id)


def presets_for_role(role: ProviderRole) -> tuple[ProviderPreset, ...]:
    return tuple(p for p in BUILTIN_PROVIDER_PRESETS if role in p.roles)


def preset_to_info(preset: ProviderPreset) -> dict:
    """转 wire 视图（只暴露引用名，不暴露密钥）。"""
    return {
        "id": preset.id,
        "name": preset.name,
        "roles": [role.value for role in preset.roles],
        "authScheme": preset.auth_scheme.value,
        "defaultModels": {
            role.value: model for role, model in preset.models.items()
        },
        "keyEnv": {
            role.value: list(envs) for role, envs in preset.key_env.items()
        },
        "capabilities": [
            cap.value for role in preset.roles for cap in preset.capabilities_for(role)
        ],
        "note": preset.note,
    }
