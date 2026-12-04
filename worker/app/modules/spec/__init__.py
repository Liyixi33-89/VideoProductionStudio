"""spec 模块：对话收敛、StoryBible、ShotList/PanelScript、版本快照的保存与校验。"""

from .service import (
    SpecCommitError,
    SpecStateError,
    SpecValidationError,
    approve_spec,
    commit_spec,
    dump_for_storage,
    get_spec,
    list_specs,
    reject_spec,
    validate_panel_script,
    validate_shot_list,
    validate_story_bible,
)

__all__ = [
    "SpecCommitError",
    "SpecStateError",
    "SpecValidationError",
    "approve_spec",
    "commit_spec",
    "dump_for_storage",
    "get_spec",
    "list_specs",
    "reject_spec",
    "validate_panel_script",
    "validate_shot_list",
    "validate_story_bible",
]
