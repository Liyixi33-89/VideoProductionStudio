"""M4 动漫产线服务：逐格图片生成 + 逐格确认 + 气泡排版导出（FR-10A）。

流程（对应 architecture.md §6.4 / FR-10A）：
  1. 从 APPROVED 的 manga 规格读 PanelScript（分页/分格/阅读顺序）。
  2. 逐格生成图片（mock image port），复用 StoryBible 风格注入，落 MangaPanel。
  3. 逐格强制确认（approve / reject），未确认画格不得进入排版。
  4. 对已确认画格做气泡排版（mock layout），导出 PNG/PDF，落 RenderJob(kind=manga)。

动漫产线不调用 VideoPort / TTSPort / ffmpeg（FR-10A.6）。
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select

from ...contracts.production import ProviderRole
from ...contracts.protocols import (
    ImageControl,
    ImageGenerationRequest,
    InpaintRequest,
    LayoutPanel,
    JobStatus,
    LayoutRequest,
    MaskMode,
    TextBoxKind,
)
from ...db import get_session
from ...models import MangaPage as MangaPageRow
from ...models import MangaPanel as MangaPanelRow
from ...models import RenderJob, SpecVersion
from ..character.service import resolve_reference_images
from ..protocols.mock import compose_layout, mock_image_port, mock_inpaint_port
from ..protocols.registry import protocol_registry
from ..protocols.resolver import (
    get_port,
    port_provider_id,
    wait_for_job,
)
from ..style.presets import negative_prompt_for, prompt_prefix_for
from ..translation.service import get_translation


class MangaError(ValueError):
    """动漫产线失败：规格不存在/未审批/无 panelScript/状态非法。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _mock_fallback(req, reason: str | None) -> tuple[Any, str | None]:
    """统一降级到 mock 端口，保留上游给出的原因。"""
    job = await mock_image_port.submit(req)
    job = await wait_for_job(mock_image_port, job.job_id)
    return job, reason


_HY4_TOOL_SIZES = {
    "1:1": "1024x1024",
    "16:9": "1536x1024",
    "9:16": "1024x1536",
    "4:3": "1024x768",
    "3:4": "768x1024",
}


async def _submit_image_with_fallback(port, req) -> tuple[Any, str | None]:
    """真实图像 provider 失败时降级到 mock，保证产线不中断。

    返回 (job, degrade_reason)；degrade_reason 会写入 MangaPanel 并在前端回显，
    避免「真实 Key 无生图权限」这类问题表现为 500 或空白图片。

    hy4-flash / hy4-image 单独处理：画格生图改走内置 generate_image 工具
    （与 chat/completions 的 tool_calls 共用同一实现），不再经旧 HttpGenerationAdapter。
    """
    tool_reason: str | None = None
    if isinstance(req, ImageGenerationRequest) and port_provider_id(port) == "hy4-image":
        try:
            from ..tools.generate_image import GenerateImageTool

            tool = GenerateImageTool.from_settings()
            size = _HY4_TOOL_SIZES.get(getattr(req, "aspect_ratio", None), "1024x1024")
            path = await tool.generate_asset(req.prompt, size)
            job = SimpleNamespace(
                job_id=f"hy4-image:{req.idem_key}",
                status=JobStatus.done,
                result_url=path.resolve().as_uri(),
                degrade_reason=None,
            )
            return job, None
        except Exception as exc:  # noqa: BLE001 - 失败照旧降级，但回显真实原因
            tool_reason = (
                f"hy4-image 生图工具调用失败（{type(exc).__name__}: {exc}），已降级为 mock 占位图"
            )
            return await _mock_fallback(req, tool_reason)
    try:
        job = await port.submit(req)
        job = await wait_for_job(port, job.job_id)
        if job.status.value == "done" and job.result_url:
            return job, None
        reason = f"真实图像 provider 返回 {job.status.value}，已降级为 mock 占位图"
    except Exception as exc:  # noqa: BLE001 - 任何 provider 失败都不应中断产线
        reason = f"真实图像 provider 调用失败（{type(exc).__name__}），已降级为 mock 占位图"
    return await _mock_fallback(req, reason)


# ---------- ControlNet 能力判定（P2） ----------


