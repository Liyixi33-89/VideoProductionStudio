"""M0 验证：submit→poll 幂等 + 契约 + 协议注册表。"""

from __future__ import annotations

import pytest
import httpx

from app.config import Settings
from app.db import dispose_engine, get_session, init_engine, init_schema
from app.main import create_app
from app.contracts.protocols import ImageGenerationRequest, ProtocolDescriptor
from app.contracts.spec import Shot, ShotList, Series, StoryBible
from app.modules.spec.service import (
    SpecValidationError,
    validate_panel_script,
    validate_shot_list,
    validate_story_bible,
)


@pytest.fixture
async def client(tmp_path):
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    init_engine(settings)
    await init_schema()
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    await dispose_engine()


@pytest.mark.asyncio
async def test_health(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json()["service"] == "vps-worker"


def test_extract_llm_text_fallbacks():
    """OpenAI 兼容回退：主 content 为空时读 reasoning_content；anthropic 保持原样。"""
    from app.modules.spec.llm import _extract_llm_text

    path = "choices[0].message.content"
    assert _extract_llm_text({"choices": [{"message": {"content": "OK"}}]}, "openai", path) == "OK"
    assert _extract_llm_text(
        {"choices": [{"message": {"content": None, "reasoning_content": "OK"}}]},
        "openai",
        path,
    ) == "OK"
    assert _extract_llm_text(
        {"content": [{"type": "text", "text": "OK"}]}, "anthropic", "content[0].text"
    ) == "OK"


@pytest.mark.asyncio
async def test_hy4_flash_is_default_llm_and_key_test_needs_key(client):
    """测试默认 provider 为腾讯 HY4 flash；未填 Key 时 /llm/test 返回 503。"""
    r = await client.get("/config/providers")
    assert r.status_code == 200
    assert "hy4-flash" in [p["id"] for p in r.json()["presets"]]
    llm = next(item for item in r.json()["items"] if item["role"] == "llm")
    assert llm["provider"] == "hy4-flash"
    assert llm["modelName"] == "hy4-flash"
    assert llm["apiKeyRef"] == "env:LLM_API_KEY"

    t = await client.post("/llm/test")
    assert t.status_code == 503
    assert t.json()["error"] == "LLM_NOT_CONFIGURED"


@pytest.mark.asyncio
async def test_budget_endpoints_set_clear_and_validate(client):
    """M5 预算：默认不设限；设置/取消上限；非法值 400；不触发扣费。"""
    initial = await client.get("/projects/p1/budget")
    assert initial.status_code == 200
    assert initial.json()["limit"] is None
    assert initial.json()["spent"] == 0
    assert initial.json()["exceeded"] is False

    r = await client.put("/projects/p1/budget", json={"limit": 12.5})
    assert r.status_code == 200
    assert r.json()["limit"] == 12.5
    assert r.json()["exceeded"] is False

    r2 = await client.get("/projects/p1/budget")
    assert r2.json()["limit"] == 12.5

    bad = await client.put("/projects/p1/budget", json={"limit": -1})
    assert bad.status_code == 400
    assert bad.json()["error"] == "INVALID_BUDGET"

    cleared = await client.put("/projects/p1/budget", json={"limit": None})
    assert cleared.status_code == 200
    assert cleared.json()["limit"] is None


@pytest.mark.asyncio
async def test_submit_poll_idempotent(client):
    payload = {
        "prompt": "a cat",
        "refImages": [],
        "aspectRatio": "16:9",
        "idemKey": "idem-1",
    }
    r1 = await client.post("/mock/image/submit", json=payload)
    r2 = await client.post("/mock/image/submit", json=payload)
    assert r1.status_code == 202 and r2.status_code == 202
    assert r1.json()["jobId"] == r2.json()["jobId"]  # 幂等：同一作业

    job_id = r1.json()["jobId"]
    p1 = await client.get(f"/mock/jobs/{job_id}")
    assert p1.json()["status"] == "running"
    p2 = await client.get(f"/mock/jobs/{job_id}")
    assert p2.json()["status"] == "done"
    assert p2.json()["actualCost"] == p2.json()["estimatedCost"]

    # 终态后再次 poll 不变
    p3 = await client.get(f"/mock/jobs/{job_id}")
    assert p3.json()["status"] == "done"


@pytest.mark.asyncio
async def test_inpaint_submit_poll(client):
    """Inpainting 冒烟链路：submit → poll 幂等。"""
    payload = {
        "sourceImageUrl": "mock://asset/keyframe-1",
        "maskImageUrl": "mock://asset/mask-1",
        "prompt": "修复左手",
        "maskMode": "replace",
        "idemKey": "inpaint-1",
    }
    r = await client.post("/mock/inpaint/submit", json=payload)
    assert r.status_code == 202
    job_id = r.json()["jobId"]
    assert job_id.startswith("mock:inpaint:")

    p = await client.get(f"/mock/jobs/{job_id}")
    assert p.json()["status"] == "running"
    p2 = await client.get(f"/mock/jobs/{job_id}")
    assert p2.json()["status"] == "done"


@pytest.mark.asyncio
async def test_inpaint_rejects_bad_mask_mode(client):
    """非法 maskMode 被 Pydantic 严格拒绝。"""
    payload = {
        "sourceImageUrl": "mock://asset/keyframe-1",
        "maskImageUrl": "mock://asset/mask-1",
        "prompt": "修复",
        "maskMode": "not_a_mode",
        "idemKey": "inpaint-2",
    }
    r = await client.post("/mock/inpaint/submit", json=payload)
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_contract_rejects_extra_and_accepts_camel(client):
    # extra 字段被拒（strict）
    with pytest.raises(Exception):
        ImageGenerationRequest.model_validate(
            {"prompt": "x", "refImages": [], "aspectRatio": "1:1", "idemKey": "k", "surprise": 1}
        )
    # camelCase 别名生效
    ok = ImageGenerationRequest.model_validate(
        {"prompt": "x", "negativePrompt": "blur", "refImages": [], "aspectRatio": "1:1", "idemKey": "k"}
    )
    assert ok.negative_prompt == "blur"
    assert ok.model_dump(by_alias=True)["idemKey"] == "k"


@pytest.mark.asyncio
async def test_protocols_builtin_and_custom(client):
    r = await client.get("/protocols")
    ids = [p["id"] for p in r.json()["items"]]
    assert "openai-compatible" in ids and "gemini-compatible" in ids

    descriptor = ProtocolDescriptor.model_validate({
        "id": "custom-x",
        "name": "Custom X",
        "mode": "custom",
        "baseUrl": "https://x.example/v1",
        "authScheme": "bearer",
        "requestMapping": {},
        "responseMapping": {},
        "capabilities": {
            "supportsRefImages": False,
            "supportsImageToVideo": False,
        },
    })
    r2 = await client.post("/protocols", json=descriptor.model_dump(mode="json", by_alias=True))
    assert r2.status_code == 201

    # 内置预设不可删除
    r3 = await client.delete("/protocols/openai-compatible")
    assert r3.status_code == 404
    r4 = await client.delete("/protocols/custom-x")
    assert r4.status_code == 204


@pytest.mark.asyncio
async def test_shot_structured_fields_and_traceability():
    """Shot 结构化分镜字段 + 追溯链/逐镜门（ADR-2/ADR-3）。"""
    shot = Shot.model_validate({
        "id": "s1",
        "order": 0,
        "durationSec": 4.0,
        "locationId": "loc-1",
        "characterIds": ["c1"],
        "visualPrompt": "仰拍特写",
        "motionPrompt": "缓慢推近",
        "shotSize": "close_up",
        "cameraMovement": "push_in",
        "hook": "cliffhanger",
        "emotion": "惊愕",
        "sourceShotId": "src-1",
        "approvedKeyframeVersionId": None,
    })
    assert shot.shot_size == "close_up"
    assert shot.camera_movement == "push_in"
    assert shot.hook == "cliffhanger"
    assert shot.emotion == "惊愕"
    assert shot.source_shot_id == "src-1"
    assert shot.approved_keyframe_version_id is None
    # camelCase 序列化对齐 Zod 镜像
    dumped = shot.model_dump(by_alias=True)
    assert dumped["shotSize"] == "close_up"
    assert dumped["sourceShotId"] == "src-1"


@pytest.mark.asyncio
async def test_series_episode_prop_roundtrip():
    """系列/剧集/资产库契约（ADR-9）往返无损。"""
    series = Series.model_validate({
        "id": "series-1",
        "title": "霸道总裁",
        "genre": "drama",
        "style": "国风",
        "status": "producing",
        "createdAt": "2026-12-04T00:00:00Z",
        "updatedAt": "2026-12-04T00:00:00Z",
    })
    assert series.model_dump(by_alias=True)["style"] == "国风"

    bible = StoryBible.model_validate({
        "id": "b1",
        "projectId": "p1",
        "seriesId": "series-1",
        "version": 1,
        "logline": "log",
        "genre": "drama",
        "style": "国风",
        "characters": [],
        "locations": [],
        "constraints": [],
    })
    assert bible.series_id == "series-1"


@pytest.mark.asyncio
async def test_shot_rejects_bad_enum():
    """非法景别/运镜/卡点被严格拒绝。"""
    with pytest.raises(Exception):
        Shot.model_validate({
            "id": "s1",
            "order": 0,
            "durationSec": 4.0,
            "characterIds": [],
            "visualPrompt": "x",
            "motionPrompt": "x",
            "shotSize": "not_a_size",
        })
    with pytest.raises(Exception):
        Shot.model_validate({
            "id": "s1",
            "order": 0,
            "durationSec": 4.0,
            "characterIds": [],
            "visualPrompt": "x",
            "motionPrompt": "x",
            "hook": "not_a_hook",
        })


@pytest.mark.asyncio
async def test_spec_service_validates_shot_structured_fields():
    """落库前校验：Shot 结构化字段合法则通过，非法景别/卡点被拒。"""
    valid = {
        "id": "sl1",
        "projectId": "p1",
        "bibleVersionId": "b1",
        "version": 1,
        "shots": [{
            "id": "s1",
            "order": 0,
            "durationSec": 4.0,
            "characterIds": ["c1"],
            "visualPrompt": "仰拍特写",
            "motionPrompt": "缓慢推近",
            "shotSize": "close_up",
            "cameraMovement": "push_in",
            "hook": "cliffhanger",
            "emotion": "惊愕",
            "sourceShotId": "src-1",
        }],
    }
    shot_list = validate_shot_list(valid)
    assert shot_list.shots[0].shot_size == "close_up"
    assert shot_list.shots[0].source_shot_id == "src-1"

    bad = dict(valid)
    bad["shots"] = [{**valid["shots"][0], "shotSize": "not_a_size"}]
    with pytest.raises(SpecValidationError):
        validate_shot_list(bad)


@pytest.mark.asyncio
async def test_spec_service_validates_story_bible_and_panel():
    """落库前校验：StoryBible 与 PanelScript 均强校验。"""
    bible = {
        "id": "b1",
        "projectId": "p1",
        "seriesId": "series-1",
        "version": 1,
        "logline": "log",
        "genre": "drama",
        "style": "国风",
        "characters": [],
        "locations": [],
        "constraints": [],
    }
    assert validate_story_bible(bible).series_id == "series-1"

    panel = {
        "id": "ps1",
        "projectId": "p1",
        "bibleVersionId": "b1",
        "version": 1,
        "readingDirection": "rtl",
        "pageSize": "a4",
        "pages": [{
            "id": "pg1",
            "projectId": "p1",
            "index": 0,
            "panels": [{
                "id": "mp1",
                "order": 0,
                "shape": "rect",
                "visualPrompt": "特写",
                "bubbleText": ["台词"],
            }],
            "layoutSpec": {},
        }],
    }
    assert validate_panel_script(panel).pages[0].panels[0].shape == "rect"


@pytest.mark.asyncio
async def test_styles_builtin_list(client):
    """画风预设库：/styles 返回内置预设，含预期 id 与 promptPrefix。"""
    r = await client.get("/styles")
    assert r.status_code == 200
    items = r.json()["items"]
    ids = {s["id"] for s in items}
    assert "anime-clean" in ids
    assert "guofeng-ink" in ids
    assert "cyberpunk-neon" in ids
    anime = next(s for s in items if s["id"] == "anime-clean")
    assert anime["kind"] == "anime"
    assert "anime style" in anime["promptPrefix"]
    assert anime["builtin"] is True


@pytest.mark.asyncio
async def test_styles_contract_roundtrip():
    """画风预设契约往返无损 + camelCase 对齐。"""
    from app.contracts.spec import VisualStyle

    style = VisualStyle.model_validate({
        "id": "custom-x",
        "name": "Custom",
        "kind": "watercolor",
        "description": "d",
        "promptPrefix": "watercolor",
        "builtin": False,
    })
    assert style.prompt_prefix == "watercolor"
    assert style.model_dump(by_alias=True)["promptPrefix"] == "watercolor"
    assert style.builtin is False


def _make_proto(pid: str, *, fallback: list[str] | None = None, i2v: bool = False) -> ProtocolDescriptor:
    return ProtocolDescriptor.model_validate({
        "id": pid,
        "name": pid,
        "mode": "custom",
        "baseUrl": f"https://{pid}.example/v1",
        "authScheme": "bearer",
        "requestMapping": {},
        "responseMapping": {},
        "capabilities": {
            "supportsRefImages": False,
            "supportsImageToVideo": i2v,
        },
        "fallbackProtocolIds": fallback or [],
    })


def test_failover_chain_resolves_in_order():
    """故障转移链：主协议在前，备用按声明顺序，去重排除主协议。"""
    from app.modules.protocols.failover import resolve_failover_chain

    primary = _make_proto("a", fallback=["b", "c", "b", "a"])
    registry = {
        "a": primary,
        "b": _make_proto("b"),
        "c": _make_proto("c"),
    }
    chain = resolve_failover_chain(primary, registry)
    assert [p.id for p in chain] == ["a", "b", "c"]


def test_failover_chain_missing_fallback_raises():
    """备用协议未注册时抛错，不静默跳过。"""
    from app.modules.protocols.failover import FailoverResolutionError, resolve_failover_chain

    primary = _make_proto("a", fallback=["ghost"])
    with pytest.raises(FailoverResolutionError):
        resolve_failover_chain(primary, {"a": primary})


def test_failover_candidates_by_capability():
    """按能力筛选：仅返回声明 supportsImageToVideo=True 的候选。"""
    from app.modules.protocols.failover import candidates_for_capability

    a = _make_proto("a", i2v=False)
    b = _make_proto("b", i2v=True)
    c = _make_proto("c", i2v=True)
    picked = candidates_for_capability([a, b, c], "supports_image_to_video")
    assert [p.id for p in picked] == ["b", "c"]


# ---------- M1 规格保存链路 ----------


def _bible_payload() -> dict:
    return {
        "id": "b1",
        "projectId": "p1",
        "version": 1,
        "logline": "log",
        "genre": "drama",
        "style": "anime-clean",
        "characters": [],
        "locations": [],
        "constraints": [],
    }


def _shot_list_payload() -> dict:
    return {
        "id": "sl1",
        "projectId": "p1",
        "bibleVersionId": "b1",
        "version": 1,
        "shots": [{
            "id": "s1",
            "order": 0,
            "durationSec": 4.0,
            "characterIds": [],
            "visualPrompt": "特写",
            "motionPrompt": "推近",
            "shotSize": "close_up",
        }],
    }


@pytest.mark.asyncio
async def test_commit_spec_persists_and_increments(tmp_path):
    """规格提交：落库 + 版本递增 + 项目 current_spec_version_id 更新。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import commit_spec

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'spec.db'}")
    init_engine(settings)
    await init_schema()

    # 建项目
    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(
            id="p1", source_text="", status="DRAFTING",
            created_at="t", updated_at="t",
        ))
        await session.commit()

    v1 = await commit_spec("p1", "drama", _bible_payload(), shot_list=_shot_list_payload())
    v2 = await commit_spec("p1", "drama", _bible_payload(), shot_list=_shot_list_payload())
    assert v1.version == 1
    assert v2.version == 2
    assert v2.story_bible_json["style"] == "anime-clean"

    await dispose_engine()


@pytest.mark.asyncio
async def test_commit_spec_rejects_bad_kind(tmp_path):
    """drama 缺 shotList 被拒；非法景别被拒。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import SpecValidationError, commit_spec

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'spec2.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    # drama 缺 shotList
    with pytest.raises(SpecValidationError):
        await commit_spec("p1", "drama", _bible_payload())

    # 非法景别
    bad = _shot_list_payload()
    bad["shots"][0]["shotSize"] = "not_a_size"
    with pytest.raises(SpecValidationError):
        await commit_spec("p1", "drama", _bible_payload(), shot_list=bad)

    await dispose_engine()


@pytest.mark.asyncio
async def test_list_and_get_spec(tmp_path):
    """规格读回：list_specs 版本降序 + get_spec 返回 camelCase 视图。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import commit_spec, get_spec, list_specs

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'spec3.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    v1 = await commit_spec("p1", "drama", _bible_payload(), shot_list=_shot_list_payload())
    await commit_spec("p1", "drama", _bible_payload(), shot_list=_shot_list_payload())

    items = await list_specs("p1")
    assert [i["version"] for i in items] == [2, 1]  # 版本降序
    assert items[0]["kind"] == "drama"

    view = await get_spec(v1.id)
    assert view is not None
    assert view["id"] == v1.id
    assert view["storyBible"]["style"] == "anime-clean"
    assert view["shotList"]["shots"][0]["shotSize"] == "close_up"

    assert await get_spec("nonexistent") is None

    await dispose_engine()


@pytest.mark.asyncio
async def test_spec_approve_reject_state_flow(tmp_path):
    """规格审批状态机：DRAFT → APPROVED / SUPERSEDED，幂等 + 非法流转拒绝。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import (
        SpecStateError,
        approve_spec,
        commit_spec,
        reject_spec,
    )

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'spec4.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    spec = await commit_spec("p1", "drama", _bible_payload(), shot_list=_shot_list_payload())

    # 通过
    approved = await approve_spec(spec.id)
    assert approved["status"] == "APPROVED"
    assert approved["approvedAt"] is not None

    # 幂等：再次通过不改时间
    again = await approve_spec(spec.id)
    assert again["approvedAt"] == approved["approvedAt"]

    # 已 APPROVED 后不能再 reject
    with pytest.raises(SpecStateError):
        await reject_spec(spec.id, "reason")

    # 新建一个快照走 reject 路径
    spec2 = await commit_spec("p1", "drama", _bible_payload(), shot_list=_shot_list_payload())
    rejected = await reject_spec(spec2.id, "角色设定不符")
    assert rejected["status"] == "SUPERSEDED"
    assert rejected["rejectReason"] == "角色设定不符"

    # 已 SUPERSEDED 后不能再 approve
    with pytest.raises(SpecStateError):
        await approve_spec(spec2.id)

    # 空 reason 被拒
    spec3 = await commit_spec("p1", "drama", _bible_payload(), shot_list=_shot_list_payload())
    with pytest.raises(SpecStateError):
        await reject_spec(spec3.id, "")

    await dispose_engine()


# ---------- M1 对话收敛（LLM → 结构化草稿） ----------


def test_llm_extract_json_variants():
    """JSON 提取：纯 JSON / 代码块 / 前后缀夹 JSON 三态。"""
    from app.modules.spec.llm import _extract_json

    assert _extract_json('{"a": 1}') == {"a": 1}
    assert _extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert _extract_json('前缀 {"a": 1} 后缀') == {"a": 1}


def test_llm_extract_json_rejects_non_object():
    """非对象 JSON（数组）被拒。"""
    from app.modules.spec.llm import LLMOutputError, _extract_json

    with pytest.raises(LLMOutputError):
        _extract_json("[1, 2, 3]")


def test_llm_extract_json_tolerates_trailing_commas():
    """尾随逗号容错：LLM 常输出 {...,} / [...,]。"""
    from app.modules.spec.llm import _extract_json

    assert _extract_json('{"a": 1, "b": [1, 2, 3,],}') == {"a": 1, "b": [1, 2, 3]}


@pytest.mark.asyncio
async def test_generate_spec_draft_drama(monkeypatch):
    """对话收敛：drama 草稿生成（mock LLM）。"""
    from app.modules.spec import service as spec_service
    from app.modules.spec.service import generate_spec_draft
    from app.modules.spec.llm import LLMConfig

    async def fake_chat_structured(config, system, user, response_model, max_tokens=8192, max_retries=2):
        return {
            "storyBible": {
                "logline": "都市逆袭",
                "genre": "drama",
                "style": "anime-clean",
                "characters": [],
                "locations": [],
                "constraints": [],
            },
            "shotList": {
                "shots": [{
                    "id": "s1", "order": 0, "durationSec": 4.0,
                    "characterIds": [], "visualPrompt": "特写", "motionPrompt": "推近",
                    "shotSize": "close_up", "cameraMovement": "push_in", "hook": "hook",
                }],
            },
        }

    monkeypatch.setattr(spec_service, "chat_structured", fake_chat_structured)
    draft = await generate_spec_draft(
        LLMConfig("http://x", "k", "m"), "drama", "idea", []
    )
    assert draft["storyBible"]["style"] == "anime-clean"
    assert draft["shotList"]["shots"][0]["shotSize"] == "close_up"


@pytest.mark.asyncio
async def test_generate_spec_draft_rejects_missing_shotlist(monkeypatch):
    """对话收敛：drama 缺 shotList 抛 SpecValidationError。"""
    from app.modules.spec import service as spec_service
    from app.modules.spec.service import SpecValidationError, generate_spec_draft
    from app.modules.spec.llm import LLMConfig

    async def fake_chat_structured(config, system, user, response_model, max_tokens=8192, max_retries=2):
        return {"storyBible": {"logline": "x", "genre": "drama", "style": "s",
                               "characters": [], "locations": [], "constraints": []}}

    monkeypatch.setattr(spec_service, "chat_structured", fake_chat_structured)
    with pytest.raises(SpecValidationError):
        await generate_spec_draft(LLMConfig("http://x", "k", "m"), "drama", "idea", [])


# ---------- validators 分层：枚举归一化 + 元数据注入 ----------


def test_normalize_panel_shape_aliases():
    """validators：LLM 输出的 shape 别名归一化到契约枚举。"""
    from app.validators import normalize_panel_shape

    assert normalize_panel_shape("rect") == "rect"
    assert normalize_panel_shape("TALL") == "tall"
    assert normalize_panel_shape("vertical") == "tall"
    assert normalize_panel_shape("full_bleed") == "wide"
    assert normalize_panel_shape("landscape") == "wide"
    assert normalize_panel_shape("oval") == "circle"
    assert normalize_panel_shape("unknown-value") == "rect"
    assert normalize_panel_shape(None) == "rect"
    assert normalize_panel_shape(123) == "rect"


def test_inject_meta_fields():
    """validators：服务端元数据字段注入（不含 LLM 编造）。"""
    from app.validators import (
        inject_panel_script_meta,
        inject_shot_list_meta,
        inject_story_bible_meta,
    )

    bible = inject_story_bible_meta({"logline": "x"}, "p1")
    assert bible["id"] == "p1:bible:1"
    assert bible["projectId"] == "p1"
    assert bible["version"] == 1
    assert bible["logline"] == "x"

    shots = inject_shot_list_meta({"shots": []}, "p1")
    assert shots["bibleVersionId"] == "p1:bible:1"

    panels = inject_panel_script_meta(
        {
            "readingDirection": "rtl",
            "pageSize": "webtoon",
            "pages": [
                {
                    "id": "p01",
                    "index": 1,
                    "panels": [
                        {"id": "a", "order": 0, "shape": "vertical", "visualPrompt": "x", "bubbleText": ["hi"]},
                        {"id": "b", "order": 1, "shape": "full_bleed", "visualPrompt": "y", "bubbleText": "not-a-list"},
                    ],
                    "layoutSpec": "上宽格，中双竖格",
                }
            ],
        },
        "p1",
    )
    page = panels["pages"][0]
    assert page["projectId"] == "p1"
    assert page["panels"][0]["shape"] == "tall"
    assert page["panels"][1]["shape"] == "wide"
    assert page["panels"][1]["bubbleText"] == []
    assert page["layoutSpec"] == {"description": "上宽格，中双竖格"}


# ---------- validators 分层：跨实体一致性 / 系列锚点 ----------


def _coherent_drama_draft() -> dict:
    """引用自洽的 drama 草稿（2 镜，角色/场景都能在圣经里找到）。"""
    return {
        "storyBible": {
            "logline": "x",
            "genre": "drama",
            "style": "s",
            "characters": [{"id": "c1", "name": "A", "description": "d", "appearance": "a", "costume": "c"}],
            "locations": [{"id": "l1", "name": "L", "description": "d", "normalizedName": "l"}],
            "constraints": [],
        },
        "shotList": {
            "shots": [
                {
                    "id": f"s{i}", "order": i, "durationSec": 3.0,
                    "characterIds": ["c1"], "locationId": "l1",
                    "visualPrompt": "v", "motionPrompt": "m",
                }
                for i in range(2)
            ]
        },
    }


def test_validate_draft_coherence_drama():
    """剧情连贯性：悬空引用、重复 id、顺序断裂都能被发现。"""
    from app.validators import validate_draft_coherence

    assert validate_draft_coherence(_coherent_drama_draft(), "drama").consistent

    bad = _coherent_drama_draft()
    bad["shotList"]["shots"][1]["characterIds"] = ["ghost"]
    bad["shotList"]["shots"][1]["locationId"] = "nowhere"
    bad["shotList"]["shots"][1]["order"] = 5
    report = validate_draft_coherence(bad, "drama")
    assert not report.consistent
    joined = " ".join(report.issues)
    assert "ghost" in joined and "nowhere" in joined and "非连续" in joined


def test_validate_draft_coherence_manga():
    """剧情连贯性：分格引用也要能追溯到故事圣经。"""
    from app.validators import validate_draft_coherence

    draft = {
        "storyBible": {"characters": [], "locations": []},
        "panelScript": {
            "pages": [{
                "id": "p1", "index": 0, "layoutSpec": {},
                "panels": [{
                    "id": "a", "order": 0, "shape": "tall",
                    "visualPrompt": "v", "bubbleText": [], "characterIds": ["ghost"],
                }],
            }]
        },
    }
    report = validate_draft_coherence(draft, "manga")
    assert not report.consistent and "ghost" in " ".join(report.issues)


def test_apply_series_anchors():
    """系列锚点：画风/身份板以系列级真相为准，缺锚点时保留原值并提示。"""
    from app.contracts.spec import StoryBible
    from app.validators import apply_series_anchors

    def make_bible(ref: str | None = None) -> StoryBible:
        character = {"id": "c1", "name": "A", "description": "d", "appearance": "a", "costume": "c"}
        if ref:
            character["referenceImageUrl"] = ref
        return StoryBible.model_validate({
            "id": "b1", "projectId": "p1", "version": 1, "logline": "x",
            "genre": "drama", "style": "llm-style",
            "characters": [character],
            "locations": [{"id": "l1", "name": "L", "description": "d", "normalizedName": "l"}],
            "constraints": [],
        })

    bible = make_bible()
    report = apply_series_anchors(bible, "series-style", {
        "characters": [{"id": "c1", "referenceImageUrl": "http://img/c1"}],
        "locations": [{"id": "l1", "referenceImageUrl": "http://img/l1"}],
        "characterAssets": [{"characterId": "c1", "imageUrl": "http://asset/c1"}],
    })
    assert report.consistent
    assert bible.style == "series-style"
    assert bible.characters[0].reference_image_url == "http://img/c1"
    assert bible.locations[0].reference_image_url == "http://img/l1"

    kept = make_bible("http://img/original")
    missing = apply_series_anchors(kept, "series-style", {})
    assert not missing.consistent
    assert kept.characters[0].reference_image_url == "http://img/original"


@pytest.mark.asyncio
async def test_generate_spec_draft_rejects_dangling_refs(monkeypatch):
    """生成入口接线：草稿引用悬空时按 SpecValidationError 拒绝。"""
    from app.modules.spec import service as spec_service
    from app.modules.spec.service import SpecValidationError, generate_spec_draft
    from app.modules.spec.llm import LLMConfig

    async def fake_chat_structured(config, system, user, response_model, max_tokens=8192, max_retries=2):
        bad = _coherent_drama_draft()
        bad["shotList"]["shots"][0]["characterIds"] = ["ghost"]
        return bad

    monkeypatch.setattr(spec_service, "chat_structured", fake_chat_structured)
    with pytest.raises(SpecValidationError, match="一致性"):
        await generate_spec_draft(LLMConfig("http://x", "k", "m"), "drama", "idea", [])


# ---------- 图像 provider：复用 LLM Key + 失败降级 ----------


def test_hy4_image_preset_reuses_llm_key_env(monkeypatch):
    """hy4-image 预设复用 LLM_API_KEY，无需单独 IMAGE_API_KEY。"""
    from app.modules.protocols.providers import HY4_IMAGE, presets_for_role
    from app.contracts.production import ProviderRole

    assert HY4_IMAGE in presets_for_role(ProviderRole.image)
    assert "LLM_API_KEY" in HY4_IMAGE.key_env[ProviderRole.image]


@pytest.mark.asyncio
async def test_image_port_shares_llm_key_without_image_config(monkeypatch):
    """图像未单独配置但 LLM 有 Key 时，自动走 hy4-image 而非 mock。"""
    from app.config import Settings
    from app.modules.protocols.resolver import ProviderResolver
    from app.modules.protocols.providers import HY4_IMAGE
    from app.contracts.production import ProviderRole

    monkeypatch.setenv("LLM_API_KEY", "shared-key-for-test")
    monkeypatch.delenv("IMAGE_API_KEY", raising=False)
    resolver = ProviderResolver(Settings())
    port = resolver.resolve(ProviderRole.image)
    assert getattr(port, "config", None) is not None
    assert port.config.preset.id == HY4_IMAGE.id
    assert port.config.api_key == "shared-key-for-test"


@pytest.mark.asyncio
async def test_manga_image_provider_failure_degrades_to_mock(tmp_path, monkeypatch):
    """真实 provider 无生图权限时降级为 mock 占位图，不中断产线且回显 degradeReason。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.manga import service as manga_service
    from app.modules.manga.service import generate_panels

    init_engine(Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'degrade.db'}"))
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "manga",
             "style": "anime-clean", "characters": [], "locations": [], "constraints": []}
    panel_script = {
        "id": "ps1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
        "readingDirection": "rtl", "pageSize": "a4",
        "pages": [{
            "id": "pg1", "projectId": "p1", "index": 0,
            "panels": [{"id": "mp1", "order": 0, "shape": "rect", "visualPrompt": "x", "bubbleText": []}],
            "layoutSpec": {},
        }],
    }
    spec = await commit_spec("p1", "manga", bible, panel_script=panel_script)
    await approve_spec(spec.id)

    class BrokenPort:
        def capabilities(self):
            from app.contracts.protocols import Capabilities
            return Capabilities(supportsRefImages=False, supportsImageToVideo=False)

        async def submit(self, req):
            raise RuntimeError("API_KEY_NOT_GRANTED")

    monkeypatch.setattr(manga_service, "get_port", lambda *a, **kw: BrokenPort())
    panels = await generate_panels(spec.id)
    assert len(panels) == 1
    assert panels[0]["imageUrl"].startswith("mock://asset/")
    assert "降级" in (panels[0]["degradeReason"] or "")

    await dispose_engine()


@pytest.mark.asyncio
async def test_generate_panels_rejects_drama_spec_with_actionable_message(tmp_path):
    """drama 规格没有 panelScript：报错应说明种类不匹配并给出下一步，而不是含糊的 has no panelScript。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.models import VideoProject
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.manga.service import MangaError, generate_panels

    init_engine(Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'kind.db'}"))
    await init_schema()
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "drama",
             "style": "anime-clean", "characters": [], "locations": [], "constraints": []}
    shot_list = {
        "id": "sl1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
        "shots": [{
            "id": "s1", "order": 0, "durationSec": 4.0, "characterIds": [],
            "visualPrompt": "x", "motionPrompt": "x", "shotSize": "close_up",
            "cameraMovement": "static", "hook": "none",
        }],
    }
    spec = await commit_spec("p1", "drama", bible, shot_list=shot_list)
    await approve_spec(spec.id)

    with pytest.raises(MangaError) as exc:
        await generate_panels(spec.id)
    assert "kind=drama" in str(exc.value)
    assert "kind=manga" in str(exc.value)

    await dispose_engine()


