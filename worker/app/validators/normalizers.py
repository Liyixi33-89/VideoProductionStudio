"""入库前规范化：补齐服务端元数据字段 + 修正 LLM 松散输出。

元数据字段（id / projectId / version / bibleVersionId）属服务端职责，
前端与 LLM 草稿只提交业务内容，本模块在入库前统一注入。
"""

from __future__ import annotations

from .enums import normalize_panel_shape


def inject_story_bible_meta(story_bible: dict, project_id: str) -> dict:
    """补齐 StoryBible 服务端元数据字段（id/projectId/version）。"""
    return {
        "id": f"{project_id}:bible:1",
        "projectId": project_id,
        "version": 1,
        **story_bible,
    }


def inject_shot_list_meta(shot_list: dict, project_id: str) -> dict:
    """补齐 ShotList 服务端元数据字段。"""
    return {
        "id": f"{project_id}:shots:1",
        "projectId": project_id,
        "bibleVersionId": f"{project_id}:bible:1",
        "version": 1,
        **shot_list,
    }


def inject_panel_script_meta(panel_script: dict, project_id: str) -> dict:
    """补齐 PanelScript 服务端元数据字段，并做 LLM 松散输出规范化。"""
    with_meta = {
        "id": f"{project_id}:panels:1",
        "projectId": project_id,
        "bibleVersionId": f"{project_id}:bible:1",
        "version": 1,
        **panel_script,
    }
    return normalize_panel_script(with_meta, project_id)


def normalize_panel_script(panel_script: dict, project_id: str) -> dict:
    """对 manga 分格脚本做业务规范化。

    LLM 常见偏差：
    1. page 缺 projectId → 补齐；
    2. panel.shape 用别名（vertical/full_bleed…）或非法值 → 归一化；
    3. bubbleText 非 list → 置空 list；
    4. layoutSpec 是字符串描述 → 转 { description } 对象。
    """
    pages = panel_script.get("pages")
    if not isinstance(pages, list):
        return panel_script

    normalized_pages: list[dict] = []
    for page in pages:
        if not isinstance(page, dict):
            continue
        p = dict(page)
        p.setdefault("projectId", project_id)

        panels = p.get("panels")
        if isinstance(panels, list):
            norm_panels: list[dict] = []
            for panel in panels:
                if not isinstance(panel, dict):
                    continue
                np_ = dict(panel)
                np_["shape"] = normalize_panel_shape(np_.get("shape"))
                if not isinstance(np_.get("bubbleText"), list):
                    np_["bubbleText"] = []
                norm_panels.append(np_)
            p["panels"] = norm_panels

        if isinstance(p.get("layoutSpec"), str):
            p["layoutSpec"] = {"description": p["layoutSpec"]}

        normalized_pages.append(p)

    panel_script["pages"] = normalized_pages
    return panel_script


__all__ = [
    "inject_panel_script_meta",
    "inject_shot_list_meta",
    "inject_story_bible_meta",
    "normalize_panel_script",
]