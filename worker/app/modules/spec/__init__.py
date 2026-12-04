"""spec 模块：对话收敛、StoryBible、ShotList/PanelScript、版本快照的保存与校验。"""

from .service import (
    SpecCommitError,
    SpecValidationError,
    commit_spec,
    dump_for_storage,
    get_spec,
    list_specs,
    validate_panel_script,
    validate_shot_list,
    validate_story_bible,
)

__all__ = [
    "SpecCommitError",
    "SpecValidationError",
    "commit_spec",
    "dump_for_storage",
    "get_spec",
    "list_specs",
    "validate_panel_script",
    "validate_shot_list",
    "validate_story_bible",
]