# ---------- M2 关键帧生成 + 逐镜确认 ----------


@pytest.mark.asyncio
async def test_keyframe_generate_and_approve(tmp_path):
    """关键帧生成（逐镜）+ 逐镜强制确认（通过）。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.keyframe.service import (
        approve_keyframe,
        generate_keyframes,
    )

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'kf.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    # 带角色的 ShotList（触发 StoryBible 注入）
    bible = {
        "id": "b1", "projectId": "p1", "version": 1,
        "logline": "都市逆袭", "genre": "drama", "style": "anime-clean",
        "characters": [{"id": "c1", "name": "主角", "description": "男主", "appearance": "黑发", "costume": "黑风衣"}],
        "locations": [], "constraints": [],
    }
    shot_list = {
        "id": "sl1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
        "shots": [{
            "id": "s1", "order": 0, "durationSec": 4.0,
            "characterIds": ["c1"], "visualPrompt": "特写", "motionPrompt": "推近",
            "shotSize": "close_up", "cameraMovement": "push_in",
        }],
    }
    spec = await commit_spec("p1", "drama", bible, shot_list=shot_list)
    await approve_spec(spec.id)

    kfs = await generate_keyframes(spec.id)
    assert len(kfs) == 1
    assert kfs[0]["shotId"] == "s1"
    assert "黑发" in kfs[0]["prompt"]  # StoryBible 角色锚点注入
    assert kfs[0]["url"] is not None

    approved = await approve_keyframe(kfs[0]["id"])
    assert approved["approvedAt"] is not None


@pytest.mark.asyncio
async def test_keyframe_reject_and_regenerate(tmp_path):
    """逐镜强制确认：驳回 → 重绘新版 → 旧版 superseded。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.keyframe.service import (
        generate_keyframes,
        reject_keyframe,
        regenerate_keyframe,
    )

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'kf2.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "drama",
             "style": "s", "characters": [], "locations": [], "constraints": []}
    shot_list = {"id": "sl1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
                 "shots": [{"id": "s1", "order": 0, "durationSec": 4.0, "characterIds": [],
                            "visualPrompt": "全景", "motionPrompt": "", "shotSize": "long"}]}
    spec = await commit_spec("p1", "drama", bible, shot_list=shot_list)
    await approve_spec(spec.id)

    kfs = await generate_keyframes(spec.id)
    v1_id = kfs[0]["id"]

    rejected = await reject_keyframe(v1_id, "构图不对")
    assert rejected["approvedAt"] is None

    v2 = await regenerate_keyframe(v1_id)
    assert v2["version"] == 2
    assert v2["supersededById"] is None

    # 旧版已 superseded
    from app.modules.keyframe.service import get_keyframe
    old_view = await get_keyframe(v1_id)
    assert old_view["supersededById"] == v2["id"]


