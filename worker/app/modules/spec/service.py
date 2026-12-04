"""规格保存服务：落库前用 Pydantic 契约强校验 StoryBible / ShotList / PanelScript。

问题背景：`SpecVersion` 表的 `story_bible_json` / `shot_list_json` / `panel_script_json`
列类型是 JSON，若不校验就会让 Shot 结构化字段（景别/运镜/卡点/情绪/追溯链/逐镜门）
退化为自由态，双端契约形同虚设。本模块在写入前执行强校验，非法即拒绝。

契约源是 contracts.spec 的 Pydantic 模型（对齐 TS 侧 Zod 镜像）。
"""

from __future__ import annotations

from pydantic import ValidationError

from ...contracts.spec import PanelScript, ShotList, StoryBible


class SpecValidationError(ValueError):
    """规格校验失败：携带字段级错误信息。"""


def validate_story_bible(payload: dict) -> StoryBible:
    """校验并返回 StoryBible 契约实例（失败抛 SpecValidationError）。"""
    return _validate(StoryBible, payload, "StoryBible")


def validate_shot_list(payload: dict) -> ShotList:
    """校验并返回 ShotList 契约实例（含每镜结构化字段）。"""
    return _validate(ShotList, payload, "ShotList")


def validate_panel_script(payload: dict) -> PanelScript:
    """校验并返回 PanelScript 契约实例（含逐格字段）。"""
    return _validate(PanelScript, payload, "PanelScript")


def _validate(model: type, payload: dict, name: str):
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        # 收敛为可读错误，避免把 pydantic 内部堆栈泄露到调用方
        raise SpecValidationError(f"{name} 校验失败：{exc}") from exc


def dump_for_storage(instance) -> dict:
    """契约实例 → 落库 JSON（camelCase wire 格式，与 TS 侧一致）。"""
    return instance.model_dump(mode="json", by_alias=True)
