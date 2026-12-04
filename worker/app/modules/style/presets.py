"""内置画风预设库（P2）：一次内置多家，均为可编辑模板。

StoryBible.style 可引用这些预设的 id 保证全系列视觉调性一致（FR-12.3）。
prompt_prefix 在生成提示词前统一注入，negative_prompt 作为该画风的通用负面词。
"""

from __future__ import annotations

from ...contracts.spec import VisualStyle

__all__ = [
    "BUILTIN_STYLES",
    "get_style",
    "list_builtin_styles",
    "prompt_prefix_for",
    "negative_prompt_for",
]

BUILTIN_STYLES: list[VisualStyle] = [
    VisualStyle(
        id="anime-clean",
        name="日漫·清透",
        kind="anime",
        description="线条干净、色彩明亮的日系动画风",
        promptPrefix="anime style, clean lineart, vibrant colors, cel shading",
        negativePrompt="photorealistic, 3d render, grainy, blurry",
    ),
    VisualStyle(
        id="manhwa-webtoon",
        name="韩漫·网漫",
        kind="manhwa",
        description="高对比、精致五官的韩国网漫风",
        promptPrefix="manhwa style, webtoon, high contrast, detailed eyes, soft gradient shading",
        negativePrompt="photorealistic, flat colors, western cartoon",
    ),
    VisualStyle(
        id="guofeng-ink",
        name="国风·水墨",
        kind="guofeng",
        description="水墨晕染、留白意境的中国古典风",
        promptPrefix="chinese ink painting style, guofeng, watercolor wash, elegant brushwork, negative space",
        negativePrompt="photorealistic, 3d render, western style",
    ),
    VisualStyle(
        id="guofeng-ancient",
        name="国风·古装",
        kind="guofeng",
        description="古装、工笔、华丽服饰的国风",
        promptPrefix="chinese ancient costume, guofeng, gongbi style, ornate details, cinematic lighting",
        negativePrompt="modern clothing, photorealistic",
    ),
    VisualStyle(
        id="realistic3d-animation",
        name="3D 动画",
        kind="realistic3d",
        description="接近电影级的三维动画质感",
        promptPrefix="3d animation, pixar-style, subsurface scattering, cinematic, volumetric lighting",
        negativePrompt="2d, flat, sketch, anime",
    ),
    VisualStyle(
        id="cyberpunk-neon",
        name="赛博朋克",
        kind="cyberpunk",
        description="霓虹、暗色、高对比的赛博朋克风",
        promptPrefix="cyberpunk, neon lights, dark atmosphere, high contrast, futuristic city",
        negativePrompt="natural daylight, pastoral, pastel",
    ),
    VisualStyle(
        id="watercolor-story",
        name="水彩·绘本",
        kind="watercolor",
        description="柔和水彩、绘本叙事风",
        promptPrefix="watercolor illustration, storybook, soft edges, warm palette",
        negativePrompt="photorealistic, sharp lines, 3d render",
    ),
    VisualStyle(
        id="chibi-cute",
        name="Q版·萌系",
        kind="chibi",
        description="大头 Q 版、可爱夸张比例",
        promptPrefix="chibi, super deformed, cute, exaggerated proportions, kawaii",
        negativePrompt="realistic proportions, photorealistic",
    ),
]


def list_builtin_styles() -> list[VisualStyle]:
    return list(BUILTIN_STYLES)


def get_style(style_id: str) -> VisualStyle | None:
    for style in BUILTIN_STYLES:
        if style.id == style_id:
            return style
    return None


def prompt_prefix_for(style: str) -> str | None:
    """StoryBible.style 为预设 id 时返回 promptPrefix；自由文本返回 None（FR-12.3）。

    设计：生成侧只认预设 id，不解析自由文本画风，避免把"国风"这类自然语言
    当成预设 id 误匹配。自由文本仍原样进入提示词，保持向后兼容。
    """
    preset = get_style(style.strip())
    return preset.prompt_prefix if preset is not None else None


def negative_prompt_for(style: str) -> str | None:
    """StoryBible.style 为预设 id 时返回 negativePrompt；自由文本返回 None。

    与 prompt_prefix_for 同一判定口径：只认预设 id，避免把自然语言画风误匹配。
    自由文本画风保持兼容（不注入预设负面词）。
    """
    preset = get_style(style.strip())
    return preset.negative_prompt if preset is not None else None