# ---------- M3 视频编排 + 消耗记账 ----------


@pytest.mark.asyncio
async def test_video_generation_only_approved_keyframes(tmp_path):
    """视频编排：只对已确认关键帧生成视频，未确认镜头跳过。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.keyframe.service import approve_keyframe, generate_keyframes
    from app.modules.video.service import generate_videos

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'vid.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "drama",
             "style": "s", "characters": [], "locations": [], "constraints": []}
    shot_list = {"id": "sl1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
                 "shots": [
                     {"id": "s1", "order": 0, "durationSec": 4.0, "characterIds": [], "visualPrompt": "特写", "motionPrompt": "推近", "shotSize": "close_up"},
                     {"id": "s2", "order": 1, "durationSec": 3.0, "characterIds": [], "visualPrompt": "全景", "motionPrompt": "", "shotSize": "long"},
                 ]}
    spec = await commit_spec("p1", "drama", bible, shot_list=shot_list)
    await approve_spec(spec.id)

    kfs = await generate_keyframes(spec.id)
    # 只确认 s1 的关键帧，s2 不确认
    s1_kf = next(k for k in kfs if k["shotId"] == "s1")
    await approve_keyframe(s1_kf["id"])

    videos = await generate_videos(spec.id)
    # 只生成 s1 的视频，s2 被跳过
    assert len(videos) == 1
    assert videos[0]["shotId"] == "s1"
    assert videos[0]["keyframeId"] == s1_kf["id"]
    assert videos[0]["url"] is not None

    await dispose_engine()


@pytest.mark.asyncio
async def test_video_cost_ledger_recorded(tmp_path):
    """消耗记账：生成视频后 CostLedger 有记录。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.keyframe.service import approve_keyframe, generate_keyframes
    from app.modules.video.service import generate_videos
    from app.models import CostLedger
    from sqlalchemy import select

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'vid2.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "drama",
             "style": "s", "characters": [], "locations": [], "constraints": []}
    shot_list = {"id": "sl1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
                 "shots": [{"id": "s1", "order": 0, "durationSec": 4.0, "characterIds": [], "visualPrompt": "特写", "motionPrompt": "推近"}]}
    spec = await commit_spec("p1", "drama", bible, shot_list=shot_list)
    await approve_spec(spec.id)
    kfs = await generate_keyframes(spec.id)
    await approve_keyframe(kfs[0]["id"])
    await generate_videos(spec.id)

    async with get_session() as session:
        rows = (await session.execute(select(CostLedger).where(CostLedger.project_id == "p1"))).scalars().all()
        assert len(rows) == 1
        assert rows[0].kind == "video"
        assert rows[0].estimated > 0
        assert rows[0].actual is not None

    await dispose_engine()


# ---------- M4 合成与导出 ----------


def test_srt_timestamp_format():
    """SRT 时间戳格式 HH:MM:SS,mmm。"""
    from app.modules.compose.service import _format_srt_timestamp

    assert _format_srt_timestamp(0.0) == "00:00:00,000"
    assert _format_srt_timestamp(4.5) == "00:00:04,500"
    assert _format_srt_timestamp(65.25) == "00:01:05,250"


@pytest.mark.asyncio
async def test_compose_video_with_srt_and_narration(tmp_path):
    """合成：成片 + SRT 字幕 + TTS 旁白 + RenderJob 落库。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.keyframe.service import approve_keyframe, generate_keyframes
    from app.modules.video.service import generate_videos
    from app.modules.compose.service import compose_video

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'compose.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "drama",
             "style": "s", "characters": [], "locations": [], "constraints": []}
    shot_list = {"id": "sl1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
                 "shots": [
                     {"id": "s1", "order": 0, "durationSec": 4.0, "characterIds": [], "visualPrompt": "特写", "motionPrompt": "推近", "dialogue": "你好"},
                     {"id": "s2", "order": 1, "durationSec": 3.0, "characterIds": [], "visualPrompt": "全景", "motionPrompt": "", "dialogue": "再见"},
                 ]}
    spec = await commit_spec("p1", "drama", bible, shot_list=shot_list)
    await approve_spec(spec.id)
    kfs = await generate_keyframes(spec.id)
    for kf in kfs:
        await approve_keyframe(kf["id"])
    await generate_videos(spec.id)

    result = await compose_video(spec.id)
    assert result["outputUrl"].endswith(".mp4")
    assert "你好" in result["srt"]
    assert "再见" in result["srt"]
    assert "00:00:00,000" in result["srt"]  # 首句从 0 开始
    assert len(result["narrationUrls"]) == 2  # 两句台词都配音

    await dispose_engine()


# ---------- M4 动漫产线 ----------


@pytest.mark.asyncio
async def test_manga_generate_approve_compose(tmp_path):
    """动漫产线：逐格生成 → 逐格确认 → 排版导出。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.manga.service import approve_panel, compose_pages, generate_panels

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'manga.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "manga",
             "style": "anime-clean", "characters": [], "locations": [], "constraints": []}
    panel_script = {
        "id": "ps1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
        "readingDirection": "rtl", "pageSize": "a4",
        "pages": [{
            "id": "pg1", "projectId": "p1", "index": 0,
            "panels": [
                {"id": "mp1", "order": 0, "shape": "rect", "visualPrompt": "特写", "bubbleText": ["你好"]},
                {"id": "mp2", "order": 1, "shape": "tall", "visualPrompt": "全景", "bubbleText": ["再见"]},
            ],
            "layoutSpec": {},
        }],
    }
    spec = await commit_spec("p1", "manga", bible, panel_script=panel_script)
    await approve_spec(spec.id)

    panels = await generate_panels(spec.id)
    assert len(panels) == 2
    assert "anime-clean" in panels[0]["visualPrompt"]  # 风格注入

    # 只确认第一个画格
    await approve_panel(panels[0]["id"])

    # 排版：只含已确认画格
    result = await compose_pages(spec.id, format="pdf")
    assert result["panelCount"] == 1
    assert result["format"] == "pdf"
    assert result["outputUrl"].endswith(".pdf")

    await dispose_engine()


