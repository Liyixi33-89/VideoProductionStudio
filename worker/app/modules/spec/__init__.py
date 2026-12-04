"""spec 模块：对话收敛、StoryBible、ShotList/PanelScript、版本快照的保存与校验。"""

from .llm import LLMConfig, LLMError, LLMOutputError, chat_json
from .service import (
    SpecCommitError,
    SpecStateError,
    SpecValidationError,
    approve_spec,
    commit_spec,
    dump_for_storage,
    generate_spec_draft,
    get_spec,
    list_specs,
    reject_spec,
    validate_panel_script,
    validate_shot_list,
    validate_story_bible,
)

__all__ = [
    "LLMConfig",
    "LLMError",
    "LLMOutputError",
    "SpecCommitError",
    "SpecStateError",
    "SpecValidationError",
    "approve_spec",
    "chat_json",
    "commit_spec",
    "dump_for_storage",
    "generate_spec_draft",
    "get_spec",
    "list_specs",
    "reject_spec",
    "validate_panel_script",
    "validate_shot_list",
    "validate_story_bible",
]
