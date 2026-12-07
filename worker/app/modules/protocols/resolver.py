"""Provider 解析器：把「provider 选择 + 密钥引用」变成真实 GenerationPort。

- 三个角色（llm / image / video）独立选择，互不绑定；未配置则回退 mock。
- 明文密钥只从环境变量读取；配置接口只暴露密钥引用名（env:XXX）。
- 运行期可通过 /config/providers/select 切换，进程内生效（桌面端重启时由
  Electron 注入的环境变量恢复）。
"""

from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass
from pathlib import Path

from ...config import Settings, load_settings
from ...contracts.production import (
    ProviderCapability,
    ProviderConfig,
    ProviderPresetInfo,
    ProviderRole,
    ProviderSelectionResult,
)
from ...contracts.protocols import AuthScheme, GenerationJob, JobStatus
from .http_adapter import AdapterConfig, HttpGenerationAdapter
from .mock import mock_image_port, mock_video_port
from .port import GenerationPort
from .providers import (
    BUILTIN_PROVIDER_PRESETS,
    HY4_IMAGE,
    ProviderPreset,
    get_preset,
    preset_to_info,
)

_PLAINTEXT_KEY_RE = re.compile(r"^(sk-|key-|AKIA|ghp_|xox[bap]-)", re.IGNORECASE)
_ENV_REF_RE = re.compile(r"^env:([A-Za-z_][A-Za-z0-9_]*)$")


class ProviderSelectionError(ValueError):
    """provider 选择非法或密钥引用不合法。"""


@dataclass(frozen=True)
class _Selection:
    provider_id: str
    model: str | None = None
    base_url: str | None = None
    api_key_ref: str | None = None


def _validate_ref(ref: str) -> str:
    ref = ref.strip()
    if not ref or len(ref) > 64 or _PLAINTEXT_KEY_RE.match(ref):
        raise ProviderSelectionError(
            "apiKeyRef 必须是引用名（如 env:IMAGE_API_KEY），不能是明文 Key"
        )
    return ref


def _key_from_ref(ref: str | None) -> str:
    """把引用名解析成环境变量值；找不到返回空串。"""
    if not ref:
        return ""
    match = _ENV_REF_RE.match(ref.strip())
    if match:
        return os.getenv(match.group(1), "").strip()
    # 也允许直接写环境变量名（不带 env: 前缀）
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", ref.strip()):
        return os.getenv(ref.strip(), "").strip()
    return ""


