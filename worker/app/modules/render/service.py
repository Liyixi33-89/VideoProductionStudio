"""真实排版渲染（Pillow）：把画格 + 气泡/文本框/特效绘制成 PNG / PDF。

与 mock 的 compose_layout 互补：mock 只回显契约，本模块真实绘制像素。
入口保持 LayoutRequest / LayoutResult 契约不变，替换 mock 时调用方零改动。

当前图片来源为 mock://asset URL，用确定性占位图代替真实下载；
provider 接入后只需替换 _panel_image() 的取图逻辑。
"""

from __future__ import annotations

import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ...contracts.protocols import LayoutRequest, LayoutResult

__all__ = ["render_layout"]

_FONT_CANDIDATES = (
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)

_PANEL_W = 790
_PANEL_H = 300
_MARGIN = 20
_GAP = 24


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in _FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _kind(value: object) -> str:
    """枚举或字符串统一成 wire 字符串。"""
    return getattr(value, "value", value)


def _panel_image(image_url: str) -> Image.Image:
    """取画格底图；mock:// 用确定性占位图，file:// 读本地文件。"""
    if image_url.startswith("file://"):
        return Image.open(image_url[7:]).convert("RGB").resize((_PANEL_W, _PANEL_H))
    img = Image.new("RGB", (_PANEL_W, _PANEL_H), (34, 40, 56))
    draw = ImageDraw.Draw(img)
    for x in range(-_PANEL_H, _PANEL_W, 28):
        draw.line((x, _PANEL_H, x + _PANEL_H, 0), fill=(46, 54, 74), width=2)
    draw.rectangle((2, 2, _PANEL_W - 3, _PANEL_H - 3), outline=(122, 142, 182), width=3)
    draw.text((14, 14), image_url[:60], font=_font(15), fill=(206, 216, 234))
    return img


def _wrap(text: str, max_width: int, font) -> list[str]:
    """按像素宽度折行（CJK 逐字，兼容中英混排）。"""
    lines: list[str] = []
    current = ""
    for ch in text:
        if ch == "\n":
            lines.append(current)
            current = ""
            continue
        trial = current + ch
        if current and font.getlength(trial) > max_width:
            lines.append(current)
            current = ch
        else:
            current = trial
    if current:
        lines.append(current)
    return lines or [""]


def _draw_concentration_lines(draw: ImageDraw.ImageDraw, size: tuple[int, int]) -> None:
    """集中线：从画面中心向四周放射。"""
    cx, cy = size[0] / 2, size[1] / 2
    import math

    for i in range(48):
        angle = 2 * math.pi * i / 48
        x = cx + math.cos(angle) * size[0]
        y = cy + math.sin(angle) * size[1]
        draw.line((cx, cy, x, y), fill=(248, 250, 255), width=2)


def _draw_speed_lines(draw: ImageDraw.ImageDraw, size: tuple[int, int]) -> None:
    """速度线：左上向右下的平行斜线。"""
    for offset in range(-size[1], size[0], 22):
        draw.line((offset, 0, offset + size[1], size[1]), fill=(228, 236, 255), width=3)


def _draw_sfx_sticker(draw: ImageDraw.ImageDraw, size: tuple[int, int], text: str) -> None:
    """拟声字贴纸：粗描边大字，置于画面中下部。"""
    font = _font(58)
    x = size[0] / 2 - font.getlength(text) / 2
    y = size[1] * 0.62
    draw.text(
        (x, y), text, font=font, fill=(255, 232, 64),
        stroke_width=4, stroke_fill=(24, 24, 24),
    )


def _draw_text_box(
    draw: ImageDraw.ImageDraw,
    kind: str,
    text: str,
    size: tuple[int, int],
) -> None:
    """按文本框类型绘制：对白气泡 / 旁白框 / 字幕条 / 拟声贴纸。"""
    font = _font(24)
    if kind == "sfx_sticker":
        _draw_sfx_sticker(draw, size, text)
        return

    lines = _wrap(text, _PANEL_W - 90, font)
    line_h = 32
    box_h = line_h * len(lines) + 24

    if kind == "subtitle_bar":
        y0 = size[1] - box_h - 8
        draw.rectangle((8, y0, size[0] - 8, size[1] - 8), fill=(12, 12, 16))
        fill = (255, 255, 255)
        x0 = 24
    elif kind == "narration_box":
        y0 = 8
        draw.rectangle((8, y0, size[0] - 8, y0 + box_h), fill=(246, 244, 232), outline=(48, 48, 48), width=2)
        fill = (24, 24, 24)
        x0 = 24
    else:  # dialogue_bubble 及未知类型兜底
        y0 = size[1] - box_h - 34
        draw.rounded_rectangle((16, y0, size[0] - 16, y0 + box_h), radius=16,
                               fill=(255, 255, 255), outline=(32, 32, 32), width=2)
        draw.polygon([(size[0] * 0.32, y0 + box_h - 2),
                      (size[0] * 0.38, y0 + box_h + 20),
                      (size[0] * 0.44, y0 + box_h - 2)], fill=(255, 255, 255))
        fill = (16, 16, 16)
        x0 = 36

    for index, line in enumerate(lines):
        draw.text((x0, y0 + 12 + index * line_h), line, font=font, fill=fill)