def _control_support(protocol_id: str | None) -> bool:
    """P2：判断协议是否声明支持 ControlNet。

    未指定 protocolId 时以实际图像端口（真实 provider 或 mock）能力为准；
    显式指定时查 ProtocolRegistry。未注册或未声明 supportsControlnet 均视为不支持 → 降级并记录。
    """
    if protocol_id is None:
        return get_port(ProviderRole.image).capabilities().supports_controlnet is True
    descriptor = protocol_registry.get(protocol_id)
    return descriptor is not None and descriptor.capabilities.supports_controlnet is True


def _normalize_control(control: dict | None) -> dict | None:
    """P2：把画格 control 规范为 camelCase wire 字典；非法枚举直接拒绝。"""
    if not control:
        return None
    return ImageControl.model_validate(control).model_dump(mode="json", by_alias=True)


def _merge_degrade_reasons(*reasons: str | None) -> str | None:
    merged = [r.strip() for r in reasons if r and r.strip()]
    return "; ".join(merged) if merged else None


def _text_box_kind(row: MangaPanelRow) -> TextBoxKind | None:
    """区分对白气泡 / 旁白矩形框 / 字幕条 / 拟声字贴纸。

    bubbleType 映射为默认文本框类型；layoutHint.textBoxKind 可显式覆盖
    （如旁白格指定字幕条），非法值回退到默认映射。
    """
    hint = row.layout_hint or {}
    explicit = hint.get("textBoxKind")
    if explicit:
        try:
            return TextBoxKind(explicit)
        except ValueError:
            pass
    return {
        "narration": TextBoxKind.narration_box,
        "monologue": TextBoxKind.narration_box,
        "sfx": TextBoxKind.sfx_sticker,
        "dialogue": TextBoxKind.dialogue_bubble,
    }.get(row.bubble_type)


# ---------- 页漫智能分格（P1） ----------

# 各画格形状在页面中的相对尺寸（宽/高，单位：归一化网格）
_SHAPE_SIZE: dict[str, tuple[float, float]] = {
    "rect": (1.0, 1.0),
    "tall": (0.6, 1.6),
    "wide": (1.6, 0.6),
    "circle": (0.9, 0.9),
}


def auto_layout(panels: list[dict], page_size: str = "a4", reading_direction: str = "ltr") -> dict:
    """基于画格形状与顺序自动生成错落布局（FR-10A.4 智能分格）。

    - 条漫（webtoon / vertical）：单列垂直堆叠，每格默认通栏。
    - 页漫（a4）：交替左右错位排布，tall 占窄栏、wide 占宽栏，形成节奏。
    - 阅读节奏：hook 为 reversal/cliffhanger 的画格前额外留白（「反转前留白」）。
    - 生成结果写入 `MangaPage.layout_spec`，供排版层消费；显式 layoutSpec 优先。
    """
    if not panels:
        return {"mode": page_size, "direction": reading_direction, "cells": []}

    vertical = page_size == "webtoon" or reading_direction == "vertical"
    cells: list[dict] = []
    cursor_y = 0.0

    for index, panel in enumerate(panels):
        shape = panel.get("shape", "rect")
        w, h = _SHAPE_SIZE.get(shape, (1.0, 1.0))
        hook = panel.get("hook")
        # 阅读节奏：反转/悬念前加大留白，给读者一个呼吸点
        if hook in ("reversal", "cliffhanger"):
            cursor_y += 0.35
        if vertical:
            cell = {
                "panelId": panel.get("id"),
                "order": panel.get("order", index),
                "shape": shape,
                "x": 0.0,
                "y": round(cursor_y, 3),
                "w": 1.0,
                "h": h,
            }
            cursor_y += h
        else:
            # 页漫：偶数列靠左、奇数列靠右，避免整齐网格的呆板感
            col = 0.0 if index % 2 == 0 else round(1.0 - w, 3)
            cell = {
                "panelId": panel.get("id"),
                "order": panel.get("order", index),
                "shape": shape,
                "x": col,
                "y": round(cursor_y, 3),
                "w": w,
                "h": h,
            }
            cursor_y += h if index % 2 else 0.0

        # 节奏节点：显式标记卡点（留白已计入 y），供排版层识别「反转前留白」
        if hook and hook != "none":
            cell["rhythm"] = hook
        cells.append(cell)

    return {
        "mode": "webtoon" if vertical else "page",
        "direction": reading_direction,
        "cells": cells,
    }