class ProviderResolver:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or load_settings()
        self._selections: dict[ProviderRole, _Selection] = {}
        self._cache: dict[tuple[object, ...], GenerationPort] = {}
        self._db_keys: dict[str, str] = {}  # 决策 #37：provider_id → 解密后的明文 Key（仅内存）

    # ---------- 选择 ----------

    def select(
        self,
        role: ProviderRole,
        provider_id: str,
        model: str | None = None,
        base_url: str | None = None,
        api_key_ref: str | None = None,
    ) -> ProviderSelectionResult:
        role = ProviderRole(role)
        preset = get_preset(provider_id)
        if preset is None or role not in preset.roles:
            raise ProviderSelectionError(
                f"provider '{provider_id}' does not support role '{role.value}'"
            )
        if api_key_ref:
            api_key_ref = _validate_ref(api_key_ref)
            if not _key_from_ref(api_key_ref) and preset.auth_scheme is not AuthScheme.none:
                raise ProviderSelectionError(
                    f"apiKeyRef '{api_key_ref}' 没有对应的环境变量值"
                )
        if base_url:
            base_url = base_url.strip()
        selection = _Selection(provider_id, model, base_url, api_key_ref)
        self._selections[role] = selection
        self._cache.clear()
        resolved = self._resolve_preset(role)
        return ProviderSelectionResult(
            role=role,
            providerId=provider_id,
            model=model or resolved[1],
            apiKeyRef=api_key_ref or self._default_key_ref(role, resolved[0]),
            enabled=True,
        )

    def clear_selection(self, role: ProviderRole) -> None:
        self._selections.pop(role, None)
        self._cache.clear()

    def restore_selection(
        self,
        role: str,
        provider_id: str,
        model: str | None,
        base_url: str | None,
        api_key_ref: str | None,
    ) -> None:
        """启动恢复：把持久化的选择直接写入内存态（不做环境变量校验，密钥解析时再校验）。"""
        r = ProviderRole(role)
        self._selections[r] = _Selection(
            provider_id=provider_id,
            model=model or None,
            base_url=base_url or None,
            api_key_ref=api_key_ref or None,
        )
        self._cache.clear()

    def preload_db_keys(self, keys: dict[str, str]) -> None:
        """决策 #37：启动时把 DB 加密 Key 解密后的明文预加载进内存（仅进程内，绝不出站）。"""
        self._db_keys.clear()
        self._db_keys.update(keys)

    # ---------- 解析 ----------

    def _settings_provider_id(self, role: ProviderRole) -> str:
        if role == ProviderRole.llm:
            return self.settings.llm_provider
        if role == ProviderRole.image:
            return self.settings.image_provider
        return self.settings.video_provider

    def _settings_model(self, role: ProviderRole) -> str:
        if role == ProviderRole.llm:
            return self.settings.llm_model
        if role == ProviderRole.image:
            return self.settings.image_model
        return self.settings.video_model

    def _settings_base_url(self, role: ProviderRole) -> str:
        if role == ProviderRole.llm:
            return self.settings.llm_base_url
        if role == ProviderRole.image:
            return self.settings.image_base_url
        return self.settings.video_base_url

    def _settings_api_key(self, role: ProviderRole) -> str:
        if role == ProviderRole.llm:
            return self.settings.llm_api_key
        if role == ProviderRole.image:
            return self.settings.image_api_key
        return self.settings.video_api_key

    def _default_key_ref(self, role: ProviderRole, preset: ProviderPreset) -> str | None:
        if self._settings_api_key(role):
            return f"env:{role.value.upper()}_API_KEY"
        envs = preset.key_env.get(role, ())
        return f"env:{envs[0]}" if envs else None

    def _resolve_preset(self, role: ProviderRole) -> tuple[ProviderPreset, str, str, str]:
        """返回 (preset, model, base_url, api_key) —— 密钥绝不写日志。"""
        selection = self._selections.get(role)
        provider_id = (
            selection.provider_id if selection else self._settings_provider_id(role)
        )
        # 图像未单独配置但 LLM 有 Key：复用同一 Key 走 hy4-image，免二次配置。
        shared_llm_image = (
            role == ProviderRole.image
            and not provider_id
            and bool(self._llm_key())
        )
        if shared_llm_image:
            preset = HY4_IMAGE
        else:
            preset = get_preset(provider_id) if provider_id else None
        model = (
            (selection.model if selection else None)
            or self._settings_model(role)
            or (preset.models.get(role, "") if preset else "")
        )
        base_url = (
            (selection.base_url if selection else None)
            or self._settings_base_url(role)
            or (preset.base_url if preset else "")
        )

        api_key = ""
        if selection and selection.api_key_ref:
            api_key = _key_from_ref(selection.api_key_ref)
        if not api_key:
            api_key = self._settings_api_key(role)
        if not api_key and preset:
            for env_name in preset.key_env.get(role, ()):
                api_key = os.getenv(env_name, "").strip()
                if api_key:
                    break
        # 决策 #37：环境变量都没有时，回退到 DB 加密 Key（由 lifespan 预加载进内存）
        if not api_key:
            api_key = self._db_keys.get(provider_id, "")
        if not api_key and shared_llm_image:
            api_key = self._llm_key()
        if preset is None:
            raise ProviderSelectionError(f"unknown provider '{provider_id}'")
        return preset, model, base_url, api_key

    def configured(self, role: ProviderRole) -> bool:
        role = ProviderRole(role)
        if role in self._selections:
            return True
        if self._settings_provider_id(role):
            return True
        # 图像未单独配置时，若 LLM 已配好 Key，则复用同一 Key 走 hy4-image，免二次配置。
        if role == ProviderRole.image and self._llm_key():
            return True
        return False

    def _llm_key(self) -> str:
        """返回 LLM 的明文 Key（env 或 DB 预加载），仅内存使用，不出站到前端。"""
        key = self._settings_api_key(ProviderRole.llm) or os.getenv("LLM_API_KEY", "").strip()
        return key or self._db_keys.get("hy4-flash", "")

    def resolve(self, role: ProviderRole, protocol_id: str | None = None) -> GenerationPort:
        """按角色返回端口；未配置 provider 时回退到 mock，业务层零改动。"""
        role = ProviderRole(role)
        if role == ProviderRole.llm:
            raise ProviderSelectionError("LLM 不走 GenerationPort，请用 llm_client_config()")
        if not self.configured(role):
            return mock_video_port if role == ProviderRole.video else mock_image_port

        preset, model, base_url, api_key = self._resolve_preset(role)
        if preset.auth_scheme is not AuthScheme.none and not api_key:
            envs = ", ".join(preset.key_env.get(role, ()))
            raise ProviderSelectionError(
                f"provider '{preset.id}' 缺少 API Key 环境变量（{envs or 'env:...'}）"
            )
        cache_key = (role, preset.id, model, base_url, api_key, protocol_id)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        port = HttpGenerationAdapter(
            AdapterConfig(
                preset=preset,
                role=role,
                api_key=api_key,
                base_url=base_url,
                model=model,
                output_dir=Path(self.settings.media_output_dir),
            )
        )
        self._cache[cache_key] = port
        return port

    def llm_client_config(self) -> dict | None:
        """LLM 客户端配置（含 api_kind）；未配置时返回 None。"""
        if not self.configured(ProviderRole.llm):
            return None
        preset, model, base_url, api_key = self._resolve_preset(ProviderRole.llm)
        return {
            "api_kind": preset.api_kind,
            "base_url": base_url,
            "api_key": api_key,
            "model": model,
        }

    # ---------- 查询视图 ----------

    def configs(self) -> dict[ProviderRole, ProviderConfig]:
        result: dict[ProviderRole, ProviderConfig] = {}
        for role in ProviderRole:
            enabled = self.configured(role)
            preset = None
            if enabled:
                try:
                    preset, model, base_url, _ = self._resolve_preset(role)
                except ProviderSelectionError:
                    preset, model, base_url = None, "", ""
            else:
                model, base_url = "", ""
            result[role] = ProviderConfig(
                role=role,
                provider=(preset.id if preset else (self._settings_provider_id(role) or "mock")),
                modelName=model or "unconfigured",
                apiKeyRef=(
                    (self._selections[role].api_key_ref if role in self._selections else None)
                    or (self._default_key_ref(role, preset) if preset else None)
                ),
                baseUrl=base_url or None,
                enabled=enabled,
                capabilities=(
                    [cap.value for cap in preset.capabilities_for(role)] if preset else []
                ),
            )
        return result

    def presets(self) -> list[ProviderPresetInfo]:
        return [ProviderPresetInfo(**preset_to_info(p)) for p in BUILTIN_PROVIDER_PRESETS]