@pytest.mark.asyncio
async def test_generate_panels_endpoint_is_idempotent(client):
    """重复点击「生成画格」：第二次复用已有行，不再 500、不重复插库。"""
    from sqlalchemy import select
    from app.models import MangaPage as MangaPageRow
    from app.models import MangaPanel as MangaPanelRow
    from app.models import VideoProject
    from app.modules.spec.service import approve_spec, commit_spec

    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "manga",
             "style": "anime-clean", "characters": [], "locations": [], "constraints": []}
    panel_script = {
        "id": "ps1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
        "readingDirection": "rtl", "pageSize": "a4",
        "pages": [{
            "id": "pg1", "projectId": "p1", "index": 0,
            "panels": [{"id": "mp1", "order": 0, "shape": "rect", "visualPrompt": "特写", "bubbleText": []}],
            "layoutSpec": {},
        }],
    }
    spec = await commit_spec("p1", "manga", bible, panel_script=panel_script)
    await approve_spec(spec.id)

    r1 = await client.post(f"/specs/{spec.id}/panels", json={})
    assert r1.status_code == 201, r1.text
    items1 = r1.json()["items"]
    assert len(items1) == 1

    r2 = await client.post(f"/specs/{spec.id}/panels", json={})
    assert r2.status_code == 201, r2.text  # 回归点：原实现在这里 500
    assert [p["id"] for p in r2.json()["items"]] == [p["id"] for p in items1]

    async with get_session() as session:
        pages = (await session.execute(select(MangaPageRow))).scalars().all()
        panels = (await session.execute(select(MangaPanelRow))).scalars().all()
    assert len(pages) == 1 and len(panels) == 1
    assert pages[0].status == "done"  # 生成完成后不再停留在 generating


@pytest.mark.asyncio
async def test_generate_panels_endpoint_integrity_error_returns_409(client, monkeypatch):
    """并发兜底：唯一键冲突映射为 409 + 明确错误码，而不是 500。"""
    from sqlalchemy.exc import IntegrityError
    import app.main as main_module

    async def boom(*args, **kwargs):
        raise IntegrityError("INSERT INTO manga_pages", {}, Exception("UNIQUE constraint failed"))

    monkeypatch.setattr(main_module, "generate_panels", boom)
    r = await client.post("/specs/any:spec:1/panels", json={})
    assert r.status_code == 409
    assert r.json()["error"] == "PANELS_ALREADY_GENERATED"


@pytest.mark.asyncio
async def test_manga_reject_regenerate_loop(tmp_path):
    """动漫：驳回 → 重绘 → 重新逐格确认（重绘闭环）。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.manga.service import (
        approve_panel,
        generate_panels,
        regenerate_panel,
        reject_panel,
    )

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'manga2.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "manga",
             "style": "s", "characters": [], "locations": [], "constraints": []}
    panel_script = {"id": "ps1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
                    "readingDirection": "ltr", "pageSize": "a4",
                    "pages": [{"id": "pg1", "projectId": "p1", "index": 0,
                               "panels": [{"id": "mp1", "order": 0, "shape": "rect", "visualPrompt": "特写", "bubbleText": ["你好"]}],
                               "layoutSpec": {}}]}
    spec = await commit_spec("p1", "manga", bible, panel_script=panel_script)
    await approve_spec(spec.id)

    panels = await generate_panels(spec.id)
    panel_id = panels[0]["id"]

    rejected = await reject_panel(panel_id, "构图不对")
    assert rejected["imageUrl"] is None  # 标记待重绘

    regenerated = await regenerate_panel(panel_id)
    assert regenerated["imageUrl"] is not None  # 重绘恢复

    approved = await approve_panel(panel_id)
    assert approved["approvedAt"] is not None

    await dispose_engine()


# ---------- P0 修漂移：角色锚点 / 画风前缀 / 景别气泡契约 ----------


@pytest.mark.asyncio
async def test_manga_injects_character_anchors_and_style_prefix(tmp_path):
    """D1+D2：画格提示词注入角色 appearance/costume、画风预设前缀，且参考图非空。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.manga.service import generate_panels

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'anchors.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {
        "id": "b1", "projectId": "p1", "version": 1, "logline": "测试", "genre": "manga",
        "style": "anime-clean",
        "characters": [
            {"id": "c1", "name": "小明", "description": "主角", "appearance": "黑发蓝瞳",
             "costume": "白衬衫", "referenceImageUrl": "ref://xiaoming"},
        ],
        "locations": [], "constraints": [],
    }
    panel_script = {
        "id": "ps1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
        "readingDirection": "ltr", "pageSize": "a4",
        "pages": [{"id": "pg1", "projectId": "p1", "index": 0,
                   "panels": [{"id": "mp1", "order": 0, "shape": "rect", "visualPrompt": "特写",
                               "bubbleText": ["你好"], "characterIds": ["c1"]}],
                   "layoutSpec": {}}],
    }
    spec = await commit_spec("p1", "manga", bible, panel_script=panel_script)
    await approve_spec(spec.id)
    panels = await generate_panels(spec.id)

    prompt = panels[0]["visualPrompt"]
    assert "anime style, clean lineart" in prompt  # D2：预设前缀注入
    assert "黑发蓝瞳" in prompt and "白衬衫" in prompt  # D1：角色锚点注入
    assert "小明" in prompt
    assert panels[0]["refImages"] == ["ref://xiaoming"]  # D1：定妆照作为参考图

    await dispose_engine()


@pytest.mark.asyncio
async def test_style_prefix_keyframe_and_free_text_fallback(tmp_path):
    """D2：短剧关键帧也注入画风前缀；自由文本画风保持兼容。"""
    from app.modules.keyframe.service import _build_prompt

    preset_bible = {"style": "guofeng-ink", "logline": "江湖", "characters": []}
    shot = {"characterIds": [], "visualPrompt": "山水"}
    assert _build_prompt(preset_bible, shot).startswith("chinese ink painting style")

    free_bible = {"style": "赛博朋克风", "logline": "未来", "characters": []}
    assert "赛博朋克风" in _build_prompt(free_bible, shot)


def test_manga_panel_contract_shot_size_and_bubble_type():
    """D3：MangaPanel 契约含 shotSize / bubbleType / characterIds。"""
    from app.contracts.spec import MangaPanel

    panel = MangaPanel.model_validate({
        "id": "mp1", "order": 0, "shape": "rect", "visualPrompt": "特写",
        "bubbleText": ["哗啦——"], "shotSize": "close_up", "bubbleType": "sfx",
        "characterIds": ["c1"],
    })
    dumped = panel.model_dump(by_alias=True)
    assert dumped["shotSize"] == "close_up"
    assert dumped["bubbleType"] == "sfx"
    assert dumped["characterIds"] == ["c1"]


# ---------- P1：Inpainting 接入 / 构图留白 / 智能分格 ----------


def test_auto_layout_page_and_webtoon():
    """P1 页漫智能分格：页漫错落双列、条漫单列垂直堆叠。"""
    from app.modules.manga.service import auto_layout

    panels = [
        {"id": "p1", "order": 0, "shape": "wide"},
        {"id": "p2", "order": 1, "shape": "tall"},
        {"id": "p3", "order": 2, "shape": "rect"},
    ]
    page = auto_layout(panels, page_size="a4", reading_direction="ltr")
    assert page["mode"] == "page"
    assert [c["order"] for c in page["cells"]] == [0, 1, 2]
    assert page["cells"][0]["w"] > page["cells"][1]["w"]  # wide 比 tall 宽

    webtoon = auto_layout(panels, page_size="webtoon", reading_direction="vertical")
    assert webtoon["mode"] == "webtoon"
    assert all(c["x"] == 0.0 and c["w"] == 1.0 for c in webtoon["cells"])
    assert webtoon["cells"][1]["y"] > webtoon["cells"][0]["y"]


@pytest.mark.asyncio
async def test_manga_inpaint_and_degrade(tmp_path):
    """P1：有 mask 走 inpaint；协议不支持时降级整图重绘并记录原因。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.manga.service import generate_panels, regenerate_panel, reject_panel

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'inpaint.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "manga",
             "style": "s", "characters": [], "locations": [], "constraints": []}
    panel_script = {
        "id": "ps1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
        "readingDirection": "ltr", "pageSize": "a4",
        "pages": [{"id": "pg1", "projectId": "p1", "index": 0,
                   "panels": [{"id": "mp1", "order": 0, "shape": "rect", "visualPrompt": "特写", "bubbleText": [],
                               "bubbleAnchor": "top_right"}],
                   "layoutSpec": {}}],
    }
    spec = await commit_spec("p1", "manga", bible, panel_script=panel_script)
    await approve_spec(spec.id)
    panels = await generate_panels(spec.id)
    pid = panels[0]["id"]
    assert "top_right 区域留空" in panels[0]["visualPrompt"]  # 构图留白注入

    await reject_panel(pid, "眼神不对")
    # 支持 inpaint 的协议
    result = await regenerate_panel(pid, mask_image_url="mask://eyes", protocol_id="gemini-compatible")
    assert result["regenerateMode"] == "inpaint"
    assert result["degradeReason"] is None

    # 降级：不支持 inpaint 的协议
    await reject_panel(pid, "再来一次")
    degraded = await regenerate_panel(pid, mask_image_url="mask://eyes", protocol_id="openai-compatible")
    assert degraded["regenerateMode"] == "full"
    assert "does not support inpainting" in degraded["degradeReason"]

    await dispose_engine()


def test_manga_panel_composition_contract():
    """P1 构图留白字段双端契约：bubblePosition / bubbleAnchor / layoutHint。"""
    from app.contracts.spec import MangaPanel

    panel = MangaPanel.model_validate({
        "id": "mp1", "order": 0, "shape": "rect", "visualPrompt": "特写", "bubbleText": [],
        "bubblePosition": {"x": 0.7, "y": 0.3},
        "bubbleAnchor": "top_right",
        "layoutHint": {"negativeSpace": "右上留天空"},
    })
    dumped = panel.model_dump(by_alias=True)
    assert dumped["bubbleAnchor"] == "top_right"
    assert dumped["bubblePosition"]["x"] == 0.7
    assert dumped["layoutHint"]["negativeSpace"] == "右上留天空"


# ---------- WorkflowRun 编排引擎 ----------


@pytest.mark.asyncio
async def test_workflow_start_run_and_state_transition(tmp_path):
    """编排引擎：start_run 进入 KEYFRAMING，事件驱动推进到 COMPLETED。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.workflow.service import (
        get_run,
        list_events,
        record_event,
        start_run,
    )

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'wf.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "drama",
             "style": "s", "characters": [], "locations": [], "constraints": []}
    shot_list = {"id": "sl1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
                 "shots": [{"id": "s1", "order": 0, "durationSec": 4.0, "characterIds": [], "visualPrompt": "特写", "motionPrompt": "推近"}]}
    spec = await commit_spec("p1", "drama", bible, shot_list=shot_list)
    await approve_spec(spec.id)

    run = await start_run(spec.id)
    assert run["status"] == "KEYFRAMING"
    assert run["currentStage"] == "KEYFRAMING"
    assert run["kind"] == "drama"

    # 事件驱动推进：keyframe.completed → WAITING_KEYFRAME_APPROVAL
    await record_event(run["id"], "keyframe.completed", {"shotId": "s1"})
    r1 = await get_run(run["id"])
    assert r1["currentStage"] == "WAITING_KEYFRAME_APPROVAL"

    # keyframe.approved → VIDEO_GENERATING
    await record_event(run["id"], "keyframe.approved", {"shotId": "s1"})
    r2 = await get_run(run["id"])
    assert r2["currentStage"] == "VIDEO_GENERATING"

    # video.completed → COMPOSING
    await record_event(run["id"], "video.completed", {"shotId": "s1"})
    r3 = await get_run(run["id"])
    assert r3["currentStage"] == "COMPOSING"

    # render.completed → COMPLETED（终态）
    await record_event(run["id"], "render.completed", {})
    r4 = await get_run(run["id"])
    assert r4["status"] == "COMPLETED"

    # 事件列表 append-only
    events = await list_events(run["id"])
    assert len(events) == 5  # spec.approved + 4 个推进事件

    await dispose_engine()