def _build_panel_prompt(story_bible: dict, panel: dict, control_supported: bool = True) -> str:
    """FR-10A.2 / FR-12.3：画格提示词 = 画风前缀 + 画风 + 角色锚点 + 视觉描述 + 景别/气泡类型。

    与短剧 keyframe 的 _build_prompt 对齐：从 StoryBible 注入本格角色的
    appearance/costume（跨格一致性核心），禁止逐格独立描述角色外观。
    """
    bible = story_bible
    style = bible.get("style", "")
    parts: list[str] = []

    prefix = prompt_prefix_for(style) if style else None
    if prefix:
        parts.append(prefix)
    parts.append(style)

    # 场景锚点：StoryBible.locations 描述 + 参考图（FR-10A.2）
    location_id = panel.get("locationId")
    if location_id:
        location = next(
            (loc for loc in (bible.get("locations") or []) if loc.get("id") == location_id),
            None,
        )
        if location and location.get("description"):
            parts.append(f"场景「{location.get('name', '')}」：{location['description']}")

    # 角色锚点：本格绑定的角色（panel.characterIds），未指定则用 StoryBible 全体角色
    char_ids = panel.get("characterIds") or []
    characters = bible.get("characters") or []
    char_by_id = {c.get("id"): c for c in characters}
    targets = [char_by_id[cid] for cid in char_ids if cid in char_by_id] if char_ids else characters
    for char in targets:
        name = char.get("name", "")
        appearance = char.get("appearance", "")
        costume = char.get("costume", "")
        if appearance or costume:
            parts.append(f"角色「{name}」：{appearance}，{costume}")

    parts.append(panel.get("visualPrompt", ""))
    if panel.get("shotSize"):
        parts.append(f"景别：{panel['shotSize']}")
    if panel.get("hook"):
        parts.append(f"卡点：{panel['hook']}")
    if panel.get("bubbleType"):
        parts.append(f"气泡：{panel['bubbleType']}")

    # 构图留白（P1）：为气泡/字幕预留空白，避免文字压住画面主体
    anchor = panel.get("bubbleAnchor")
    if anchor:
        parts.append(f"构图留白：{anchor} 区域留空供对白气泡使用")
    hint = panel.get("layoutHint") or {}
    if hint.get("negativeSpace"):
        parts.append(f"留白要求：{hint['negativeSpace']}")

    # P2：ControlNet 控制仅在协议支持时注入提示词；不支持时由调用方降级并记录
    control = panel.get("control")
    if control and control_supported:
        parts.append(f"控制参考：{control.get('mode', 'sketch')}（草图/骨架/深度控制）")

    return "，".join(p for p in parts if p)


async def _panel_ref_images(session, story_bible: dict, panel: dict) -> list[str]:
    """FR-10A.2：本格锚点 = StoryBible 定妆照 + 已生成的身份板/三视图。

    画格未指定 characterIds 时沿用旧行为：以 StoryBible 全体角色为范围。
    """
    char_ids = panel.get("characterIds") or [
        c.get("id") for c in (story_bible.get("characters") or []) if c.get("id")
    ]
    return await resolve_reference_images(
        session,
        char_ids,
        story_bible,
        location_ids=[panel["locationId"]] if panel.get("locationId") else [],
    )


