"""业务规则校验层（validators）：判断生成结果是否符合业务规则。

分层职责（与 Pydantic / Instructor 区分）：
- Pydantic 契约（`app/contracts/`）：规定数据「长什么样」。
- Instructor（`modules/spec/llm.py`）：让 LLM「尽可能」按规定生成。
- 本层 validators：判断生成结果是否符合「业务逻辑」，并在入库前做规范化。

结构化输出 ≠ 业务合规：人物一致性、剧情连贯、枚举语义不能指望 LLM 自觉遵守。
本层覆盖范围：
- `enums.py`：枚举语义归一化（shape 别名映射等）；
- `normalizers.py`：入库前规范化（服务端元数据注入、类型纠偏）；
- `coherence.py`：跨实体一致性——剧情连贯性（引用可追溯、id/顺序不重复不断裂）
  与系列锚点对齐（ADR-9，画风/身份板以系列级真相为准）。

边界：本层函数均为同步纯逻辑，不碰 DB、不 async；DB 取数与「是否拒绝」
由调用方（spec service）决定，`CoherenceReport` 只负责给出结构化结论。
"""

from .coherence import CoherenceReport, apply_series_anchors, validate_draft_coherence
from .enums import SHAPE_ALIASES, normalize_panel_shape
from .normalizers import (
    inject_panel_script_meta,
    inject_shot_list_meta,
    inject_story_bible_meta,
    normalize_panel_script,
)

__all__ = [
    "CoherenceReport",
    "SHAPE_ALIASES",
    "apply_series_anchors",
    "inject_panel_script_meta",
    "inject_shot_list_meta",
    "inject_story_bible_meta",
    "normalize_panel_script",
    "normalize_panel_shape",
    "validate_draft_coherence",
]