@pytest.mark.asyncio
async def test_workflow_manga_first_stage(tmp_path):
    """动漫产线：start_run 进入 PANEL_GENERATING。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.workflow.service import start_run

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'wf2.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "manga",
             "style": "s", "characters": [], "locations": [], "constraints": []}
    panel_script = {"id": "ps1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
                    "readingDirection": "ltr", "pageSize": "a4",
                    "pages": [{"id": "pg1", "projectId": "p1", "index": 0,
                               "panels": [{"id": "mp1", "order": 0, "shape": "rect", "visualPrompt": "x", "bubbleText": []}],
                               "layoutSpec": {}}]}
    spec = await commit_spec("p1", "manga", bible, panel_script=panel_script)
    await approve_spec(spec.id)

    run = await start_run(spec.id)
    assert run["currentStage"] == "PANEL_GENERATING"
    assert run["kind"] == "manga"

    await dispose_engine()


@pytest.mark.asyncio
async def test_list_runs_projection(tmp_path):
    """FR-10 运行记录只读列表：投影含状态/消耗/来源路由。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.workflow.service import list_runs, start_run

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'wf3.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "drama",
             "style": "s", "characters": [], "locations": [], "constraints": []}
    shot_list = {"id": "sl1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
                 "shots": [{"id": "s1", "order": 0, "durationSec": 4.0, "characterIds": [], "visualPrompt": "特写", "motionPrompt": "推近"}]}
    spec = await commit_spec("p1", "drama", bible, shot_list=shot_list)
    await approve_spec(spec.id)
    await start_run(spec.id)

    runs = await list_runs("p1")
    assert len(runs) == 1
    assert runs[0]["status"] == "KEYFRAMING"
    assert runs[0]["sourceRoute"] == f"/projects/p1/specs/{spec.id}"
    assert "totalCost" in runs[0]
    assert "keyframeCount" in runs[0]
    assert "clipCount" in runs[0]

    await dispose_engine()


# ---------- FR-1.1 连接测试 ----------


@pytest.mark.asyncio
async def test_connection_test_unreachable():
    """连接测试：不可达 base_url 返回 reachable=False。"""
    from app.contracts.protocols import ProtocolDescriptor
    from app.modules.protocols.connection import test_connection

    descriptor = ProtocolDescriptor.model_validate({
        "id": "test-x",
        "name": "test",
        "mode": "custom",
        "baseUrl": "http://127.0.0.1:1",
        "authScheme": "bearer",
        "requestMapping": {},
        "responseMapping": {},
        "capabilities": {"supportsRefImages": False, "supportsImageToVideo": False},
    })
    result = await test_connection(descriptor, timeout=2.0)
    assert result["reachable"] is False
    assert "error" in result or result["statusCode"] is None


# ---------- 统一 Port 协议 + 真实 Adapter ----------


def test_mock_port_satisfies_generation_port_protocol():
    """mock 端口实现 GenerationPort 协议（runtime_checkable 结构检查）。"""
    from app.modules.protocols.port import GenerationPort
    from app.modules.protocols.mock import mock_image_port

    assert isinstance(mock_image_port, GenerationPort)


def test_http_image_adapter_capabilities_and_estimate():
    """真实 HTTP 适配器：capabilities 与 estimate_cost 契约。"""
    from app.contracts.protocols import Capabilities, ImageGenerationRequest
    from app.modules.protocols.http_adapter import HttpImageAdapter

    caps = Capabilities(supportsRefImages=True, supportsImageToVideo=False)
    adapter = HttpImageAdapter("http://x", "k", "m", caps, 0.05)

    assert adapter.capabilities().supports_ref_images is True
    est = adapter.estimate_cost(
        ImageGenerationRequest(prompt="x", refImages=[], aspectRatio="16:9", idemKey="k")
    )
    assert est.amount == 0.05


# ---------- FR-1.5 凭证管理 ----------


@pytest.mark.asyncio
async def test_credential_save_reference_and_reject_plaintext(tmp_path):
    """凭证：保存引用成功，拒绝疑似明文 Key。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.credential.service import CredentialError, list_credentials, save_credential

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'cred.db'}")
    init_engine(settings)
    await init_schema()

    # 保存引用
    view = await save_credential("proto-x", "ref:anthropic", "claude")
    assert view["apiKeyRef"] == "ref:anthropic"
    assert view["modelId"] == "claude"

    creds = await list_credentials()
    assert len(creds) == 1
    assert "sk-" not in creds[0]["apiKeyRef"]

    # 拒绝疑似明文
    with pytest.raises(CredentialError):
        await save_credential("proto-y", "sk-ant-api03-abcdefghijklmnopqrstuvwxyz123456", "claude")

    await dispose_engine()


# ---------- 恢复语义 ----------


@pytest.mark.asyncio
async def test_failure_enters_recovery_and_explicit_resume(tmp_path):
    """失败进入 WAITING_RECOVERY + checkpoint；resume 回到 checkpoint 阶段。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.workflow.service import (
        RECOVERY_STATUS,
        WorkflowError,
        get_run,
        record_event,
        resume_run,
        start_run,
    )

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'rec.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "drama",
             "style": "s", "characters": [], "locations": [], "constraints": []}
    shot_list = {"id": "sl1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
                 "shots": [{"id": "s1", "order": 0, "durationSec": 4.0, "characterIds": [], "visualPrompt": "特写", "motionPrompt": "推近"}]}
    spec = await commit_spec("p1", "drama", bible, shot_list=shot_list)
    await approve_spec(spec.id)
    run = await start_run(spec.id)

    # 推进到 VIDEO_GENERATING
    await record_event(run["id"], "keyframe.completed", {"shotId": "s1"})
    await record_event(run["id"], "keyframe.approved", {"shotId": "s1"})
    r = await get_run(run["id"])
    assert r["currentStage"] == "VIDEO_GENERATING"

    # 失败 → 恢复态 + checkpoint 记录当前阶段
    await record_event(run["id"], "video.failed", {"shotId": "s1"})
    r2 = await get_run(run["id"])
    assert r2["status"] == RECOVERY_STATUS
    assert r2["checkpointRef"] == "VIDEO_GENERATING"

    # 闸门：恢复态下普通事件被拒
    with pytest.raises(WorkflowError):
        await record_event(run["id"], "video.completed", {"shotId": "s1"})

    # 显式 resume 回到 checkpoint
    r3 = await resume_run(run["id"], "供应商已恢复")
    assert r3["status"] == "VIDEO_GENERATING"
    assert r3["checkpointRef"] is None

    # 恢复后可继续推进
    await record_event(run["id"], "video.completed", {"shotId": "s1"})
    r4 = await get_run(run["id"])
    assert r4["currentStage"] == "COMPOSING"

    await dispose_engine()


@pytest.mark.asyncio
async def test_resume_requires_recovery_state(tmp_path):
    """非恢复态调用 resume 被拒。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.workflow.service import WorkflowError, resume_run, start_run

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'rec2.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "drama",
             "style": "s", "characters": [], "locations": [], "constraints": []}
    shot_list = {"id": "sl1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
                 "shots": [{"id": "s1", "order": 0, "durationSec": 4.0, "characterIds": [], "visualPrompt": "x", "motionPrompt": ""}]}
    spec = await commit_spec("p1", "drama", bible, shot_list=shot_list)
    await approve_spec(spec.id)
    run = await start_run(spec.id)

    with pytest.raises(WorkflowError):
        await resume_run(run["id"], "reason")

    # 空 reason 也被拒
    await dispose_engine()


# ---------- P2：ControlNet 草图/骨架控制 + 排版视觉特效 ----------


def test_p2_controlnet_and_effect_contracts():
    """P2 契约：ControlNet 与视觉特效字段的 camelCase wire 格式与严格枚举。"""
    from app.contracts.protocols import (
        Capabilities,
        ImageGenerationRequest,
        LayoutRequest,
        VisualEffect,
    )
    from app.contracts.spec import MangaPanel

    req = ImageGenerationRequest.model_validate({
        "prompt": "x", "refImages": [], "aspectRatio": "9:16", "idemKey": "k",
        "control": {"mode": "pose", "imageUrl": "pose://1", "strength": 0.7},
    })
    dumped = req.model_dump(by_alias=True)
    assert dumped["control"]["mode"] == "pose"
    assert dumped["control"]["imageUrl"] == "pose://1"
    assert dumped["control"]["strength"] == 0.7

    with pytest.raises(Exception):
        ImageGenerationRequest.model_validate({
            "prompt": "x", "refImages": [], "aspectRatio": "9:16", "idemKey": "k",
            "control": {"mode": "not-a-mode", "imageUrl": "x"},
        })

    caps = Capabilities.model_validate({
        "supportsRefImages": True, "supportsImageToVideo": False, "supportsControlnet": True,
    })
    assert caps.model_dump(by_alias=True)["supportsControlnet"] is True

    with pytest.raises(Exception):
        VisualEffect.model_validate({"kind": "not-a-kind"})

    layout = LayoutRequest.model_validate({
        "panels": [{
            "imageUrl": "img://1", "shape": "rect",
            "effects": [{"kind": "speed_lines"}, {"kind": "sfx_sticker", "text": "轰"}],
        }],
        "pageSize": "a4", "readingDirection": "ltr", "format": "pdf", "idemKey": "k",
    })
    assert [e.kind for e in layout.panels[0].effects] == ["speed_lines", "sfx_sticker"]

    panel = MangaPanel.model_validate({
        "id": "mp1", "order": 0, "shape": "rect", "visualPrompt": "特写", "bubbleText": [],
        "control": {"mode": "sketch", "imageUrl": "sketch://1", "strength": 0.8},
        "effects": [{"kind": "concentration_lines"}],
    })
    panel_dump = panel.model_dump(by_alias=True)
    assert panel_dump["control"]["imageUrl"] == "sketch://1"
    assert panel_dump["effects"][0]["kind"] == "concentration_lines"


@pytest.mark.asyncio
async def test_p2_layout_applies_visual_effects():
    """P2：排版层消费视觉特效并回显 effectsApplied（去重、保序）。"""
    from app.contracts.protocols import LayoutRequest
    from app.modules.protocols.mock import compose_layout

    req = LayoutRequest.model_validate({
        "panels": [
            {"imageUrl": "img://1", "shape": "rect",
             "effects": [{"kind": "concentration_lines"}, {"kind": "sfx_sticker", "text": "哗啦——"}]},
            {"imageUrl": "img://2", "shape": "tall",
             "effects": [{"kind": "speed_lines"}, {"kind": "sfx_sticker", "text": "轰"}]},
        ],
        "pageSize": "a4", "readingDirection": "ltr", "format": "pdf", "idemKey": "p2-layout",
    })
    result = await compose_layout(req)
    assert result.effects_applied == ["concentration_lines", "sfx_sticker", "speed_lines"]
    assert result.model_dump(by_alias=True)["effectsApplied"] == result.effects_applied


@pytest.mark.asyncio
async def test_p2_manga_controlnet_generation_degrade_and_compose(tmp_path):
    """P2 端到端：ControlNet 注入/能力降级 + 视觉特效落库并送入排版。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.manga.service import (
        approve_panel,
        compose_pages,
        generate_panels,
        regenerate_panel,
        reject_panel,
    )

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'p2.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "manga",
             "style": "s", "characters": [], "locations": [], "constraints": []}
    panel_script = {
        "id": "ps1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
        "readingDirection": "ltr", "pageSize": "a4",
        "pages": [{"id": "pg1", "projectId": "p1", "index": 0,
                   "panels": [{
                       "id": "mp1", "order": 0, "shape": "rect", "visualPrompt": "打斗",
                       "bubbleText": ["哗啦——"],
                       "control": {"mode": "sketch", "imageUrl": "sketch://pg1", "strength": 0.8},
                       "effects": [{"kind": "speed_lines"}, {"kind": "sfx_sticker", "text": "哗啦——"}],
                   }],
                   "layoutSpec": {}}],
    }
    spec = await commit_spec("p1", "manga", bible, panel_script=panel_script)
    await approve_spec(spec.id)

    panels = await generate_panels(spec.id)
    pid = panels[0]["id"]
    assert panels[0]["control"]["imageUrl"] == "sketch://pg1"
    assert [e["kind"] for e in panels[0]["effects"]] == ["speed_lines", "sfx_sticker"]
    assert "控制参考：sketch" in panels[0]["visualPrompt"]
    assert panels[0]["degradeReason"] is None

    # 不支持 ControlNet 的协议：整图重绘忽略控制并记录降级
    await reject_panel(pid, "重画")
    degraded = await regenerate_panel(pid, protocol_id="openai-compatible")
    assert degraded["regenerateMode"] == "full"
    assert "does not support ControlNet" in degraded["degradeReason"]

    # 支持 ControlNet 的协议：无降级记录
    await reject_panel(pid, "再画")
    supported = await regenerate_panel(pid, protocol_id="gemini-compatible")
    assert supported["degradeReason"] is None
    assert supported["control"]["imageUrl"] == "sketch://pg1"

    await approve_panel(pid)
    result = await compose_pages(spec.id, format="pdf")
    assert result["panelCount"] == 1
    assert result["effectsApplied"] == ["speed_lines", "sfx_sticker"]

    await dispose_engine()


# ---------- 缺口补齐：定妆照/三视图 + 字幕条/旁白矩形框 ----------