async def generate_panels(spec_id: str, protocol_id: str | None = None) -> list[dict]:
    """逐格生成图片（复用 mock image port，落 MangaPanel）。

    protocolId 可选：用于判定 ControlNet 能力；未指定时以 mock 图像端口声明为准。

    幂等：同一 spec 重复调用时复用已存在的页面/画格行，只补生成缺失的画格；
    始终按脚本顺序返回全部画格，避免固定 id 重复插入触发 UNIQUE 冲突。
    """
    async with get_session() as session:
        spec = await session.get(SpecVersion, spec_id)
        if spec is None:
            raise MangaError(f"spec '{spec_id}' not found")
        if spec.status != "APPROVED":
            raise MangaError(f"spec '{spec_id}' must be APPROVED")
        if not spec.panel_script_json:
            if spec.kind == "drama":
                raise MangaError(
                    f"spec '{spec_id}' 是短剧规格（kind=drama），只有 shotList、没有 panelScript；"
                    "请走短剧产线（/specs/{id}/keyframes），或新建 kind=manga 规格后再生成画格"
                )
            raise MangaError(f"spec '{spec_id}' has no panelScript")

        story_bible = spec.story_bible_json
        pages = spec.panel_script_json.get("pages", [])
        results: list[dict] = []
        supports_control = _control_support(protocol_id)
        # FR-12.3：画风预设负面词随每个画格生成请求下发（自由文本画风为 None）
        style = story_bible.get("style", "")
        negative_prompt = negative_prompt_for(style) if style else None

        for page in pages:
            page_id = page.get("id")
            if not page_id:
                continue
            panels = page.get("panels", [])
            page_row_id = f"{spec_id}:{page_id}"

            # 幂等：页面行已存在则复用，不再插入固定 id（否则重复调用触发 UNIQUE 冲突）
            page_row = await session.get(MangaPageRow, page_row_id)
            if page_row is None:
                # 智能分格（P1）：显式 layoutSpec 优先，缺失时按形状/顺序自动生成错落布局
                layout_spec = page.get("layoutSpec") or auto_layout(
                    panels,
                    page_size=spec.panel_script_json.get("pageSize", "a4"),
                    reading_direction=spec.panel_script_json.get("readingDirection", "ltr"),
                )
                page_row = MangaPageRow(
                    id=page_row_id,
                    project_id=spec.project_id,
                    page_index=page.get("index", 0),
                    layout_spec=layout_spec,
                    status="generating",
                    created_at=_now(),
                )
                session.add(page_row)
                await session.commit()

            # 已生成的画格直接复用，只补生成缺失的画格（按脚本顺序返回）
            existing = (
                await session.execute(
                    select(MangaPanelRow).where(MangaPanelRow.page_id == page_row_id)
                )
            ).scalars().all()
            existing_by_id = {row.id: row for row in existing}

            for panel in panels:
                panel_id = panel.get("id")
                if not panel_id:
                    continue
                row_id = f"{spec_id}:{page_id}:{panel_id}"
                if row_id in existing_by_id:
                    results.append(_panel_to_view(existing_by_id[row_id]))
                    continue
                control = _normalize_control(panel.get("control"))
                control_degrade = (
                    None
                    if not control or supports_control
                    else f"protocol '{protocol_id or 'default'}' does not support ControlNet; control ignored"
                )
                prompt = _build_panel_prompt(story_bible, panel, control_supported=supports_control)
                ref_images = await _panel_ref_images(session, story_bible, panel)
                idem_key = f"{row_id}:v1"
                req = _image_request(
                    prompt,
                    ref_images,
                    idem_key,
                    control=control if supports_control else None,
                    negative_prompt=negative_prompt,
                )
                port = get_port(ProviderRole.image, protocol_id)
                job, fallback_reason = await _submit_image_with_fallback(port, req)
                control_degrade = _merge_degrade_reasons(
                    control_degrade, fallback_reason, getattr(job, "degrade_reason", None)
                )

                row = MangaPanelRow(
                    id=row_id,
                    page_id=page_row.id,
                    order=panel.get("order", 0),
                    shape=panel.get("shape", "rect"),
                    visual_prompt=prompt,  # 存注入风格+角色锚点后的完整提示词（FR-5 一致性）
                    bubble_text=panel.get("bubbleText") or [],
                    shot_size=panel.get("shotSize"),
                    hook=panel.get("hook"),
                    negative_prompt=negative_prompt,
                    bubble_type=panel.get("bubbleType"),
                    bubble_position=panel.get("bubblePosition"),
                    layout_hint=panel.get("layoutHint"),
                    ref_images=ref_images,
                    control=control,
                    effects=panel.get("effects") or [],
                    location_id=panel.get("locationId"),
                    degrade_reason=control_degrade,
                    image_url=job.result_url,
                    approved_at=None,
                    created_at=_now(),
                )
                session.add(row)
                results.append(_panel_to_view(row))
                await session.commit()

            # 页面所有画格就绪后标记完成（修复状态长期停留在 generating）
            if page_row.status != "done":
                page_row.status = "done"
                await session.commit()

        return results


async def approve_panel(panel_id: str) -> dict:
    """逐格强制确认：通过（FR-10A.3）。"""
    async with get_session() as session:
        panel = await session.get(MangaPanelRow, panel_id)
        if panel is None:
            raise MangaError(f"panel '{panel_id}' not found")
        if panel.approved_at is not None:
            return _panel_to_view(panel)  # 幂等
        panel.approved_at = _now()
        await session.commit()
        return _panel_to_view(panel)