def render_layout(req: LayoutRequest, output_dir: str | Path) -> LayoutResult:
    """真实渲染：逐格取底图 → 绘制特效与文本框 → 拼页 → 保存 PNG/PDF。

    返回 LayoutResult，outputUrl 为写出的真实文件 file:// URL。
    effectsApplied / textBoxesApplied 只记录实际绘制过的类型（去重保序）。
    """
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    page_w = 830 if req.page_size == "webtoon" else 870
    per_col = 1 if req.page_size == "webtoon" else 1
    rows = max(1, len(req.panels) // per_col)
    page_h = max(1200, _MARGIN * 2 + rows * (_PANEL_H + _GAP))
    page = Image.new("RGB", (page_w, page_h), (246, 246, 248))

    effects_applied: list[str] = []
    text_boxes_applied: list[str] = []
    y = _MARGIN
    for panel in req.panels:
        image = _panel_image(panel.image_url)
        draw = ImageDraw.Draw(image)
        for effect in panel.effects:
            kind = _kind(effect.kind)
            if kind == "concentration_lines":
                _draw_concentration_lines(draw, image.size)
            elif kind == "speed_lines":
                _draw_speed_lines(draw, image.size)
            elif kind == "sfx_sticker":
                _draw_sfx_sticker(draw, image.size, effect.text or "")
            if kind not in effects_applied:
                effects_applied.append(kind)

        if panel.text_box_kind is not None and panel.bubble_text:
            kind = _kind(panel.text_box_kind)
            _draw_text_box(draw, kind, " ".join(panel.bubble_text), image.size)
            if kind not in text_boxes_applied:
                text_boxes_applied.append(kind)

        page.paste(image, ((page_w - _PANEL_W) // 2, y))
        y += _PANEL_H + _GAP

    safe_key = re.sub(r"[^A-Za-z0-9_.-]", "_", req.idem_key)
    ext = "pdf" if req.format == "pdf" else "png"
    out_path = out_dir / f"{safe_key}.{ext}"
    if ext == "pdf":
        page.save(out_path, "PDF", resolution=100.0)
    else:
        page.save(out_path, "PNG")

    return LayoutResult(
        outputUrl=out_path.resolve().as_uri(),
        format=req.format,
        effectsApplied=effects_applied,
        textBoxesApplied=text_boxes_applied,
    )


def render_layout_segments(
    req: LayoutRequest,
    output_dir: str | Path,
    panels_per_segment: int = 6,
) -> dict:
    """FR-18 长图分段导出：把长图按每段 N 个画格切片，边界不切气泡。

    每个画格是独立图片单元（含其气泡/特效绘制在同一画格内），切片按画格边界划分，
    天然不切断气泡（气泡绘制在单个画格内部，不会被跨段切割）。

    返回 { segments: [{index, outputUrl, panelStart, panelEnd}], totalPanels, panelsPerSegment }。
    """
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_key = re.sub(r"[^A-Za-z0-9_.-]", "_", req.idem_key)

    panels = req.panels
    total = len(panels)
    if total == 0:
        return {"segments": [], "totalPanels": 0, "panelsPerSegment": panels_per_segment}

    segments: list[dict] = []
    for seg_index, start in enumerate(range(0, total, panels_per_segment)):
        end = min(start + panels_per_segment, total)
        # 构造子请求：只含本段的画格
        sub_req = LayoutRequest(
            panels=panels[start:end],
            pageSize=req.page_size,
            readingDirection=req.reading_direction,
            format=req.format,
            idemKey=f"{req.idem_key}:seg{seg_index}",
        )
        result = render_layout(sub_req, out_dir)
        segments.append({
            "index": seg_index,
            "outputUrl": result.output_url,
            "panelStart": start,
            "panelEnd": end - 1,
        })

    return {
        "segments": segments,
        "totalPanels": total,
        "panelsPerSegment": panels_per_segment,
    }