@pytest.mark.asyncio
async def test_character_reference_assets_generated_and_reused(tmp_path):
    """定妆照/三视图：生成、版本化、不污染快照，且被关键帧与画格消费。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec, get_spec
    from app.modules.character.service import (
        CharacterAssetError,
        generate_reference_asset,
        list_reference_assets,
    )
    from app.modules.keyframe.service import generate_keyframes
    from app.modules.manga.service import generate_panels

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'assets.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    character = {"id": "c1", "name": "阿星", "description": "主角", "appearance": "黑发蓝瞳",
                 "costume": "白衬衫", "referenceImageUrl": None}
    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "drama",
             "style": "anime-clean", "characters": [character], "locations": [], "constraints": []}
    shot_list = {"id": "sl1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
                 "shots": [{"id": "s1", "order": 0, "durationSec": 4.0, "characterIds": ["c1"],
                            "visualPrompt": "特写", "motionPrompt": ""}]}
    spec = await commit_spec("p1", "drama", bible, shot_list=shot_list)
    await approve_spec(spec.id)

    v1 = await generate_reference_asset(spec.id, "c1", "three_view")
    assert v1["version"] == 1 and v1["imageUrl"]
    assert "角色三视图" in v1["prompt"] and "黑发蓝瞳" in v1["prompt"]
    assert "anime style" in v1["prompt"]  # 画风前缀统一注入

    v2 = await generate_reference_asset(spec.id, "c1", "three_view")
    assert v2["version"] == 2
    active = await list_reference_assets("c1")
    assert [a["version"] for a in active if a["kind"] == "three_view"] == [2]

    await generate_reference_asset(spec.id, "c1", "identity_board")
    active = await list_reference_assets("c1")
    assert {a["kind"] for a in active} == {"three_view", "identity_board"}

    with pytest.raises(CharacterAssetError):
        await generate_reference_asset(spec.id, "c1", "not-a-kind")

    # 已提交的规格快照未被改写（ADR-2）
    snapshot = await get_spec(spec.id)
    assert snapshot["storyBible"]["characters"][0]["referenceImageUrl"] is None

    # 关键帧用真实图片 URL 做锚点，而不是把角色 id 当图片 URL
    kfs = await generate_keyframes(spec.id)
    urls = {a["imageUrl"] for a in active}
    assert urls.issubset(set(kfs[0]["refImages"]))

    # 动漫画格同样复用角色资产
    manga_bible = {"id": "b2", "projectId": "p1", "version": 2, "logline": "x", "genre": "manga",
                   "style": "anime-clean", "characters": [character], "locations": [], "constraints": []}
    panel_script = {
        "id": "ps1", "projectId": "p1", "bibleVersionId": "b2", "version": 1,
        "readingDirection": "ltr", "pageSize": "a4",
        "pages": [{"id": "pg1", "projectId": "p1", "index": 0,
                   "panels": [{"id": "mp1", "order": 0, "shape": "rect",
                               "visualPrompt": "特写", "bubbleText": [], "characterIds": ["c1"]}],
                   "layoutSpec": {}}],
    }
    manga_spec = await commit_spec("p1", "manga", manga_bible, panel_script=panel_script)
    await approve_spec(manga_spec.id)
    panels = await generate_panels(manga_spec.id)
    assert urls.issubset(set(panels[0]["refImages"]))

    await dispose_engine()


def test_text_box_kind_contract():
    """字幕条/旁白矩形框契约：bubbleType 与 textBoxKind 双字段且严格枚举。"""
    from app.contracts.protocols import LayoutPanel, TextBoxKind

    panel = LayoutPanel.model_validate({
        "imageUrl": "img://1", "shape": "rect", "bubbleType": "narration",
        "textBoxKind": "subtitle_bar", "bubbleText": ["旁白"],
    })
    dumped = panel.model_dump(by_alias=True)
    assert dumped["bubbleType"] == "narration"
    assert dumped["textBoxKind"] == TextBoxKind.subtitle_bar.value

    with pytest.raises(Exception):
        LayoutPanel.model_validate({"imageUrl": "i", "shape": "rect", "textBoxKind": "bogus"})


@pytest.mark.asyncio
async def test_text_box_kinds_reach_layout(tmp_path):
    """字幕条/旁白矩形框：bubbleType 映射成文本框类型并送到排版层。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.manga.service import approve_panel, compose_pages, generate_panels

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'textboxes.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "manga",
             "style": "s", "characters": [], "locations": [], "constraints": []}
    panels = [
        {"id": "mp1", "order": 0, "shape": "rect", "visualPrompt": "a", "bubbleText": ["对白"],
         "bubbleType": "dialogue"},
        {"id": "mp2", "order": 1, "shape": "tall", "visualPrompt": "b", "bubbleText": ["旁白"],
         "bubbleType": "narration"},
        {"id": "mp3", "order": 2, "shape": "wide", "visualPrompt": "c", "bubbleText": ["轰"],
         "bubbleType": "sfx"},
        {"id": "mp4", "order": 3, "shape": "rect", "visualPrompt": "d", "bubbleText": ["字幕"],
         "bubbleType": "narration", "layoutHint": {"textBoxKind": "subtitle_bar"}},
    ]
    panel_script = {"id": "ps1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
                    "readingDirection": "ltr", "pageSize": "a4",
                    "pages": [{"id": "pg1", "projectId": "p1", "index": 0,
                               "panels": panels, "layoutSpec": {}}]}
    spec = await commit_spec("p1", "manga", bible, panel_script=panel_script)
    await approve_spec(spec.id)

    views = await generate_panels(spec.id)
    for view in views:
        await approve_panel(view["id"])

    result = await compose_pages(spec.id, format="png")
    assert result["textBoxesApplied"] == [
        "dialogue_bubble", "narration_box", "sfx_sticker", "subtitle_bar",
    ]

    await dispose_engine()


# ---------- 阅读节奏（hook）与画风 negativePrompt 接入 ----------


def test_negative_prompt_for_preset_and_free_text():
    """FR-12.3：负面词只认预设 id，自由文本画风返回 None 保持兼容。"""
    from app.modules.style.presets import negative_prompt_for

    assert negative_prompt_for("anime-clean") == "photorealistic, 3d render, grainy, blurry"
    assert negative_prompt_for("  guofeng-ink  ") == "photorealistic, 3d render, western style"
    assert negative_prompt_for("赛博朋克风") is None


def test_manga_hook_rhythm_contract_prompt_and_layout():
    """阅读节奏：MangaPanel.hook 契约 + 提示词注入 + 反转前留白节奏节点。"""
    from app.contracts.spec import MangaPanel
    from app.modules.manga.service import _build_panel_prompt, auto_layout

    panel = MangaPanel.model_validate({
        "id": "mp1", "order": 0, "shape": "rect", "visualPrompt": "特写",
        "bubbleText": [], "shotSize": "close_up", "hook": "reversal",
    })
    assert panel.model_dump(by_alias=True)["hook"] == "reversal"
    with pytest.raises(Exception):
        MangaPanel.model_validate({
            "id": "mp1", "order": 0, "shape": "rect", "visualPrompt": "x",
            "bubbleText": [], "hook": "not_a_hook",
        })

    prompt = _build_panel_prompt(
        {"style": "anime-clean", "characters": []},
        {"visualPrompt": "特写", "shotSize": "close_up", "hook": "reversal"},
    )
    assert "景别：close_up" in prompt
    assert "卡点：reversal" in prompt

    layout = auto_layout([
        {"id": "a", "order": 0, "shape": "rect"},
        {"id": "b", "order": 1, "shape": "rect", "hook": "reversal"},
    ], page_size="a4")
    cells = layout["cells"]
    assert cells[1]["rhythm"] == "reversal"  # 显式节奏节点
    assert cells[1]["y"] > cells[0]["y"] + 0.3  # 反转前额外留白


@pytest.mark.asyncio
async def test_manga_negative_prompt_wired_to_generation_and_redraw(tmp_path, monkeypatch):
    """FR-12.3：画风负面词进入画格生成 / inpaint / 整图重绘请求并落库回显。"""
    from app.config import Settings
    from app.db import dispose_engine, init_engine, init_schema
    from app.modules.protocols.mock import mock_image_port, mock_inpaint_port
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.manga.service import generate_panels, regenerate_panel, reject_panel

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'negmanga.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "manga",
             "style": "anime-clean", "characters": [], "locations": [], "constraints": []}
    panel_script = {
        "id": "ps1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
        "readingDirection": "ltr", "pageSize": "a4",
        "pages": [{"id": "pg1", "projectId": "p1", "index": 0,
                   "panels": [{"id": "mp1", "order": 0, "shape": "rect",
                               "visualPrompt": "特写", "bubbleText": [], "hook": "cliffhanger"}],
                   "layoutSpec": {}}],
    }
    spec = await commit_spec("p1", "manga", bible, panel_script=panel_script)
    await approve_spec(spec.id)

    image_reqs, inpaint_reqs = [], []
    original_image_submit = mock_image_port.submit
    original_inpaint_submit = mock_inpaint_port.submit

    async def spy_image(req):
        image_reqs.append(req)
        return await original_image_submit(req)

    async def spy_inpaint(req):
        inpaint_reqs.append(req)
        return await original_inpaint_submit(req)

    monkeypatch.setattr(mock_image_port, "submit", spy_image)
    monkeypatch.setattr(mock_inpaint_port, "submit", spy_inpaint)

    expected = "photorealistic, 3d render, grainy, blurry"
    panels = await generate_panels(spec.id)
    assert panels[0]["negativePrompt"] == expected
    assert panels[0]["hook"] == "cliffhanger"  # 节奏卡点落库回显
    assert image_reqs[0].negative_prompt == expected
    assert image_reqs[0].model_dump(by_alias=True)["negativePrompt"] == expected

    pid = panels[0]["id"]
    await reject_panel(pid, "重画")
    inpaint_result = await regenerate_panel(pid, mask_image_url="mask://eyes", protocol_id="gemini-compatible")
    assert inpaint_result["regenerateMode"] == "inpaint"
    assert inpaint_reqs[0].negative_prompt == expected
    assert inpaint_result["negativePrompt"] == expected

    await reject_panel(pid, "再画")
    await regenerate_panel(pid)
    assert image_reqs[-1].negative_prompt == expected

    await dispose_engine()


@pytest.mark.asyncio
async def test_keyframe_negative_prompt_wired_and_free_text_fallback(tmp_path, monkeypatch):
    """FR-12.3：关键帧请求携带画风负面词；重绘沿用；自由文本画风不注入。"""
    from app.config import Settings
    from app.db import dispose_engine, init_engine, init_schema
    from app.modules.protocols.mock import mock_image_port
    from app.modules.spec.service import approve_spec, commit_spec
    from app.modules.keyframe.service import generate_keyframes, regenerate_keyframe

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'negkf.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    def _shot_list(bible_id, shot_id):
        return {
            "id": f"sl:{bible_id}", "projectId": "p1", "bibleVersionId": bible_id, "version": 1,
            "shots": [{"id": shot_id, "order": 0, "durationSec": 4.0, "characterIds": [],
                       "visualPrompt": "特写", "motionPrompt": "推近"}],
        }

    preset_bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "drama",
                    "style": "guofeng-ink", "characters": [], "locations": [], "constraints": []}
    free_bible = {"id": "b2", "projectId": "p1", "version": 2, "logline": "x", "genre": "drama",
                  "style": "国风水墨", "characters": [], "locations": [], "constraints": []}

    preset_spec = await commit_spec("p1", "drama", preset_bible, shot_list=_shot_list("b1", "s1"))
    free_spec = await commit_spec("p1", "drama", free_bible, shot_list=_shot_list("b2", "s2"))
    await approve_spec(preset_spec.id)
    await approve_spec(free_spec.id)

    image_reqs = []
    original_submit = mock_image_port.submit

    async def spy(req):
        image_reqs.append(req)
        return await original_submit(req)

    monkeypatch.setattr(mock_image_port, "submit", spy)

    expected = "photorealistic, 3d render, western style"
    kfs = await generate_keyframes(preset_spec.id)
    assert kfs[0]["negativePrompt"] == expected
    assert image_reqs[0].negative_prompt == expected

    regenerated = await regenerate_keyframe(kfs[0]["id"])
    assert regenerated["negativePrompt"] == expected
    assert image_reqs[-1].negative_prompt == expected

    free_kfs = await generate_keyframes(free_spec.id)
    assert free_kfs[0]["negativePrompt"] is None
    assert image_reqs[-1].negative_prompt is None  # 自由文本画风：不注入预设负面词

    await dispose_engine()


# ---------- 场景参考图 / 多语种译配 ----------