async def reject_panel(panel_id: str, reason: str) -> dict:
    """逐格强制确认：驳回（记录原因）。"""
    if not reason or not reason.strip():
        raise MangaError("reject reason must not be empty")
    async with get_session() as session:
        panel = await session.get(MangaPanelRow, panel_id)
        if panel is None:
            raise MangaError(f"panel '{panel_id}' not found")
        # 驳回通过重绘体现：本实现记录后等待重绘，简单起见清空 image_url 标记待重绘
        if panel.approved_at is not None:
            raise MangaError(f"panel '{panel_id}' already approved")
        panel.image_url = None  # 标记待重绘
        await session.commit()
        return _panel_to_view(panel)


async def regenerate_panel(
    panel_id: str,
    mask_image_url: str | None = None,
    mask_mode: MaskMode = MaskMode.replace,
    protocol_id: str | None = None,
) -> dict:
    """重绘被驳回的画格（FR-10A.3 / FR-13）。

    - 无 mask：整图重绘（沿用旧行为）。
    - 有 mask：优先走 InpaintPort 局部重绘；协议不支持 `supportsInpainting`
      时降级整图重绘并记 `degradeReason`（FR-13.3）。
    均需重新逐格确认。
    """
    async with get_session() as session:
        panel = await session.get(MangaPanelRow, panel_id)
        if panel is None:
            raise MangaError(f"panel '{panel_id}' not found")
        if panel.approved_at is not None:
            raise MangaError(f"panel '{panel_id}' already approved")

        prompt = panel.visual_prompt
        ref_images = list(panel.ref_images or [])
        negative_prompt = panel.negative_prompt  # 重绘沿用同一画风负面词
        inpaint_degrade: str | None = None
        port = get_port(ProviderRole.image, protocol_id)
        mode = "full"

        if mask_image_url:
            descriptor = protocol_registry.get(protocol_id) if protocol_id else None
            supports_inpaint = (
                descriptor.capabilities.supports_inpainting is True
                if descriptor is not None else
                port.capabilities().supports_inpainting is True
            )
            if supports_inpaint:
                req = InpaintRequest(
                    sourceImageUrl=panel.image_url or "",
                    maskImageUrl=mask_image_url,
                    prompt=prompt,
                    negativePrompt=negative_prompt,
                    maskMode=mask_mode,
                    refImages=ref_images,
                    idemKey=f"{panel_id}:inpaint",
                )
                if port_provider_id(port) == "mock":
                    port = mock_inpaint_port  # mock 保留独立 inpaint 端口，便于冒烟
                job, fallback_reason = await _submit_image_with_fallback(port, req)
                inpaint_degrade = _merge_degrade_reasons(inpaint_degrade, fallback_reason)
                mode = "inpaint"
            else:
                # FR-13.3：能力不支持 → 降级整图重绘并记录原因
                inpaint_degrade = (
                    f"protocol '{protocol_id or 'default'}' does not support inpainting; "
                    "fell back to full redraw"
                )

        # P2：ControlNet 能力判定，不受支持时整图重绘忽略 control 并记录
        control = _normalize_control(panel.control)
        supports_control = _control_support(protocol_id)
        control_degrade = (
            None
            if not control or supports_control
            else f"protocol '{protocol_id or 'default'}' does not support ControlNet; control ignored"
        )

        if mode == "full":
            req = _image_request(
                prompt,
                ref_images,
                f"{panel_id}:regenerate",
                control=control if supports_control else None,
                negative_prompt=negative_prompt,
            )
            job, fallback_reason = await _submit_image_with_fallback(port, req)
            control_degrade = _merge_degrade_reasons(control_degrade, fallback_reason)

        panel.image_url = job.result_url
        panel.regenerate_mode = mode
        panel.degrade_reason = _merge_degrade_reasons(
            inpaint_degrade, control_degrade, getattr(job, "degrade_reason", None)
        )
        panel.approved_at = None  # 重绘后需重新逐格确认
        await session.commit()
        return _panel_to_view(panel)


