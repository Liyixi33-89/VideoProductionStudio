"""多语种译配服务（FR-12.5，P2 可选）：对白/旁白译文生成与复用。

设计要点：
- 规格快照不可变（ADR-2）：译文不回写 shot_list_json / panel_script_json，
  而是落独立表 DialogueTranslation（spec_id + language 唯一）。
- 翻译侧当前为确定性 mock：常见台词走内置小词表，其余加 [lang] 前缀标记。
  接入真实翻译模型时只需替换 translate_text()，下游契约与链路不变。
- 短剧合成（SRT/TTS）与动漫排版（气泡文本）按需取用译文。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from ...db import get_session
from ...models import DialogueTranslation, SpecVersion


class TranslationError(ValueError):
    """译配失败：规格不存在/语言不支持/规格类型不匹配。"""


SUPPORTED_LANGUAGES: dict[str, str] = {
    "en": "English",
    "ja": "日本語",
    "ko": "한국어",
}

# 演示词表：命中则给可读译文，未命中给确定性占位（真实模型接入后替换）
_MOCK_GLOSSARY: dict[str, dict[str, str]] = {
    "en": {"你好": "Hello", "再见": "Goodbye", "哗啦——": "Whoosh—", "轰": "Boom"},
    "ja": {"你好": "こんにちは", "再见": "さようなら", "哗啦——": "ざわ——", "轰": "ドーン"},
    "ko": {"你好": "안녕하세요", "再见": "안녕히 가세요"},
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_language(language: str) -> str:
    """规范化并校验目标语言；非法语言拒绝（不静默跳过）。"""
    normalized = (language or "").strip().lower()
    if normalized not in SUPPORTED_LANGUAGES:
        supported = ", ".join(sorted(SUPPORTED_LANGUAGES))
        raise TranslationError(f"unsupported language '{language}'; supported: {supported}")
    return normalized


def translate_text(text: str, language: str, source_language: str = "zh") -> str:
    """确定性 mock 翻译：词表命中给译文，否则加 [lang] 前缀占位。"""
    if not text:
        return text
    glossary = _MOCK_GLOSSARY.get(language, {})
    return glossary.get(text.strip(), f"[{language}] {text}")


async def generate_translations(
    spec_id: str,
    language: str,
    source_language: str = "zh",
) -> dict:
    """为一份规格生成目标语言译文（幂等：同语言重复生成覆盖同一行）。

    不修改源规格快照；短剧译 dialogue，动漫译 bubbleText。
    """
    target = validate_language(language)
    source = (source_language or "zh").strip().lower() or "zh"

    async with get_session() as session:
        spec = await session.get(SpecVersion, spec_id)
        if spec is None:
            raise TranslationError(f"spec '{spec_id}' not found")

        shots: dict[str, str] = {}
        panels: dict[str, list[str]] = {}
        if spec.kind == "drama":
            for shot in (spec.shot_list_json or {}).get("shots", []):
                dialogue = (shot.get("dialogue") or "").strip()
                if dialogue:
                    shots[shot["id"]] = translate_text(dialogue, target, source)
        elif spec.kind == "manga":
            for page in (spec.panel_script_json or {}).get("pages", []):
                for panel in page.get("panels", []):
                    bubbles = [translate_text(t, target, source) for t in panel.get("bubbleText") or []]
                    if bubbles:
                        panels[panel["id"]] = bubbles
        else:
            raise TranslationError(f"unsupported spec kind '{spec.kind}' for translation")

        row = await session.scalar(
            select(DialogueTranslation).where(
                DialogueTranslation.spec_id == spec_id,
                DialogueTranslation.language == target,
            )
        )
        if row is None:
            row = DialogueTranslation(
                id=f"{spec_id}:i18n:{target}",
                spec_id=spec_id,
                kind=spec.kind,
                language=target,
                source_language=source,
                shots=shots,
                panels=panels,
                created_at=_now(),
            )
            session.add(row)
        else:
            row.kind = spec.kind
            row.source_language = source
            row.shots = shots
            row.panels = panels
        await session.commit()
        return _translation_to_view(row)


async def get_translation(spec_id: str, language: str) -> dict | None:
    """按规格 + 语言读取译文视图；不存在返回 None。"""
    target = validate_language(language)
    async with get_session() as session:
        row = await session.scalar(
            select(DialogueTranslation).where(
                DialogueTranslation.spec_id == spec_id,
                DialogueTranslation.language == target,
            )
        )
        return _translation_to_view(row) if row is not None else None


async def list_translations(spec_id: str) -> list[dict]:
    """列出某规格已有的全部语言译文。"""
    async with get_session() as session:
        rows = (
            await session.execute(
                select(DialogueTranslation)
                .where(DialogueTranslation.spec_id == spec_id)
                .order_by(DialogueTranslation.language)
            )
        ).scalars().all()
        return [_translation_to_view(row) for row in rows]


def _translation_to_view(row: DialogueTranslation) -> dict:
    return {
        "id": row.id,
        "specId": row.spec_id,
        "kind": row.kind,
        "language": row.language,
        "sourceLanguage": row.source_language,
        "shots": dict(row.shots or {}),
        "panels": dict(row.panels or {}),
        "createdAt": row.created_at,
    }
