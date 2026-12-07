"""跨实体一致性校验：剧情连贯性 + 系列锚点对齐（ADR-9）。

本模块是纯函数层：只接收已经取到的数据，不碰 DB、不 async、不依赖 service。
- DB 取数与「是否拒绝」由调用方（spec service）决定；
- Pydantic 只保证单个对象类型正确，保证不了「镜头引用的角色真的存在」这类关系规则。

剧情连贯性检查的是 LLM 最容易犯的关系错误：悬空引用、重复 id/顺序、顺序断裂。
系列锚点对齐把画风与身份板以系列级真相为准，避免跨集重抽身份板。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..contracts.spec import StoryBible


@dataclass(frozen=True)
class CoherenceReport:
    """一致性校验结果：consistent=False 时 issues 给出可读原因。"""

    consistent: bool
    issues: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return self.consistent


def _ids_of(items: Any, key: str = "id") -> set[str]:
    """从 dict 列表中收集指定字段的非空 id。"""
    if not isinstance(items, list):
        return set()
    return {
        str(item[key])
        for item in items
        if isinstance(item, dict) and item.get(key) not in (None, "")
    }


def _check_refs(
    refs: Any,
    valid_ids: set[str],
    label: str,
    issues: list[str],
) -> None:
    """检查一组引用是否都能在圣经实体中找到。"""
    if not isinstance(refs, list):
        return
    for ref in refs:
        if isinstance(ref, str) and ref and ref not in valid_ids:
            issues.append(f"{label}: 引用 '{ref}' 不在 storyBible 中")


def validate_draft_coherence(draft: dict, kind: str) -> CoherenceReport:
    """检查草稿的跨实体引用与叙事顺序（剧情连贯性）。

    输入是 camelCase wire 格式的草稿 dict（已通过 Draft 契约校验）。
    只报「关系错误」，不重复 Pydantic 已负责的类型校验；空角色/空场景
    在空草稿里是允许的，只有出现悬空引用才判为不一致。
    """
    issues: list[str] = []
    bible = draft.get("storyBible") or {}
    if not isinstance(bible, dict):
        return CoherenceReport(False, ["storyBible 不是对象"])

    char_ids = _ids_of(bible.get("characters"))
    loc_ids = _ids_of(bible.get("locations"))

    if kind == "drama":
        shots = (draft.get("shotList") or {}).get("shots")
        if not isinstance(shots, list):
            return CoherenceReport(False, ["shotList.shots 不是数组"])

        seen_ids: set[str] = set()
        orders: list[int] = []
        for shot in shots:
            if not isinstance(shot, dict):
                continue
            shot_id = str(shot.get("id") or "?")
            if shot_id in seen_ids:
                issues.append(f"shot '{shot_id}': id 重复")
            seen_ids.add(shot_id)

            order = shot.get("order")
            if isinstance(order, int):
                if order in orders:
                    issues.append(f"shot '{shot_id}': order {order} 重复")
                orders.append(order)

            location_id = shot.get("locationId")
            if isinstance(location_id, str) and location_id and location_id not in loc_ids:
                issues.append(
                    f"shot '{shot_id}': locationId '{location_id}' 不在 storyBible.locations"
                )
            _check_refs(shot.get("characterIds"), char_ids, f"shot '{shot_id}'", issues)

        if orders and sorted(orders) != list(range(len(orders))):
            issues.append(f"shot order 非连续：{sorted(orders)}，叙事顺序断裂")

    elif kind == "manga":
        pages = (draft.get("panelScript") or {}).get("pages")
        if not isinstance(pages, list):
            return CoherenceReport(False, ["panelScript.pages 不是数组"])

        seen_page_ids: set[str] = set()
        indexes: list[int] = []
        seen_panel_ids: set[str] = set()
        for page in pages:
            if not isinstance(page, dict):
                continue
            page_id = str(page.get("id") or "?")
            if page_id in seen_page_ids:
                issues.append(f"page '{page_id}': id 重复")
            seen_page_ids.add(page_id)

            index = page.get("index")
            if isinstance(index, int):
                if index in indexes:
                    issues.append(f"page '{page_id}': index {index} 重复")
                indexes.append(index)

            panels = page.get("panels")
            if not isinstance(panels, list):
                issues.append(f"page '{page_id}': panels 不是数组")
                continue
            for panel in panels:
                if not isinstance(panel, dict):
                    continue
                panel_id = str(panel.get("id") or "?")
                if panel_id in seen_panel_ids:
                    issues.append(f"panel '{panel_id}': id 重复")
                seen_panel_ids.add(panel_id)

                location_id = panel.get("locationId")
                if isinstance(location_id, str) and location_id and location_id not in loc_ids:
                    issues.append(
                        f"panel '{panel_id}': locationId '{location_id}' 不在 storyBible.locations"
                    )
                _check_refs(panel.get("characterIds"), char_ids, f"panel '{panel_id}'", issues)

        if indexes and sorted(indexes) != list(range(len(indexes))):
            issues.append(f"page index 非连续：{sorted(indexes)}，阅读顺序断裂")
    else:
        issues.append(f"未知产线类型 '{kind}'，无法校验剧情连贯性")

    return CoherenceReport(consistent=not issues, issues=issues)


def apply_series_anchors(bible: StoryBible, style: str, anchors: dict) -> CoherenceReport:
    """用系列级真相覆盖画风与身份板（ADR-9），就地修改 bible。

    `anchors` 由 service 层从 DB 取好传入（characters / locations / characterAssets）。
    优先级：角色锚点 referenceImageUrl > 角色资产 imageUrl；场景锚点 referenceImageUrl。
    未解析到参考图时保留 LLM/前端原值，并作为非阻断 issue 返回，由调用方决定是否提示。
    """
    bible.style = style

    char_by_id = {c.get("id"): c for c in (anchors.get("characters") or []) if isinstance(c, dict)}
    loc_by_id = {loc.get("id"): loc for loc in (anchors.get("locations") or []) if isinstance(loc, dict)}
    asset_by_char = {
        a["characterId"]: a.get("imageUrl")
        for a in (anchors.get("characterAssets") or [])
        if isinstance(a, dict) and a.get("characterId")
    }

    issues: list[str] = []
    for character in bible.characters:
        anchor = char_by_id.get(character.id) or {}
        image_url = anchor.get("referenceImageUrl") or asset_by_char.get(character.id)
        if image_url:
            character.reference_image_url = image_url
        else:
            issues.append(f"character '{character.id}': 系列锚点无参考图，保留原值")

    for location in bible.locations:
        anchor = loc_by_id.get(location.id) or {}
        if anchor.get("referenceImageUrl"):
            location.reference_image_url = anchor["referenceImageUrl"]
        else:
            issues.append(f"location '{location.id}': 系列锚点无参考图，保留原值")

    return CoherenceReport(consistent=not issues, issues=issues)


__all__ = ["CoherenceReport", "apply_series_anchors", "validate_draft_coherence"]