async def compose_pages(spec_id: str, format: str = "pdf", language: str | None = None) -> dict:
    """对已确认画格做气泡排版 + 导出（FR-10A.4/10A.5）。

    只排版已确认画格；未确认画格不出现（FR-10A 验收）。
    language 非空时取该语言气泡译文（FR-12.5），不改写源规格。
    """
    async with get_session() as session:
        spec = await session.get(SpecVersion, spec_id)
        if spec is None:
            raise MangaError(f"spec '{spec_id}' not found")
        if spec.status != "APPROVED":
            raise MangaError(f"spec '{spec_id}' must be APPROVED")

        pages = spec.panel_script_json.get("pages", [])
        # FR-12.5：目标语言译文不改写源规格，排版时覆盖气泡文本
        translation = await get_translation(spec_id, language) if language else None
        if language and translation is None:
            raise MangaError(
                f"no {language} translation for spec '{spec_id}'; generate translations first"
            )

        # 收集已确认画格（按 page/order）
        approved_panels: list[dict] = []
        for page in pages:
            page_id = page.get("id")
            for panel in page.get("panels", []):
                panel_id = panel.get("id")
                translated_bubbles = (
                    translation["panels"].get(panel_id) if translation else None
                )
                row_id = f"{spec_id}:{page_id}:{panel_id}"
                row = await session.get(MangaPanelRow, row_id)
                if row is not None and row.approved_at is not None and row.image_url:
                    layout = row.bubble_position or {"x": 0.5, "y": 0.85}
                    approved_panels.append({
                        "imageUrl": row.image_url,
                        "shape": row.shape,
                        "bubbleText": translated_bubbles or row.bubble_text,
                        "bubblePosition": layout,
                        "bubbleType": row.bubble_type,
                        "textBoxKind": _text_box_kind(row),
                        "effects": row.effects or [],  # P2：视觉特效送入排版层
                    })

        if not approved_panels:
            raise MangaError("no approved panels to compose")

        # 排版导出（mock layout）
        reading_direction = spec.panel_script_json.get("readingDirection", "ltr")
        page_size = spec.panel_script_json.get("pageSize", "a4")
        idem_key = f"{spec_id}:compose:{format}"
        layout_req = LayoutRequest(
            panels=[LayoutPanel(**p) for p in approved_panels],
            pageSize=page_size,
            readingDirection=reading_direction,
            format=format,
            idemKey=idem_key,
        )
        result = await compose_layout(layout_req)

        render_id = f"{spec_id}:compose:{format}"
        render = RenderJob(
            id=render_id,
            project_id=spec.project_id,
            kind="manga",
            status="done",
            output_url=result.output_url,
            created_at=_now(),
        )
        session.add(render)
        await session.commit()

        return {
            "renderJobId": render_id,
            "outputUrl": result.output_url,
            "format": result.format,
            "panelCount": len(approved_panels),
            "effectsApplied": result.effects_applied,  # P2：排版层实际消费的特效
            "textBoxesApplied": result.text_boxes_applied,  # 实际使用的文本框类型
            "language": language,
            "translationId": translation["id"] if translation else None,
        }


def _image_request(
    prompt: str,
    ref_images: list[str],
    idem_key: str,
    control: dict | None = None,
    negative_prompt: str | None = None,
) -> ImageGenerationRequest:
    """构造 ImageGenerationRequest：refImages 锚点 + 画风通用 negativePrompt。"""
    return ImageGenerationRequest(
        prompt=prompt,
        negativePrompt=negative_prompt,
        refImages=ref_images,
        aspectRatio="9:16",
        control=control,
        idemKey=idem_key,
    )


def _panel_to_view(row: MangaPanelRow) -> dict:
    return {
        "id": row.id,
        "pageId": row.page_id,
        "order": row.order,
        "shape": row.shape,
        "visualPrompt": row.visual_prompt,
        "bubbleText": row.bubble_text,
        "shotSize": row.shot_size,
        "hook": row.hook,
        "negativePrompt": row.negative_prompt,
        "bubbleType": row.bubble_type,
        "bubblePosition": row.bubble_position,
        "layoutHint": row.layout_hint,
        "refImages": list(row.ref_images or []),
        "locationId": row.location_id,
        "control": row.control,
        "effects": list(row.effects or []),
        "imageUrl": row.image_url,
        "regenerateMode": row.regenerate_mode,
        "degradeReason": row.degrade_reason,
        "approvedAt": row.approved_at,
    }