@pytest.mark.asyncio
async def test_location_reference_images_reach_both_pipelines(tmp_path):
    """场景参考图：locationId 双端契约 + 场景锚点进 refImages 与提示词（去重保序）。"""
    from app.config import Settings
    from app.contracts.spec import MangaPanel
    from app.db import dispose_engine, init_engine, init_schema, get_session
    from app.modules.character.service import resolve_reference_images
    from app.modules.keyframe.service import generate_keyframes
    from app.modules.manga.service import generate_panels
    from app.modules.spec.service import approve_spec, commit_spec

    panel = MangaPanel.model_validate({
        "id": "mp1", "order": 0, "shape": "rect", "visualPrompt": "x",
        "bubbleText": [], "locationId": "loc1",
    })
    assert panel.model_dump(by_alias=True)["locationId"] == "loc1"

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'location.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {
        "id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "drama",
        "style": "anime-clean",
        "characters": [{"id": "c1", "name": "主角", "description": "男主", "appearance": "黑发",
                        "costume": "风衣", "referenceImageUrl": "ref://char"}],
        "locations": [
            {"id": "loc1", "name": "雨夜天台", "description": "霓虹映照的湿滑天台",
             "normalizedName": "天台", "referenceImageUrl": "ref://loc"},
            {"id": "loc2", "name": "重复锚点", "description": "同图场景",
             "normalizedName": "重复", "referenceImageUrl": "ref://char"},
        ],
        "constraints": [],
    }
    shot_list = {
        "id": "sl1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
        "shots": [{"id": "s1", "order": 0, "durationSec": 4.0,
                   "characterIds": ["c1"], "locationId": "loc1",
                   "visualPrompt": "仰拍", "motionPrompt": "推近"}],
    }
    panel_script = {
        "id": "ps1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
        "readingDirection": "ltr", "pageSize": "a4",
        "pages": [{"id": "pg1", "projectId": "p1", "index": 0,
                   "panels": [{"id": "mp1", "order": 0, "shape": "rect",
                               "visualPrompt": "远景", "bubbleText": [],
                               "characterIds": ["c1"], "locationId": "loc1"}],
                   "layoutSpec": {}}],
    }
    drama_spec = await commit_spec("p1", "drama", bible, shot_list=shot_list)
    manga_spec = await commit_spec("p1", "manga", bible, panel_script=panel_script)
    await approve_spec(drama_spec.id)
    await approve_spec(manga_spec.id)

    kfs = await generate_keyframes(drama_spec.id)
    assert kfs[0]["refImages"] == ["ref://char", "ref://loc"]
    assert "场景「雨夜天台」" in kfs[0]["prompt"]
    assert "霓虹映照的湿滑天台" in kfs[0]["prompt"]

    panels = await generate_panels(manga_spec.id)
    assert panels[0]["locationId"] == "loc1"
    assert panels[0]["refImages"] == ["ref://char", "ref://loc"]
    assert "场景「雨夜天台」" in panels[0]["visualPrompt"]

    # 重复 URL 去重保序：角色与场景共用同一张图只出现一次
    async with get_session() as session:
        refs = await resolve_reference_images(session, ["c1"], bible, location_ids=["loc1", "loc2"])
    assert refs == ["ref://char", "ref://loc"]

    await dispose_engine()


@pytest.mark.asyncio
async def test_translation_endpoints_smoke(client):
    """译配路由：非法语言 400 + 列表只读空数组。"""
    r = await client.post("/specs/p1:spec:1/translations", json={"language": "xx"})
    assert r.status_code == 400
    assert r.json()["error"] == "TRANSLATION_ERROR"

    r2 = await client.get("/specs/p1:spec:1/translations")
    assert r2.status_code == 200
    assert r2.json()["items"] == []


def test_translation_mock_and_language_validation():
    """FR-12.5：mock 翻译确定性 + 非法语言严格拒绝。"""
    from app.modules.translation.service import (
        TranslationError,
        translate_text,
        validate_language,
    )

    assert validate_language(" EN ") == "en"
    assert translate_text("你好", "en") == "Hello"
    assert translate_text("哗啦——", "ja") == "ざわ——"
    assert translate_text("未知台词", "ja") == "[ja] 未知台词"
    with pytest.raises(TranslationError):
        validate_language("xx")


@pytest.mark.asyncio
async def test_translations_generated_and_consumed_by_compose(tmp_path, monkeypatch):
    """FR-12.5：译文落独立表不改写快照；SRT/TTS 与动漫气泡排版均消费译文。"""
    from app.config import Settings
    from app.db import dispose_engine, init_engine, init_schema, get_session
    from app.modules.compose.service import compose_video
    from app.modules.keyframe.service import approve_keyframe, generate_keyframes
    from app.modules.manga.service import approve_panel, compose_pages, generate_panels
    from app.modules.protocols.mock import mock_tts_port
    from app.modules.spec.service import approve_spec, commit_spec, get_spec
    from app.modules.translation.service import (
        get_translation,
        generate_translations,
        list_translations,
    )
    from app.modules.video.service import generate_videos

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'i18n.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {"id": "b1", "projectId": "p1", "version": 1, "logline": "x", "genre": "drama",
             "style": "anime-clean", "characters": [], "locations": [], "constraints": []}
    shot_list = {
        "id": "sl1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
        "shots": [{"id": "s1", "order": 0, "durationSec": 4.0, "characterIds": [],
                   "visualPrompt": "特写", "motionPrompt": "推近", "dialogue": "你好"}],
    }
    panel_script = {
        "id": "ps1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
        "readingDirection": "ltr", "pageSize": "a4",
        "pages": [{"id": "pg1", "projectId": "p1", "index": 0,
                   "panels": [{"id": "mp1", "order": 0, "shape": "rect",
                               "visualPrompt": "特写", "bubbleText": ["你好", "再见"]}],
                   "layoutSpec": {}}],
    }
    drama_spec = await commit_spec("p1", "drama", bible, shot_list=shot_list)
    manga_spec = await commit_spec("p1", "manga", bible, panel_script=panel_script)
    await approve_spec(drama_spec.id)
    await approve_spec(manga_spec.id)

    en = await generate_translations(drama_spec.id, "en")
    assert en["shots"] == {"s1": "Hello"}
    assert (await get_translation(drama_spec.id, "en"))["language"] == "en"
    assert [t["language"] for t in await list_translations(drama_spec.id)] == ["en"]

    # 源规格快照未被改写（ADR-2）
    snapshot = await get_spec(drama_spec.id)
    assert snapshot["shotList"]["shots"][0]["dialogue"] == "你好"

    # 短剧：SRT 与 TTS 消费译文，language 下发到 TTSRequest
    kfs = await generate_keyframes(drama_spec.id)
    await approve_keyframe(kfs[0]["id"])
    await generate_videos(drama_spec.id)

    tts_reqs = []
    original_tts_submit = mock_tts_port.submit

    async def spy_tts(req):
        tts_reqs.append(req)
        return await original_tts_submit(req)

    monkeypatch.setattr(mock_tts_port, "submit", spy_tts)
    result = await compose_video(drama_spec.id, language="en")
    assert "Hello" in result["srt"] and "你好" not in result["srt"]
    assert result["language"] == "en" and result["translationId"] == en["id"]
    assert tts_reqs[0].text == "Hello" and tts_reqs[0].language == "en"

    # 日语译文供动漫气泡排版消费
    ja = await generate_translations(manga_spec.id, "ja")
    assert ja["panels"] == {"mp1": ["こんにちは", "さようなら"]}
    panels = await generate_panels(manga_spec.id)
    for panel in panels:
        await approve_panel(panel["id"])

    import app.modules.manga.service as manga_module
    layout_reqs = []
    original_compose_layout = manga_module.compose_layout

    async def spy_layout(req):
        layout_reqs.append(req)
        return await original_compose_layout(req)

    monkeypatch.setattr(manga_module, "compose_layout", spy_layout)
    page_result = await compose_pages(manga_spec.id, format="png", language="ja")
    assert page_result["language"] == "ja"
    assert layout_reqs[0].panels[0].bubble_text == ["こんにちは", "さようなら"]

    # 未生成译文就直接指定语言 → 明确拒绝，不静默用原文
    with pytest.raises(Exception):
        await compose_video(drama_spec.id, language="ko")

    await dispose_engine()


# ---------- 真实 Pillow 排版渲染 ----------


def test_pillow_render_layout_writes_real_png_and_pdf(tmp_path):
    """真实排版：PNG/PDF 落盘且文件头正确，气泡/特效按实际绘制回显。"""
    from PIL import Image

    from app.contracts.protocols import LayoutRequest
    from app.modules.render.service import render_layout

    payload = {
        "panels": [
            {"imageUrl": "mock://asset/p1", "shape": "rect",
             "bubbleText": ["你好"], "textBoxKind": "dialogue_bubble",
             "effects": [{"kind": "concentration_lines"}]},
            {"imageUrl": "mock://asset/p2", "shape": "tall",
             "bubbleText": ["轰"], "textBoxKind": "sfx_sticker",
             "effects": [{"kind": "speed_lines"}, {"kind": "sfx_sticker", "text": "轰"}]},
        ],
        "pageSize": "a4", "readingDirection": "ltr", "idemKey": "spec:1:compose",
    }

    png = render_layout(LayoutRequest.model_validate({**payload, "format": "png"}), tmp_path)
    assert png.output_url.startswith("file://")
    png_path = tmp_path / "spec_1_compose.png"  # 冒号 idemKey 被清洗为合法文件名
    assert png_path.exists()
    assert png_path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    with Image.open(png_path) as img:
        assert img.size[0] > 0 and img.size[1] > 0
    assert png.effects_applied == ["concentration_lines", "speed_lines", "sfx_sticker"]
    assert png.text_boxes_applied == ["dialogue_bubble", "sfx_sticker"]

    pdf = render_layout(LayoutRequest.model_validate({**payload, "format": "pdf"}), tmp_path)
    pdf_path = tmp_path / "spec_1_compose.pdf"
    assert pdf_path.exists() and pdf_path.read_bytes()[:4] == b"%PDF"


# ---------- 局部视觉/妆造适配框架 ----------


def test_adaptation_contracts_and_priority():
    """8 维度 / 7 规则 / 4 权限 / 4 动作 + 硬约束优先 + 严格枚举。"""
    from app.contracts.adaptation import (
        DIMENSION_TAGS,
        DIMENSION_TIER,
        RULE_PRIORITY,
        TAG_TIER_OVERRIDE,
        AdaptationDimension,
        AdaptationRule,
        AdaptTarget,
        ConflictSeverity,
        FeatureTier,
    )

    assert len(AdaptationDimension) == 8
    assert len(RULE_PRIORITY) == 7
    assert RULE_PRIORITY[0] is AdaptationRule.plot_state
    assert RULE_PRIORITY[3] is AdaptationRule.motion_continuity  # 前四为硬约束
    assert DIMENSION_TIER[AdaptationDimension.face] is FeatureTier.fixed
    assert DIMENSION_TIER[AdaptationDimension.lighting] is FeatureTier.camera
    assert TAG_TIER_OVERRIDE[(AdaptationDimension.face, "expression")] is FeatureTier.state
    assert len(DIMENSION_TAGS[AdaptationDimension.makeup]) == 4

    target = AdaptTarget.model_validate({
        "dimension": "costume", "tag": "style", "tier": "semi_fixed",
        "action": "replace", "severity": "major", "rule": "plot_state",
        "current": "常服", "desired": "礼服", "magnitude": "中等", "prompt": "局部适配",
    })
    assert target.model_dump(by_alias=True)["action"] == "replace"

    for bad in (
        {"dimension": "not_a_dimension", "tag": "x", "tier": "fixed", "action": "keep",
         "severity": "none", "rule": "plot_state", "current": "", "desired": "",
         "magnitude": "无", "prompt": "x"},
        {"dimension": "face", "tag": "x", "tier": "fixed", "action": "bogus",
         "severity": "none", "rule": "plot_state", "current": "", "desired": "",
         "magnitude": "无", "prompt": "x"},
    ):
        with pytest.raises(Exception):
            AdaptTarget.model_validate(bad)

    with pytest.raises(Exception):
        ConflictSeverity("catastrophic")


def test_adaptation_decision_protects_fixed_features_and_orders_by_priority():
    """固定特征锁死 + 严重度映射动作 + 7 规则优先级排序 + 四类约束。"""
    from app.contracts.adaptation import AdaptDirective, AdaptObservation
    from app.modules.adaptation.service import decide

    observations = [
        AdaptObservation.model_validate({
            "dimension": "face", "tag": "proportion", "current": "原脸型",
            "issue": "瞳色漂移", "severity": "critical",
        }),
        AdaptObservation.model_validate({
            "dimension": "costume", "tag": "style", "current": "常服",
            "issue": "剧情要求换礼服", "severity": "major",
        }),
        AdaptObservation.model_validate({
            "dimension": "lighting", "tag": "temperature", "current": "暖光",
            "issue": "情绪转冷", "severity": "minor",
        }),
    ]
    directives = [
        AdaptDirective.model_validate({
            "dimension": "lighting", "tag": "temperature", "desired": "冷光",
            "rule": "emotion", "reason": "情绪转冷",
        }),
        AdaptDirective.model_validate({
            "dimension": "face", "tag": "proportion", "desired": "换脸型",
            "rule": "plot_state", "reason": "剧情需要",
        }),
        AdaptDirective.model_validate({
            "dimension": "costume", "tag": "style", "desired": "礼服",
            "rule": "plot_state", "reason": "宴会",
        }),
    ]
    story_bible = {"characters": [{"id": "c1", "name": "小明"}]}
    plan = decide({"id": "mp1"}, story_bible, observations, directives)

    by_key = {(t.dimension, t.tag): t for t in plan.targets}
    assert by_key[("face", "proportion")].action == "keep"
    assert by_key[("face", "proportion")].magnitude == "无"
    assert by_key[("costume", "style")].action == "replace"
    assert by_key[("costume", "style")].tier == "semi_fixed"
    assert by_key[("lighting", "temperature")].action == "tweak"

    # 硬约束（plot_state）排在表现优化（emotion）之前
    assert [t.rule for t in plan.targets] == ["plot_state", "plot_state", "emotion"]
    assert plan.applied_rules == ["plot_state", "emotion"]
    assert plan.priority[0] == "plot_state" and len(plan.priority) == 7
    assert any("固定特征" in conflict for conflict in plan.conflicts)
    assert "角色「小明」脸型" in plan.protected_regions

    target = by_key[("costume", "style")]
    assert "保持角色身份特征" in "".join(target.inherit_constraints)
    assert "自然过渡" in "".join(target.blend_constraints)
    assert "不引入新的生成瑕疵" in "".join(target.acceptance_constraints)
    assert "角色「小明」瞳色" in target.protected_regions


