"""FastAPI 入口：Python AI worker 的 HTTP 边界。

ADR-8：TS 网关 → 本服务只走 localhost HTTP；本服务不反向调用 TS。
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.exc import IntegrityError

from .config import Settings, load_settings
from .contracts.protocols import (
    ImageGenerationRequest,
    InpaintRequest,
    LayoutRequest,
    MaskMode,
    ProtocolDescriptor,
    TTSRequest,
    VideoGenerationRequest,
)
from .db import dispose_engine, init_engine, init_schema
from .modules.protocols.mock import (
    ALL_MOCK_PORTS,
    compose_layout,
    mock_image_port,
    mock_inpaint_port,
    mock_tts_port,
    mock_video_port,
)
from .modules.protocols.connection import test_connection
from .modules.protocols.registry import protocol_registry
from .modules.spec.service import (
    SpecCommitError,
    SpecStateError,
    SpecValidationError,
    approve_spec,
    commit_spec,
    generate_spec_draft,
    get_spec,
    list_specs,
    reject_spec,
)
from .modules.spec.llm import LLMConfig, LLMError, LLMOutputError, chat_raw
from .modules.style.presets import list_builtin_styles
from .modules.keyframe.service import (
    KeyframeError,
    approve_keyframe,
    generate_keyframes,
    reject_keyframe,
    regenerate_keyframe,
)
from .modules.video.service import VideoError, generate_videos, list_videos
from .modules.compose.service import ComposeError, compose_video
from .modules.manga.service import (
    MangaError,
    approve_panel,
    compose_pages,
    generate_panels,
    regenerate_panel,
    reject_panel,
)
from .modules.workflow.service import (
    WorkflowError,
    get_run,
    list_events,
    list_runs,
    record_event,
    resume_run,
    start_run,
)
from .modules.credential.service import (
    CredentialError,
    list_credentials,
    save_credential,
)
from .modules.character.service import (
    CharacterAssetError,
    CharacterError,
    check_character_consistency,
    create_look,
    generate_reference_asset,
    list_looks,
    list_reference_assets,
)
from .modules.translation.service import (
    TranslationError,
    generate_translations,
    get_translation,
    list_translations,
)
from .modules.render.service import render_layout, render_layout_segments
from .modules.quality.service import check_quality
from .contracts.quality import QualityCheckInput
from .modules.cache.service import compute_cache_key, invalidate_cache, lookup_cache, put_cache
from .modules.moderation.service import moderate_text
from .modules.config.service import (
    delete_custom_protocol,
    load_custom_protocols,
    load_provider_selections,
    save_custom_protocol,
    save_provider_selection,
)
from .modules.credential.service import (
    resolve_plaintext_key,
    save_plaintext_credential,
)
from .modules.adaptation.service import (
    AdaptationError,
    adapt_panel,
    list_adaptations,
)
from .contracts.production import (
    ProviderSelectionRequest,
    VideoProductionMode,
)
from .modules.production.service import (
    build_media_config,
    media_engine_available,
    plan_production,
)
from .modules.protocols.resolver import (
    ProviderSelectionError,
    get_resolver,
    init_resolver,
)
from .contracts.budget import BudgetUpdateRequest
from .modules.budget.service import BudgetError, get_budget, set_budget
from .contracts.series import (
    BatchActionRequest,
    EpisodeCreateRequest,
    PropCreateRequest,
    SeriesCreateRequest,
)
from .modules.series.service import (
    SeriesError,
    batch_export,
    batch_generate,
    create_episode,
    create_prop,
    create_series,
    get_series,
    list_series,
    reuse_context,
    validate_series_consistency,
)
from .modules.media.service import (
    MediaEngineError,
    compose_slideshow,
    stitch_images,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    init_engine(settings)
    await init_schema()

    # 决策 #36/#37：启动时从 DB 恢复 provider 选择、自定义协议与加密 Key
    try:
        for sel in await load_provider_selections():
            get_resolver().restore_selection(
                sel["role"],
                sel["providerId"],
                sel["model"],
                sel["baseUrl"],
                sel["apiKeyRef"],
            )
        for proto in await load_custom_protocols():
            from .contracts.protocols import ProtocolDescriptor
            protocol_registry.register(ProtocolDescriptor(**proto))
        from .modules.credential.service import load_all_plaintext_keys
        db_keys = await load_all_plaintext_keys()
        if db_keys:
            get_resolver().preload_db_keys(db_keys)
    except Exception as exc:  # noqa: BLE001 - 恢复失败不应阻断启动
        print(f"[config] restore skipped: {exc}")

    yield
    await dispose_engine()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    app = FastAPI(title="VPS Worker", lifespan=lifespan)
    app.state.settings = settings
    init_resolver(settings)  # provider 选择/密钥解析唯一入口

    @app.get("/health")
    async def health() -> dict[str, object]:
        return {"ok": True, "service": "vps-worker"}

    @app.get("/assets/{name}")
    async def get_asset(name: str) -> Response:
        """把 worker 本地生成的图片以 HTTP 提供给前端（浏览器无法加载 file://）。"""
        from pathlib import Path

        if "/" in name or "\\" in name or ".." in name:
            return JSONResponse(status_code=400, content={"error": "INVALID_ASSET_NAME"})
        for directory in (settings.media_output_dir, settings.render_output_dir, settings.export_output_dir):
            path = Path(directory) / name
            if path.is_file():
                return FileResponse(path)
        return JSONResponse(status_code=404, content={"error": "ASSET_NOT_FOUND"})

    @app.get("/protocols")
    async def list_protocols() -> dict[str, object]:
        return {"items": [p.model_dump(mode="json", by_alias=True) for p in protocol_registry.list()]}

    @app.get("/styles")
    async def list_styles() -> dict[str, object]:
        return {"items": [s.model_dump(mode="json", by_alias=True) for s in list_builtin_styles()]}

    # ---------- 能力分层配置（理解 / 图像 / 视频 各自独立） ----------

    @app.get("/config/providers")
    async def list_provider_configs() -> dict[str, object]:
        resolver = get_resolver()
        configs = resolver.configs()
        return {
            "items": [config.model_dump(mode="json", by_alias=True) for config in configs.values()],
            "presets": [preset.model_dump(mode="json", by_alias=True) for preset in resolver.presets()],
        }

    @app.post("/config/providers/select", status_code=200)
    async def select_provider_endpoint(request: Request) -> Response:
        """运行期选择某角色的 provider；只接受密钥引用（env:XXX），永不接收明文。"""
        try:
            selection = ProviderSelectionRequest.model_validate(await request.json())
            result = get_resolver().select(
                selection.role,
                selection.provider_id,
                model=selection.model,
                base_url=selection.base_url,
                api_key_ref=selection.api_key_ref,
            )
            # 决策 #36：持久化选择，重启恢复
            await save_provider_selection(
                selection.role,
                selection.provider_id,
                selection.model,
                selection.base_url,
                selection.api_key_ref,
            )
        except ProviderSelectionError as exc:
            return JSONResponse(status_code=400, content={"error": "INVALID_PROVIDER_SELECTION", "details": str(exc)})
        except Exception as exc:  # noqa: BLE001 - 契约校验失败统一 400
            return JSONResponse(status_code=400, content={"error": "INVALID_PROVIDER_SELECTION", "details": str(exc)})
        return JSONResponse(status_code=200, content=result.model_dump(mode="json", by_alias=True))

    @app.post("/llm/test", status_code=200)
    async def test_llm_endpoint() -> Response:
        """最小请求验证当前 LLM 的 Key/端点/模型（不要求 JSON 输出，密钥不回显）。"""
        cfg = get_resolver().llm_client_config()
        if not cfg or not all(cfg.get(key) for key in ("base_url", "api_key", "model")):
            return JSONResponse(
                status_code=503,
                content={"error": "LLM_NOT_CONFIGURED", "details": "请设置 LLM_API_KEY 环境变量（桌面端可在设置页加密保存）"},
            )
        try:
            status, reply = await chat_raw(LLMConfig(**cfg), "只回复 OK", "ping", max_tokens=128)
        except LLMError as exc:
            return JSONResponse(status_code=502, content={"error": "LLM_ERROR", "details": str(exc)})
        except LLMOutputError as exc:
            return JSONResponse(status_code=502, content={"error": "LLM_OUTPUT_ERROR", "details": str(exc)})
        return JSONResponse(
            status_code=200,
            content={
                "ok": True,
                "statusCode": status,
                "apiKind": cfg.get("api_kind"),
                "model": cfg.get("model"),
                "reply": reply,
            },
        )

    @app.get("/config/media")
    async def get_media_config() -> dict[str, object]:
        media = build_media_config(settings)
        payload = media.model_dump(mode="json", by_alias=True)
        payload["available"] = media_engine_available(media)
        return payload

    # ---------- M5 预算上限（用户自设、默认关闭；只做预估与记账） ----------

    @app.get("/projects/{project_id}/budget", status_code=200)
    async def get_budget_endpoint(project_id: str) -> dict[str, object]:
        """查询预算：limit=null 表示未设上限；spent 来自消耗账本。"""
        view = await get_budget(project_id)
        return view.model_dump(mode="json", by_alias=True)

    @app.put("/projects/{project_id}/budget", status_code=200)
    async def set_budget_endpoint(project_id: str, request: Request) -> Response:
        """设置/取消预算（显式 null 取消）；不触发任何扣费。"""
        try:
            update = BudgetUpdateRequest.model_validate(await request.json())
        except Exception as exc:  # noqa: BLE001 - 契约校验失败统一 400
            return JSONResponse(status_code=400, content={"error": "INVALID_BUDGET", "details": str(exc)})
        try:
            view = await set_budget(project_id, update.limit)
        except BudgetError as exc:
            return JSONResponse(status_code=400, content={"error": "INVALID_BUDGET", "details": str(exc)})
        return JSONResponse(status_code=200, content=view.model_dump(mode="json", by_alias=True))

    @app.post("/production/plan", status_code=200)
    async def production_plan_endpoint(request: Request) -> Response:
        """按生产方式返回链路与可行性；slideshow 不要求视频生成模型。"""
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                payload = {}
            mode = VideoProductionMode(payload.get("mode", "slideshow"))
        except (ValueError, Exception) as exc:  # noqa: BLE001 - JSON/枚举错误统一 400
            return JSONResponse(
                status_code=400,
                content={"error": "INVALID_PRODUCTION_MODE", "details": str(exc)},
            )
        plan = plan_production(
            mode,
            get_resolver().configs(),
            build_media_config(settings),
        )
        return JSONResponse(status_code=200, content=plan.model_dump(mode="json", by_alias=True))

    @app.post("/media/stitch", status_code=200)
    async def media_stitch_endpoint(request: Request) -> Response:
        """多图纵向拼接长图（无需 AI API）。"""
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                payload = {}
            result = stitch_images(
                payload.get("imageUrls", []),
                build_media_config(settings).output_dir,
                payload.get("idemKey", "stitch"),
                payload.get("format", "png"),
            )
        except MediaEngineError as exc:
            return JSONResponse(status_code=400, content={"error": "MEDIA_ERROR", "details": str(exc)})
        return JSONResponse(status_code=200, content=result)

    @app.post("/media/slideshow", status_code=200)
    async def media_slideshow_endpoint(request: Request) -> Response:
        """图片合成视频（非图生视频）：真实调用 FFmpeg 产出 MP4。"""
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                payload = {}
            result = await compose_slideshow(
                payload.get("imageUrls", []),
                payload.get("durations", []),
                build_media_config(settings),
                payload.get("idemKey", "slideshow"),
                audio_path=payload.get("audioPath"),
                srt_path=payload.get("srtPath"),
                srt_text=payload.get("srtText"),
                execute=payload.get("execute", True) is not False,
            )
        except MediaEngineError as exc:
            return JSONResponse(status_code=409, content={"error": "MEDIA_ENGINE_UNAVAILABLE", "details": str(exc)})
        return JSONResponse(status_code=200, content=result)

    # ---------- 角色视觉资产（定妆照 / 三视图 / 表情表） ----------

    @app.post("/specs/{spec_id}/characters/{character_id}/reference-assets", status_code=201)
    async def generate_reference_asset_endpoint(
        spec_id: str,
        character_id: str,
        request: Request,
    ) -> Response:
        """生成角色视觉资产（不修改不可变规格快照，结果落 CharacterAsset）。"""
        try:
            try:
                payload = await request.json()
                if not isinstance(payload, dict):
                    payload = {}
            except Exception:  # noqa: BLE001 - 空 body 默认生成身份板
                payload = {}
            view = await generate_reference_asset(
                spec_id,
                character_id,
                payload.get("kind", "identity_board"),
                payload.get("style"),
            )
        except CharacterAssetError as exc:
            return JSONResponse(
                status_code=409,
                content={"error": "CHARACTER_ASSET_ERROR", "details": str(exc)},
            )
        return JSONResponse(status_code=201, content=view)

    @app.get("/characters/{character_id}/reference-assets")
    async def list_reference_assets_endpoint(character_id: str) -> dict[str, object]:
        return {"items": await list_reference_assets(character_id)}

    # ---------- 迭代一 FR-14 妆造管理 + FR-17 一致性检测 ----------

    @app.post("/characters/{character_id}/looks", status_code=201)
    async def create_look_endpoint(character_id: str, request: Request) -> Response:
        """FR-14：为角色创建一套妆造（版本递增，旧版 superseded）。"""
        try:
            payload = await request.json()
            view = await create_look(character_id, payload)
        except Exception as exc:  # noqa: BLE001 - Pydantic 校验失败统一回 422
            return JSONResponse(status_code=422, content={"error": "INVALID_LOOK", "details": str(exc)})
        return JSONResponse(status_code=201, content=view)

    @app.get("/characters/{character_id}/looks")
    async def list_looks_endpoint(character_id: str) -> dict[str, object]:
        return {"items": await list_looks(character_id)}

    @app.post("/characters/{character_id}/consistency", status_code=200)
    async def check_consistency_endpoint(character_id: str, request: Request) -> Response:
        """FR-17：对同一角色多产物做锚点比对（只读）。"""
        try:
            payload = await request.json()
            view = await check_character_consistency(
                character_id,
                payload.get("identityProfile"),
                payload.get("assetIds", []),
            )
        except CharacterError as exc:
            return JSONResponse(status_code=422, content={"error": "CONSISTENCY_ERROR", "details": str(exc)})
        return JSONResponse(status_code=200, content=view)

    # ---------- 多语种译配（FR-12.5，P2 可选） ----------

    @app.post("/specs/{spec_id}/translations", status_code=201)
    async def generate_translations_endpoint(spec_id: str, request: Request) -> Response:
        """按目标语言生成对白/旁白译文（不改写规格快照，FR-12.5）。"""
        try:
            try:
                payload = await request.json()
                if not isinstance(payload, dict):
                    payload = {}
            except Exception:  # noqa: BLE001 - 空 body 默认译英文
                payload = {}
            view = await generate_translations(
                spec_id,
                payload.get("language", "en"),
                payload.get("sourceLanguage", "zh"),
            )
        except TranslationError as exc:
            return JSONResponse(
                status_code=400,
                content={"error": "TRANSLATION_ERROR", "details": str(exc)},
            )
        return JSONResponse(status_code=201, content=view)

    @app.get("/specs/{spec_id}/translations")
    async def list_translations_endpoint(spec_id: str) -> dict[str, object]:
        return {"items": await list_translations(spec_id)}

    @app.get("/specs/{spec_id}/translations/{language}")
    async def get_translation_endpoint(spec_id: str, language: str) -> Response:
        try:
            view = await get_translation(spec_id, language)
        except TranslationError as exc:
            return JSONResponse(
                status_code=400,
                content={"error": "TRANSLATION_ERROR", "details": str(exc)},
            )
        if view is None:
            return JSONResponse(status_code=404, content={"error": "TRANSLATION_NOT_FOUND"})
        return JSONResponse(status_code=200, content=view)

    @app.post("/projects/{project_id}/generate-spec", status_code=200)
    async def generate_spec_endpoint(project_id: str, request: Request) -> Response:
        """M1 对话收敛：调用 LLM 生成结构化草稿（不落库，返回给前端预览）。"""
        try:
            payload = await request.json()
            kind = payload.get("kind")
            idea = payload.get("idea", "")
            history = payload.get("history", [])

            llm_config = get_resolver().llm_client_config()
            if not llm_config or not all(
                llm_config.get(key) for key in ("base_url", "api_key", "model")
            ):
                return JSONResponse(
                    status_code=503,
                    content={"error": "LLM_NOT_CONFIGURED", "details": "缺少 LLM 配置或密钥环境变量"},
                )
            config = LLMConfig(
                base_url=llm_config["base_url"],
                api_key=llm_config["api_key"],
                model=llm_config["model"],
                api_kind=llm_config["api_kind"],
            )

            image_paths = payload.get("imagePaths")
            if image_paths is not None and not isinstance(image_paths, list):
                return JSONResponse(
                    status_code=400,
                    content={"error": "INVALID_IMAGE_PATHS", "details": "imagePaths 必须是字符串数组"},
                )
            enable_image_generation = payload.get("enableImageGeneration", False)
            if not isinstance(enable_image_generation, bool):
                return JSONResponse(
                    status_code=400,
                    content={
                        "error": "INVALID_IMAGE_GENERATION_FLAG",
                        "details": "enableImageGeneration 必须是布尔值",
                    },
                )
            draft = await generate_spec_draft(
                config,
                kind,
                idea,
                history,
                image_paths=image_paths,
                enable_image_generation=enable_image_generation,
            )
        except SpecValidationError as exc:
            return JSONResponse(status_code=422, content={"error": "INVALID_DRAFT", "details": str(exc)})
        except LLMOutputError as exc:
            return JSONResponse(status_code=502, content={"error": "LLM_OUTPUT_ERROR", "details": str(exc)})
        except LLMError as exc:
            return JSONResponse(status_code=502, content={"error": "LLM_ERROR", "details": str(exc)})

        return JSONResponse(status_code=200, content=draft)

    @app.post("/projects/{project_id}/specs", status_code=201)
    async def commit_spec_endpoint(project_id: str, request: Request) -> Response:
        """提交一个不可变规格快照（M1 对话收敛后的落库入口）。"""
        try:
            payload = await request.json()
            kind = payload.get("kind")
            spec = await commit_spec(
                project_id=project_id,
                kind=kind,
                story_bible=payload.get("storyBible", {}),
                shot_list=payload.get("shotList"),
                panel_script=payload.get("panelScript"),
            )
        except SpecValidationError as exc:
            return JSONResponse(status_code=422, content={"error": "INVALID_SPEC", "details": str(exc)})
        except SpecCommitError as exc:
            return JSONResponse(status_code=404, content={"error": "PROJECT_NOT_FOUND", "details": str(exc)})

        return JSONResponse(
            status_code=201,
            content={
                "id": spec.id,
                "projectId": spec.project_id,
                "version": spec.version,
                "kind": spec.kind,
                "status": spec.status,
            },
        )

    @app.get("/projects/{project_id}/specs")
    async def list_specs_endpoint(project_id: str) -> dict[str, object]:
        """列出项目全部规格快照（版本降序）。"""
        return {"items": await list_specs(project_id)}

    @app.get("/specs/{spec_id}")
    async def get_spec_endpoint(spec_id: str) -> Response:
        """按 spec id 读取单个规格快照视图。"""
        view = await get_spec(spec_id)
        if view is None:
            return JSONResponse(status_code=404, content={"error": "SPEC_NOT_FOUND"})
        return JSONResponse(status_code=200, content=view)

    @app.post("/specs/{spec_id}/approve", status_code=200)
    async def approve_spec_endpoint(spec_id: str) -> Response:
        """审批通过：DRAFT → APPROVED。"""
        try:
            view = await approve_spec(spec_id)
        except SpecStateError as exc:
            return JSONResponse(status_code=409, content={"error": "INVALID_STATE", "details": str(exc)})
        return JSONResponse(status_code=200, content=view)

    @app.post("/specs/{spec_id}/reject", status_code=200)
    async def reject_spec_endpoint(spec_id: str, request: Request) -> Response:
        """审批驳回：DRAFT → SUPERSEDED（需 reason）。"""
        try:
            payload = await request.json()
            view = await reject_spec(spec_id, payload.get("reason", ""))
        except SpecStateError as exc:
            return JSONResponse(status_code=409, content={"error": "INVALID_STATE", "details": str(exc)})
        return JSONResponse(status_code=200, content=view)

    # ---------- M2 关键帧 ----------

    @app.post("/specs/{spec_id}/keyframes", status_code=201)
    async def generate_keyframes_endpoint(spec_id: str) -> Response:
        """为已 APPROVED 规格的每个镜头生成关键帧（FR-4.1）。"""
        try:
            views = await generate_keyframes(spec_id)
        except KeyframeError as exc:
            return JSONResponse(status_code=409, content={"error": "KEYFRAME_ERROR", "details": str(exc)})
        return JSONResponse(status_code=201, content={"items": views})

    @app.post("/keyframes/{keyframe_id}/regenerate", status_code=200)
    async def regenerate_keyframe_endpoint(keyframe_id: str) -> Response:
        """单镜重绘（最多 3 版，FR-4.2）。"""
        try:
            view = await regenerate_keyframe(keyframe_id)
        except KeyframeError as exc:
            return JSONResponse(status_code=409, content={"error": "KEYFRAME_ERROR", "details": str(exc)})
        return JSONResponse(status_code=200, content=view)

    @app.post("/keyframes/{keyframe_id}/approve", status_code=200)
    async def approve_keyframe_endpoint(keyframe_id: str) -> Response:
        """逐镜强制确认：通过（ADR-3）。"""
        try:
            view = await approve_keyframe(keyframe_id)
        except KeyframeError as exc:
            return JSONResponse(status_code=409, content={"error": "KEYFRAME_ERROR", "details": str(exc)})
        return JSONResponse(status_code=200, content=view)

    @app.post("/keyframes/{keyframe_id}/reject", status_code=200)
    async def reject_keyframe_endpoint(keyframe_id: str, request: Request) -> Response:
        """逐镜强制确认：驳回（需 reason，ADR-3）。"""
        try:
            payload = await request.json()
            view = await reject_keyframe(keyframe_id, payload.get("reason", ""))
        except KeyframeError as exc:
            return JSONResponse(status_code=409, content={"error": "KEYFRAME_ERROR", "details": str(exc)})
        return JSONResponse(status_code=200, content=view)

    # ---------- M3 视频编排 ----------

    @app.post("/specs/{spec_id}/videos", status_code=201)
    async def generate_videos_endpoint(spec_id: str) -> Response:
        """为已逐镜确认的关键帧生成视频片段（FR-6，只处理已确认镜头）。"""
        try:
            views = await generate_videos(spec_id)
        except VideoError as exc:
            return JSONResponse(status_code=409, content={"error": "VIDEO_ERROR", "details": str(exc)})
        return JSONResponse(status_code=201, content={"items": views})

    @app.get("/specs/{spec_id}/videos")
    async def list_videos_endpoint(spec_id: str) -> dict[str, object]:
        """列出规格下已生成视频片段。"""
        return {"items": await list_videos(spec_id)}

    # ---------- M4 合成与导出 ----------

    @app.post("/specs/{spec_id}/compose", status_code=201)
    async def compose_video_endpoint(spec_id: str, request: Request) -> Response:
        """合成短剧成片（TTS 旁白 + SRT 字幕 + 落库，FR-8/8.5）。

        body 可选：{ language? }；指定语言时消费已生成的译文。
        """
        try:
            try:
                payload = await request.json()
                if not isinstance(payload, dict):
                    payload = {}
            except Exception:  # noqa: BLE001 - 空 body 兼容旧行为
                payload = {}
            result = await compose_video(spec_id, language=payload.get("language"), settings=settings)
        except ComposeError as exc:
            return JSONResponse(status_code=409, content={"error": "COMPOSE_ERROR", "details": str(exc)})
        return JSONResponse(status_code=201, content=result)

    # ---------- M4 动漫产线 ----------

    @app.post("/specs/{spec_id}/panels", status_code=201)
    async def generate_panels_endpoint(spec_id: str, request: Request) -> Response:
        """逐格生成图片（FR-10A.2）。

        body 可选：{ protocolId? }；用于判定 ControlNet 能力（P2），空 body 兼容旧行为。
        """
        try:
            try:
                payload = await request.json()
                if not isinstance(payload, dict):
                    payload = {}
            except Exception:  # noqa: BLE001 - 空 body 视为默认协议
                payload = {}
            views = await generate_panels(spec_id, protocol_id=payload.get("protocolId"))
        except MangaError as exc:
            return JSONResponse(status_code=409, content={"error": "MANGA_ERROR", "details": str(exc)})
        except IntegrityError:
            # 并发重复提交时兜底：固定 id 的唯一键冲突不应变成 500
            return JSONResponse(
                status_code=409,
                content={
                    "error": "PANELS_ALREADY_GENERATED",
                    "details": "画格已生成，请勿重复提交；如需重绘请逐格操作",
                },
            )
        return JSONResponse(status_code=201, content={"items": views})

    @app.post("/panels/{panel_id}/approve", status_code=200)
    async def approve_panel_endpoint(panel_id: str) -> Response:
        """逐格强制确认：通过（FR-10A.3）。"""
        try:
            view = await approve_panel(panel_id)
        except MangaError as exc:
            return JSONResponse(status_code=409, content={"error": "MANGA_ERROR", "details": str(exc)})
        return JSONResponse(status_code=200, content=view)

    @app.post("/panels/{panel_id}/reject", status_code=200)
    async def reject_panel_endpoint(panel_id: str, request: Request) -> Response:
        """逐格强制确认：驳回（FR-10A.3）。"""
        try:
            payload = await request.json()
            view = await reject_panel(panel_id, payload.get("reason", ""))
        except MangaError as exc:
            return JSONResponse(status_code=409, content={"error": "MANGA_ERROR", "details": str(exc)})
        return JSONResponse(status_code=200, content=view)

    @app.post("/panels/{panel_id}/regenerate", status_code=200)
    async def regenerate_panel_endpoint(panel_id: str, request: Request) -> Response:
        """重绘被驳回的画格（FR-10A.3 / FR-13）。

        body 可选：{ maskImageUrl?, maskMode?, protocolId? }；有 mask 走局部重绘。
        """
        try:
            try:
                payload = await request.json()
                if not isinstance(payload, dict):
                    payload = {}
            except Exception:  # noqa: BLE001 - 空 body 视为整图重绘
                payload = {}
            mask_url = payload.get("maskImageUrl")
            mode = MaskMode(payload.get("maskMode", "replace"))
            view = await regenerate_panel(
                panel_id,
                mask_image_url=mask_url,
                mask_mode=mode,
                protocol_id=payload.get("protocolId"),
            )
        except (MangaError, ValueError) as exc:
            return JSONResponse(status_code=409, content={"error": "MANGA_ERROR", "details": str(exc)})
        return JSONResponse(status_code=200, content=view)

    # ---------- 局部视觉/妆造适配（FR-12.5 延伸） ----------

    @app.post("/panels/{panel_id}/adapt", status_code=200)
    async def adapt_panel_endpoint(panel_id: str, request: Request) -> Response:
        """识别 → 决策 → 执行局部适配（body: observations/directives/maskImageUrl/protocolId）。"""
        try:
            try:
                payload = await request.json()
                if not isinstance(payload, dict):
                    payload = {}
            except Exception:  # noqa: BLE001 - 空 body 表示无显式识别结果
                payload = {}
            result = await adapt_panel(
                panel_id,
                observations=payload.get("observations"),
                directives=payload.get("directives"),
                mask_image_url=payload.get("maskImageUrl"),
                protocol_id=payload.get("protocolId"),
            )
        except (AdaptationError, ValueError) as exc:
            return JSONResponse(
                status_code=409,
                content={"error": "ADAPTATION_ERROR", "details": str(exc)},
            )
        return JSONResponse(status_code=200, content=result)

    @app.get("/panels/{panel_id}/adaptations")
    async def list_adaptations_endpoint(panel_id: str) -> dict[str, object]:
        return {"items": await list_adaptations(panel_id)}

    @app.post("/specs/{spec_id}/compose-pages", status_code=201)
    async def compose_pages_endpoint(spec_id: str, request: Request) -> Response:
        """气泡排版 + 导出（FR-10A.4/10A.5）。"""
        try:
            payload = await request.json()
            result = await compose_pages(
                spec_id,
                format=payload.get("format", "pdf"),
                language=payload.get("language"),
            )
        except MangaError as exc:
            return JSONResponse(status_code=409, content={"error": "MANGA_ERROR", "details": str(exc)})
        return JSONResponse(status_code=201, content=result)

    # ---------- WorkflowRun 编排引擎 ----------

    @app.post("/runs", status_code=201)
    async def start_run_endpoint(request: Request) -> Response:
        """创建 WorkflowRun（绑定 APPROVED 规格，进入产线首阶段）。"""
        try:
            payload = await request.json()
            view = await start_run(payload.get("specId", ""))
        except WorkflowError as exc:
            return JSONResponse(status_code=409, content={"error": "WORKFLOW_ERROR", "details": str(exc)})
        return JSONResponse(status_code=201, content=view)

    @app.get("/runs/{run_id}")
    async def get_run_endpoint(run_id: str) -> Response:
        view = await get_run(run_id)
        if view is None:
            return JSONResponse(status_code=404, content={"error": "RUN_NOT_FOUND"})
        return JSONResponse(status_code=200, content=view)

    @app.post("/runs/{run_id}/events", status_code=201)
    async def record_event_endpoint(run_id: str, request: Request) -> Response:
        """记录事件并推进状态机（幂等）。"""
        try:
            payload = await request.json()
            view = await record_event(run_id, payload.get("type", ""), payload.get("payload", {}))
        except WorkflowError as exc:
            return JSONResponse(status_code=409, content={"error": "WORKFLOW_ERROR", "details": str(exc)})
        return JSONResponse(status_code=201, content=view)

    @app.get("/runs/{run_id}/events")
    async def list_events_endpoint(run_id: str) -> dict[str, object]:
        return {"items": await list_events(run_id)}

    @app.get("/runs")
    async def list_runs_endpoint(project_id: str | None = None) -> dict[str, object]:
        """FR-10 运行记录只读列表。"""
        return {"items": await list_runs(project_id)}

    @app.post("/runs/{run_id}/resume", status_code=200)
    async def resume_run_endpoint(run_id: str, request: Request) -> Response:
        """显式恢复：清除 WAITING_RECOVERY，回到 checkpoint 阶段。"""
        try:
            payload = await request.json()
            view = await resume_run(run_id, payload.get("reason", ""))
        except WorkflowError as exc:
            return JSONResponse(status_code=409, content={"error": "WORKFLOW_ERROR", "details": str(exc)})
        return JSONResponse(status_code=200, content=view)

    # ---------- M6 系列化生产（FR-12 / ADR-9） ----------

    @app.get("/series")
    async def list_series_endpoint() -> dict[str, object]:
        return {"items": await list_series()}

    @app.post("/series", status_code=201)
    async def create_series_endpoint(request: Request) -> Response:
        try:
            payload = SeriesCreateRequest.model_validate(await request.json())
        except Exception as exc:  # noqa: BLE001 - 契约校验失败统一 400
            return JSONResponse(status_code=400, content={"error": "INVALID_SERIES", "details": str(exc)})
        return JSONResponse(
            status_code=201,
            content=await create_series(payload.title, payload.genre, payload.style),
        )

    @app.get("/series/{series_id}")
    async def get_series_endpoint(series_id: str) -> Response:
        view = await get_series(series_id)
        if view is None:
            return JSONResponse(status_code=404, content={"error": "SERIES_NOT_FOUND"})
        return JSONResponse(status_code=200, content=view)

    @app.post("/series/{series_id}/episodes", status_code=201)
    async def create_episode_endpoint(series_id: str, request: Request) -> Response:
        try:
            payload = EpisodeCreateRequest.model_validate(await request.json())
        except Exception as exc:  # noqa: BLE001
            return JSONResponse(status_code=400, content={"error": "INVALID_EPISODE", "details": str(exc)})
        try:
            view = await create_episode(series_id, payload.index, payload.title, payload.synopsis)
        except SeriesError as exc:
            return JSONResponse(status_code=404, content={"error": "SERIES_NOT_FOUND", "details": str(exc)})
        return JSONResponse(status_code=201, content=view)

    @app.post("/series/{series_id}/props", status_code=201)
    async def create_prop_endpoint(series_id: str, request: Request) -> Response:
        try:
            payload = PropCreateRequest.model_validate(await request.json())
        except Exception as exc:  # noqa: BLE001
            return JSONResponse(status_code=400, content={"error": "INVALID_PROP", "details": str(exc)})
        try:
            view = await create_prop(
                series_id,
                payload.kind.value,
                payload.name,
                payload.description,
                payload.reference_image_url,
                payload.tags,
            )
        except SeriesError as exc:
            return JSONResponse(status_code=404, content={"error": "SERIES_NOT_FOUND", "details": str(exc)})
        return JSONResponse(status_code=201, content=view)

    @app.get("/series/{series_id}/reuse-context")
    async def reuse_context_endpoint(series_id: str) -> Response:
        try:
            return JSONResponse(status_code=200, content=await reuse_context(series_id))
        except SeriesError as exc:
            return JSONResponse(status_code=404, content={"error": "SERIES_NOT_FOUND", "details": str(exc)})

    @app.get("/series/{series_id}/consistency")
    async def consistency_endpoint(series_id: str) -> Response:
        try:
            return JSONResponse(status_code=200, content=await validate_series_consistency(series_id))
        except SeriesError as exc:
            return JSONResponse(status_code=404, content={"error": "SERIES_NOT_FOUND", "details": str(exc)})

    @app.post("/series/{series_id}/batch", status_code=200)
    async def batch_endpoint(series_id: str, request: Request) -> Response:
        try:
            payload = BatchActionRequest.model_validate(await request.json())
        except Exception as exc:  # noqa: BLE001
            return JSONResponse(status_code=400, content={"error": "INVALID_BATCH_ACTION", "details": str(exc)})
        if await get_series(series_id) is None:
            return JSONResponse(status_code=404, content={"error": "SERIES_NOT_FOUND"})
        try:
            items = (
                await batch_generate(series_id)
                if payload.action == "generate"
                else await batch_export(series_id, payload.aspect_ratio)
            )
        except SeriesError as exc:
            return JSONResponse(status_code=400, content={"error": "BATCH_EXPORT_FAILED", "details": str(exc)})
        return JSONResponse(status_code=200, content={"items": items})

    # ---------- FR-1.5 凭证管理（只存引用） ----------

    @app.post("/credentials", status_code=201)
    async def save_credential_endpoint(request: Request) -> Response:
        """保存凭证引用（不明文，FR-1.5）。"""
        try:
            payload = await request.json()
            view = await save_credential(
                payload.get("protocolId", ""),
                payload.get("apiKeyRef", ""),
                payload.get("modelId", ""),
            )
        except CredentialError as exc:
            return JSONResponse(status_code=400, content={"error": "INVALID_CREDENTIAL", "details": str(exc)})
        return JSONResponse(status_code=201, content=view)

    @app.get("/credentials")
    async def list_credentials_endpoint() -> dict[str, object]:
        return {"items": await list_credentials()}

    @app.post("/credentials/key", status_code=201)
    async def save_plaintext_key_endpoint(request: Request) -> Response:
        """决策 #37：前端直填 Key，worker 加密落库（不回传明文/密文）。"""
        try:
            payload = await request.json()
            view = await save_plaintext_credential(
                payload.get("protocolId", ""),
                payload.get("apiKey", ""),
                payload.get("modelId", ""),
            )
            # 保存后立即刷新 resolver 内存里的解密 Key（避免重启才生效）
            from .modules.credential.service import load_all_plaintext_keys
            get_resolver().preload_db_keys(await load_all_plaintext_keys())
        except CredentialError as exc:
            return JSONResponse(status_code=400, content={"error": "INVALID_CREDENTIAL", "details": str(exc)})
        return JSONResponse(status_code=201, content=view)

    @app.post("/protocols", status_code=201)
    async def register_protocol(request: Request) -> Response:
        try:
            payload = ProtocolDescriptor.model_validate(await request.json())
        except Exception as exc:  # noqa: BLE001 - 契约校验失败统一回 400
            return JSONResponse(
                status_code=400,
                content={"error": "INVALID_PROTOCOL", "details": str(exc)},
            )
        protocol_registry.register(payload)
        # 决策 #36：持久化自定义协议
        if payload.mode == "custom":
            await save_custom_protocol(payload.model_dump(mode="json", by_alias=True))
        return JSONResponse(status_code=201, content=payload.model_dump(mode="json", by_alias=True))

    @app.delete("/protocols/{descriptor_id}", status_code=204)
    async def unregister_protocol(descriptor_id: str) -> Response:
        if not protocol_registry.unregister(descriptor_id):
            return JSONResponse(status_code=404, content={"error": "PROTOCOL_NOT_FOUND"})
        await delete_custom_protocol(descriptor_id)
        return Response(status_code=204)

    @app.post("/protocols/{descriptor_id}/test-connection", status_code=200)
    async def test_connection_endpoint(descriptor_id: str) -> Response:
        """协议连接测试（FR-1.1）。"""
        descriptor = protocol_registry.get(descriptor_id)
        if descriptor is None:
            return JSONResponse(status_code=404, content={"error": "PROTOCOL_NOT_FOUND"})
        result = await test_connection(descriptor)
        return JSONResponse(status_code=200, content=result)

    @app.post("/mock/image/submit", status_code=202)
    async def submit_image(req: ImageGenerationRequest) -> dict[str, object]:
        job = await mock_image_port.submit(req)
        estimate = mock_image_port.estimate_cost(req)
        return {"jobId": job.job_id, "estimate": estimate.model_dump()}

    @app.post("/mock/video/submit", status_code=202)
    async def submit_video(req: VideoGenerationRequest) -> dict[str, object]:
        job = await mock_video_port.submit(req)
        estimate = mock_video_port.estimate_cost(req)
        return {"jobId": job.job_id, "estimate": estimate.model_dump()}

    @app.post("/mock/tts/submit", status_code=202)
    async def submit_tts(req: TTSRequest) -> dict[str, object]:
        job = await mock_tts_port.submit(req)
        estimate = mock_tts_port.estimate_cost(req)
        return {"jobId": job.job_id, "estimate": estimate.model_dump()}

    @app.post("/mock/inpaint/submit", status_code=202)
    async def submit_inpaint(req: InpaintRequest) -> dict[str, object]:
        job = await mock_inpaint_port.submit(req)
        estimate = mock_inpaint_port.estimate_cost(req)
        return {"jobId": job.job_id, "estimate": estimate.model_dump()}

    @app.post("/mock/layout/compose", status_code=202)
    async def compose(req: LayoutRequest) -> dict[str, object]:
        result = await compose_layout(req)
        return result.model_dump(mode="json", by_alias=True)

    @app.post("/render/layout", status_code=200)
    async def render_layout_endpoint(req: LayoutRequest) -> dict[str, object]:
        """真实 Pillow 排版：绘制气泡/文本框/特效并写出 PNG/PDF。"""
        result = render_layout(req, settings.render_output_dir)
        return result.model_dump(mode="json", by_alias=True)

    @app.post("/quality/check", status_code=200)
    async def quality_check_endpoint(req: QualityCheckInput) -> dict[str, object]:
        """迭代一 FR-16 质量检测：图片/视频/长图三维规则级质检 + 评分。"""
        report = check_quality(req)
        return report.model_dump(mode="json", by_alias=True)

    @app.post("/render/layout/segments", status_code=200)
    async def render_layout_segments_endpoint(req: LayoutRequest) -> dict[str, object]:
        """迭代一 FR-18 长图分段导出：按每段 6 个画格切片，边界不切气泡。"""
        result = render_layout_segments(req, settings.render_output_dir, panels_per_segment=6)
        return result

    # ---------- 迭代一 I4：缓存 / 任务状态 / 内容安全 ----------

    @app.post("/cache/lookup", status_code=200)
    async def cache_lookup_endpoint(request: Request) -> Response:
        """FR-20 生成缓存：命中返回既有产物，未命中返回 miss。"""
        payload = await request.json()
        cache_key = payload.get("cacheKey") or compute_cache_key(
            payload.get("prompt", ""),
            payload.get("refImages", []),
            payload.get("params", {}),
            payload.get("model", ""),
        )
        hit = await lookup_cache(cache_key)
        if hit is None:
            return JSONResponse(status_code=200, content={"hit": False, "cacheKey": cache_key})
        return JSONResponse(status_code=200, content={"hit": True, **hit})

    @app.post("/cache/put", status_code=201)
    async def cache_put_endpoint(request: Request) -> Response:
        """FR-20：写入缓存。"""
        payload = await request.json()
        cache_key = payload.get("cacheKey") or compute_cache_key(
            payload.get("prompt", ""),
            payload.get("refImages", []),
            payload.get("params", {}),
            payload.get("model", ""),
        )
        view = await put_cache(cache_key, payload.get("assetUrl", ""), payload.get("expiresAt"))
        return JSONResponse(status_code=201, content=view)

    @app.delete("/cache/{cache_key}", status_code=204)
    async def cache_invalidate_endpoint(cache_key: str) -> Response:
        """FR-20：手动失效缓存。"""
        ok = await invalidate_cache(cache_key)
        return Response(status_code=204 if ok else 404)

    @app.post("/moderation/check", status_code=200)
    async def moderation_check_endpoint(request: Request) -> Response:
        """FR-22 内容安全：违规拦截。"""
        payload = await request.json()
        result = moderate_text(payload.get("text", ""))
        return JSONResponse(status_code=200, content=result.model_dump(mode="json"))

    @app.get("/mock/jobs/{job_id}")
    async def poll_job(job_id: str) -> Response:
        for port in ALL_MOCK_PORTS:
            try:
                job = await port.poll(job_id)
            except KeyError:
                continue
            return JSONResponse(content=job.model_dump(mode="json", by_alias=True))
        return JSONResponse(status_code=404, content={"error": "JOB_NOT_FOUND"})

    return app


def main() -> None:
    import uvicorn

    settings = load_settings()
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