_resolver: ProviderResolver | None = None


def init_resolver(settings: Settings | None = None) -> ProviderResolver:
    global _resolver
    _resolver = ProviderResolver(settings)
    return _resolver


def get_resolver() -> ProviderResolver:
    global _resolver
    if _resolver is None:
        _resolver = ProviderResolver()
    return _resolver


def get_port(role: ProviderRole, protocol_id: str | None = None) -> GenerationPort:
    """业务模块统一取端口：配置缺失时仍是 mock，保证旧链路可用。"""
    return get_resolver().resolve(role, protocol_id)


def port_provider_id(port: GenerationPort) -> str:
    """落库用的 provider 标识（不泄露密钥）。"""
    preset = getattr(getattr(port, "config", None), "preset", None)
    return preset.id if preset is not None else "mock"


def port_model_id(port: GenerationPort) -> str:
    config = getattr(port, "config", None)
    return config.model if config is not None else "mock"


async def wait_for_job(
    port: GenerationPort,
    job_id: str,
    max_polls: int = 12,
    interval_sec: float = 2.0,
) -> GenerationJob:
    """轮询到终态；mock 不休眠（保持测试与开发速度），真实 provider 间隔轮询。"""
    job: GenerationJob = await port.poll(job_id)
    for _ in range(max_polls):
        if job.status in (JobStatus.done, JobStatus.failed, JobStatus.cancelled):
            return job
        if port_provider_id(port) != "mock":
            await asyncio.sleep(interval_sec)
        job = await port.poll(job_id)
    return job


__all__ = [
    "ProviderResolver",
    "ProviderSelectionError",
    "get_port",
    "get_resolver",
    "init_resolver",
    "port_model_id",
    "port_provider_id",
    "wait_for_job",
]
