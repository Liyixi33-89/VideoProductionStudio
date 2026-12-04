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

from sqlalchemy import select

from ...contracts.protocols import ImageGenerationRequest, LayoutPanel, LayoutRequest
from ...db import get_session
from ...models import MangaPage as MangaPageRow
from ...models import MangaPanel as MangaPanelRow
from ...models import RenderJob, SpecVersion
from ..protocols.mock import compose_layout, mock_image_port
from ..style.presets import prompt_prefix_for


class MangaError(ValueError):
    """动漫产线失败：规格不存在/未审批/无 panelScript/状态非法。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _build_panel_prompt(story_bible: dict, panel: dict) -> str:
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
    if panel.get("bubbleType"):
        parts.append(f"气泡：{panel['bubbleType']}")

    return "，".join(p for p in parts if p)


def _panel_ref_images(story_bible: dict, panel: dict) -> list[str]:
    """FR-10A.2：本格角色的定妆照（referenceImageUrl）作为锚点参考图。"""
    char_ids = panel.get("characterIds") or []
    characters = story_bible.get("characters") or []
    char_by_id = {c.get("id"): c for c in characters}
    targets = [char_by_id[cid] for cid in char_ids if cid in char_by_id] if char_ids else characters
    return [c["referenceImageUrl"] for c in targets if c.get("referenceImageUrl")]


async def generate_panels(spec_id: str) -> list[dict]:
    """逐格生成图片（复用 mock image port，落 MangaPanel）。"""
    async with get_session() as session:
        spec = await session.get(SpecVersion, spec_id)
        if spec is None:
            raise MangaError(f"spec '{spec_id}' not found")
        if spec.status != "APPROVED":
            raise MangaError(f"spec '{spec_id}' must be APPROVED")
        if not spec.panel_script_json:
            raise MangaError(f"spec '{spec_id}' has no panelScript")

        story_bible = spec.story_bible_json
        pages = spec.panel_script_json.get("pages", [])
        results: list[dict] = []

        for page in pages:
            page_id = page.get("id")
            if not page_id:
                continue
            # 建页面行
            page_row = MangaPageRow(
                id=f"{spec_id}:{page_id}",
                project_id=spec.project_id,
                page_index=page.get("index", 0),
                layout_spec=page.get("layoutSpec") or {},
                status="generating",
                created_at=_now(),
            )
            session.add(page_row)
            await session.commit()

            panels = page.get("panels", [])
            for panel in panels:
                panel_id = panel.get("id")
                if not panel_id:
                    continue
                prompt = _build_panel_prompt(story_bible, panel)
                ref_images = _panel_ref_images(story_bible, panel)
                idem_key = f"{spec_id}:{page_id}:{panel_id}:v1"
                req = _image_request(prompt, ref_images, idem_key)
                job = await mock_image_port.submit(req)
                await mock_image_port.poll(job.job_id)
                job = await mock_image_port.poll(job.job_id)
                if job.status.value != "done":
                    raise MangaError(f"panel generation failed for '{panel_id}': {job.status.value}")

                row = MangaPanelRow(
                    id=f"{spec_id}:{page_id}:{panel_id}",
                    page_id=page_row.id,
                    order=panel.get("order", 0),
                    shape=panel.get("shape", "rect"),
                    visual_prompt=prompt,  # 存注入风格+角色锚点后的完整提示词（FR-5 一致性）
                    bubble_text=panel.get("bubbleText") or [],
                    shot_size=panel.get("shotSize"),
                    bubble_type=panel.get("bubbleType"),
                    ref_images=ref_images,
                    image_url=job.result_url,
                    approved_at=None,
                    created_at=_now(),
                )
                session.add(row)
                results.append(_panel_to_view(row))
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


async def regenerate_panel(panel_id: str) -> dict:
    """重绘一个被驳回的画格（恢复 image_url，等待再次逐格确认）。"""
    async with get_session() as session:
        panel = await session.get(MangaPanelRow, panel_id)
        if panel is None:
            raise MangaError(f"panel '{panel_id}' not found")
        if panel.approved_at is not None:
            raise MangaError(f"panel '{panel_id}' already approved")

        # 重绘沿用已注入的完整提示词 + 已落库的角色锚点参考图（跨格一致性）
        idem_key = f"{panel_id}:regenerate"
        req = _image_request(panel.visual_prompt, list(panel.ref_images or []), idem_key)
        job = await mock_image_port.submit(req)
        await mock_image_port.poll(job.job_id)
        job = await mock_image_port.poll(job.job_id)
        if job.status.value != "done":
            raise MangaError(f"panel regeneration failed: {job.status.value}")

        panel.image_url = job.result_url
        panel.approved_at = None  # 重绘后需重新逐格确认
        await session.commit()
        return _panel_to_view(panel)


async def compose_pages(spec_id: str, format: str = "pdf") -> dict:
    """对已确认画格做气泡排版 + 导出（FR-10A.4/10A.5）。

    只排版已确认画格；未确认画格不出现（FR-10A 验收）。
    """
    async with get_session() as session:
        spec = await session.get(SpecVersion, spec_id)
        if spec is None:
            raise MangaError(f"spec '{spec_id}' not found")
        if spec.status != "APPROVED":
            raise MangaError(f"spec '{spec_id}' must be APPROVED")

        pages = spec.panel_script_json.get("pages", [])
        # 收集已确认画格（按 page/order）
        approved_panels: list[dict] = []
        for page in pages:
            page_id = page.get("id")
            for panel in page.get("panels", []):
                panel_id = panel.get("id")
                row_id = f"{spec_id}:{page_id}:{panel_id}"
                row = await session.get(MangaPanelRow, row_id)
                if row is not None and row.approved_at is not None and row.image_url:
                    approved_panels.append({
                        "imageUrl": row.image_url,
                        "shape": row.shape,
                        "bubbleText": row.bubble_text,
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
        }


def _image_request(prompt: str, ref_images: list[str], idem_key: str) -> ImageGenerationRequest:
    """构造 ImageGenerationRequest：refImages 携带角色定妆照锚点（FR-10A.2）。"""
    return ImageGenerationRequest(
        prompt=prompt,
        refImages=ref_images,
        aspectRatio="9:16",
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
        "bubbleType": row.bubble_type,
        "refImages": list(row.ref_images or []),
        "imageUrl": row.image_url,
        "approvedAt": row.approved_at,
    }
