"""spec 模块：对话收敛、StoryBible、ShotList/PanelScript、版本快照的保存校验。"""

from .service import (
    SpecValidationError,
    dump_for_storage,
    validate_panel_script,
    validate_shot_list,
    validate_story_bible,
)

__all__ = [
    "SpecValidationError",
    "dump_for_storage",
    "validate_panel_script",
    "validate_shot_list",
    "validate_story_bible",
]