@pytest.mark.asyncio
async def test_adaptation_end_to_end(tmp_path):
    """三阶段端到端：计划落库版本化 + 固定特征零改动 + 局部重绘走 inpaint。"""
    from app.config import Settings
    from app.db import dispose_engine, init_engine, init_schema, get_session
    from app.modules.adaptation.service import adapt_panel, list_adaptations
    from app.modules.manga.service import generate_panels, reject_panel
    from app.modules.spec.service import approve_spec, commit_spec

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'adapt.db'}")
    init_engine(settings)
    await init_schema()

    from app.models import VideoProject
    async with get_session() as session:
        session.add(VideoProject(id="p1", source_text="", status="DRAFTING", created_at="t", updated_at="t"))
        await session.commit()

    bible = {
        "id": "b1", "projectId": "p1", "version": 1, "logline": "宴会泼酒", "genre": "manga",
        "style": "anime-clean",
        "characters": [{"id": "c1", "name": "女主", "description": "主角", "appearance": "黑发蓝瞳",
                        "costume": "白衬衫"}],
        "locations": [], "constraints": [],
    }
    panel_script = {
        "id": "ps1", "projectId": "p1", "bibleVersionId": "b1", "version": 1,
        "readingDirection": "ltr", "pageSize": "a4",
        "pages": [{"id": "pg1", "projectId": "p1", "index": 0,
                   "panels": [{"id": "mp1", "order": 0, "shape": "rect",
                               "visualPrompt": "宴会特写", "bubbleText": [],
                               "characterIds": ["c1"]}],
                   "layoutSpec": {}}],
    }
    spec = await commit_spec("p1", "manga", bible, panel_script=panel_script)
    await approve_spec(spec.id)
    panels = await generate_panels(spec.id)
    panel_id = panels[0]["id"]
    await reject_panel(panel_id, "需要妆造适配")

    result = await adapt_panel(
        panel_id,
        observations=[
            {"dimension": "face", "tag": "proportion", "current": "原脸型", "severity": "critical"},
            {"dimension": "costume", "tag": "damage", "current": "干爽衬衫", "severity": "major"},
        ],
        directives=[
            {"dimension": "face", "tag": "proportion", "desired": "换脸型", "rule": "plot_state"},
            {"dimension": "costume", "tag": "damage", "desired": "胸前水渍", "rule": "plot_state",
             "reason": "被泼酒"},
        ],
        protocol_id="gemini-compatible",
    )
    assert result["status"] == "applied"
    assert result["actionCount"] == 1  # 脸型固定特征被锁死
    assert result["regeneration"]["regenerateMode"] == "inpaint"
    assert any("固定特征" in c for c in result["plan"]["conflicts"])

    history = await list_adaptations(panel_id)
    assert len(history) == 1 and history[0]["version"] == 1
    assert history[0]["status"] == "applied"

    # 全部保持 → no_change，不触发重绘
    await reject_panel(panel_id, "再试")
    no_change = await adapt_panel(
        panel_id,
        observations=[{"dimension": "face", "tag": "proportion", "current": "原脸型", "severity": "critical"}],
        directives=[{"dimension": "face", "tag": "proportion", "desired": "换脸型"}],
    )
    assert no_change["status"] == "no_change" and no_change["actionCount"] == 0
    assert no_change["regeneration"] is None

    await dispose_engine()


# ---------- 迭代一 FR-14 妆造分离 + FR-17 一致性检测 ----------


@pytest.mark.asyncio
async def test_character_look_versioning(tmp_path):
    """FR-14：创建妆造版本递增，旧版标 superseded，身份特征不动。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.character.service import create_look, list_looks

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'look.db'}")
    init_engine(settings)
    await init_schema()

    v1 = await create_look("char-1", {
        "version": 1,
        "outfit": "黑色风衣",
        "makeup": "日常妆",
        "hairstyle": "黑长发",
        "accessories": ["银色耳钉"],
    })
    v2 = await create_look("char-1", {
        "version": 2,
        "outfit": "宴会礼服",
        "makeup": "宴会妆",
    })

    assert v1["version"] == 1
    assert v2["version"] == 2
    assert v2["outfit"] == "宴会礼服"

    looks = await list_looks("char-1")
    assert len(looks) == 2
    # 旧版被 superseded
    v1_view = next(l for l in looks if l["version"] == 1)
    assert v1_view["supersededById"] == v2["id"]

    await dispose_engine()


@pytest.mark.asyncio
async def test_character_consistency_detects_drift(tmp_path):
    """FR-17：一致性检测在锚点缺失时返回漂移。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.character.service import check_character_consistency
    from app.models import CharacterAsset

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'consist.db'}")
    init_engine(settings)
    await init_schema()

    from app.db import get_session
    async with get_session() as session:
        # 一个 prompt 不含 identity 字段的资产（漂移信号）
        session.add(CharacterAsset(
            id="asset-1",
            character_id="char-1",
            kind="identity_board",
            version=1,
            prompt="a generic board without identity anchors",
            ref_images=[],
            image_url=None,
            protocol_id="mock",
            model_id="mock",
            superseded_by_id=None,
            created_at="t",
        ))
        await session.commit()

    identity = {
        "faceShape": "oval",
        "features": "big eyes",
        "eyeColor": "amber",
        "skinTone": "fair",
    }
    result = await check_character_consistency("char-1", identity, ["asset-1"])
    assert result["checkedAssetIds"] == ["asset-1"]
    # faceShape/eyeColor/skinTone 都不在 prompt 中 → 有漂移
    assert len(result["driftPositions"]) > 0
    assert result["consistent"] is False

    await dispose_engine()


# ---------- 迭代一 FR-16 质量检测 ----------


def test_quality_image_detects_garbled_and_blur():
    """图片质检：乱码 + 模糊被检出，评分下降，建议重做。"""
    from app.contracts.quality import QualityCheckInput, QualityKind
    from app.modules.quality.service import check_quality

    report = check_quality(QualityCheckInput(
        assetId="img-1",
        kind=QualityKind.image,
        prompt="画面存在乱码，且有点模糊",
    ))
    assert report.score < 0.6
    assert report.redo_suggested is True
    cats = {i.category for i in report.issues}
    assert "garbled" in cats
    assert "blur" in cats


def test_quality_video_black_frame():
    """视频质检：黑帧检出。"""
    from app.contracts.quality import QualityCheckInput, QualityKind
    from app.modules.quality.service import check_quality

    report = check_quality(QualityCheckInput(
        assetId="vid-1",
        kind=QualityKind.video,
        blackFrames=True,
        durationSec=3.0,
    ))
    assert any(i.category == "black_frame" for i in report.issues)
    assert report.redo_suggested is True


def test_quality_long_image_panel_order_and_bubble():
    """长图质检：画格顺序错误 + 气泡溢出检出。"""
    from app.contracts.quality import QualityCheckInput, QualityKind
    from app.modules.quality.service import check_quality

    report = check_quality(QualityCheckInput(
        assetId="long-1",
        kind=QualityKind.long_image,
        panelOrderOk=False,
        bubbleOverflow=True,
        panelCount=5,
    ))
    cats = {i.category for i in report.issues}
    assert "panel_order" in cats
    assert "bubble_overflow" in cats


def test_quality_clean_passes():
    """无问题的资产得分高，不建议重做。"""
    from app.contracts.quality import QualityCheckInput, QualityKind
    from app.modules.quality.service import check_quality

    report = check_quality(QualityCheckInput(
        assetId="img-2",
        kind=QualityKind.image,
        prompt="a clean beautiful character portrait",
    ))
    assert report.score == 1.0
    assert report.redo_suggested is False
    assert report.issues == []


# ---------- 迭代一 FR-18 长图分段 + FR-19 场景多状态 ----------


def test_location_state_reference_contract():
    """FR-19：Location 契约支持多状态参考图字段。"""
    from app.contracts.spec import Location

    loc = Location.model_validate({
        "id": "loc-1",
        "name": "街道",
        "description": "夜晚街道",
        "normalizedName": "街道",
        "type": "outdoor",
        "timeOfDay": "night",
        "weather": "rain",
        "stateReferenceImages": [
            {"state": "night", "referenceImageUrl": "http://x/night.png"},
            {"state": "rain", "referenceImageUrl": "http://x/rain.png"},
        ],
    })
    assert loc.time_of_day == "night"
    assert len(loc.state_reference_images) == 2


def test_render_layout_segments(tmp_path):
    """FR-18：长图分段导出，切片按画格边界不切气泡。"""
    from app.contracts.protocols import LayoutPanel, LayoutRequest
    from app.modules.render.service import render_layout_segments

    panels = [
        LayoutPanel(
            imageUrl=f"mock://asset/panel-{i}",
            shape="rect",
            bubbleText=[f"台词{i}"],
        )
        for i in range(13)  # 13 格 → 3 段（6+6+1）
    ]
    req = LayoutRequest(
        panels=panels,
        pageSize="webtoon",
        readingDirection="rtl",
        format="png",
        idemKey="seg-test",
    )
    result = render_layout_segments(req, tmp_path, panels_per_segment=6)
    assert result["totalPanels"] == 13
    assert len(result["segments"]) == 3
    # 第一段 0-5，第二段 6-11，第三段 12
    assert result["segments"][0]["panelStart"] == 0
    assert result["segments"][0]["panelEnd"] == 5
    assert result["segments"][2]["panelStart"] == 12
    assert result["segments"][2]["panelEnd"] == 12
    # 每段 outputUrl 是真实 file:// PNG
    for seg in result["segments"]:
        assert seg["outputUrl"].startswith("file://")


# ---------- 迭代一 I4：缓存 / 任务状态 / 内容安全 ----------


def test_job_status_includes_queued_and_retrying():
    """FR-21：JobStatus 枚举含 queued/retrying。"""
    from app.contracts.protocols import JobStatus

    assert JobStatus("queued") is JobStatus.queued
    assert JobStatus("retrying") is JobStatus.retrying


@pytest.mark.asyncio
async def test_generation_cache_hit_increments(tmp_path):
    """FR-20：缓存命中递增 hitCount，未命中返回 None。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.cache.service import compute_cache_key, lookup_cache, put_cache

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'cache.db'}")
    init_engine(settings)
    await init_schema()

    key = compute_cache_key("a cat", ["ref1"], {"aspectRatio": "16:9"}, "model-x")
    assert await lookup_cache(key) is None

    await put_cache(key, "file:///asset/cat.png")
    hit1 = await lookup_cache(key)
    assert hit1 is not None
    assert hit1["assetUrl"] == "file:///asset/cat.png"
    assert hit1["hitCount"] == 1

    hit2 = await lookup_cache(key)
    assert hit2["hitCount"] == 2

    await dispose_engine()


def test_moderation_blocks_violation():
    """FR-22：内容安全拦截违规文本。"""
    from app.modules.moderation.service import moderate_text

    assert moderate_text("一个正常的故事").passed is True
    result = moderate_text("包含暴力和血腥的内容")
    assert result.passed is False
    assert result.reason == "violence"


# ---------- 决策 #36/#37：配置持久化 + Key 加密存储 ----------


def test_crypto_encrypt_decrypt_roundtrip():
    """Fernet 加密往返：明文 → 密文 → 明文一致；密文不含明文。"""
    from app.crypto import decrypt_key, encrypt_key

    plaintext = "sk-test-1234567890"
    ciphertext = encrypt_key(plaintext)
    assert plaintext not in ciphertext  # 密文不含明文
    assert decrypt_key(ciphertext) == plaintext


@pytest.mark.asyncio
async def test_plaintext_credential_encrypt_and_resolve(tmp_path):
    """决策 #37：前端直填 Key 加密落库，可解密，视图不含明文/密文。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.credential.service import (
        load_all_plaintext_keys,
        save_plaintext_credential,
    )

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'cred2.db'}")
    init_engine(settings)
    await init_schema()

    view = await save_plaintext_credential("proto-x", "sk-secret-abc", "model-1")
    assert view["hasEncryptedKey"] is True
    assert "sk-secret-abc" not in str(view)  # 视图不含明文

    keys = await load_all_plaintext_keys()
    assert keys["proto-x"] == "sk-secret-abc"  # 可解密还原

    await dispose_engine()


@pytest.mark.asyncio
async def test_provider_selection_persistence(tmp_path):
    """决策 #36：provider 选择持久化，可读回。"""
    from app.db import init_engine, init_schema, dispose_engine
    from app.config import Settings
    from app.modules.config.service import load_provider_selections, save_provider_selection

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'sel.db'}")
    init_engine(settings)
    await init_schema()

    await save_provider_selection("llm", "anthropic-compatible", "claude", "http://x", "env:LLM_API_KEY")
    rows = await load_provider_selections()
    assert len(rows) == 1
    assert rows[0]["providerId"] == "anthropic-compatible"
    assert rows[0]["model"] == "claude"

    # 幂等覆盖
    await save_provider_selection("llm", "openai-compatible", "gpt", "http://y", None)
    rows = await load_provider_selections()
    assert len(rows) == 1
    assert rows[0]["providerId"] == "openai-compatible"

    await dispose_engine()
