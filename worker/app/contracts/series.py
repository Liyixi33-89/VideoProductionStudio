"""系列化生产请求契约（M6 / FR-12）：Pydantic 源，TS Zod 镜像在 shared/src/domain/spec.ts。"""

from __future__ import annotations

from pydantic import Field

from .protocols import StrictModel
from .spec import PropKind


class SeriesCreateRequest(StrictModel):
    title: str = Field(min_length=1)
    genre: str = ""
    style: str = Field(min_length=1)  # VisualStyle 预设 id 或自由文本；作为全系列统一画风


class EpisodeCreateRequest(StrictModel):
    index: int = Field(ge=0)
    title: str = Field(min_length=1)
    synopsis: str = ""


class PropCreateRequest(StrictModel):
    kind: PropKind
    name: str = Field(min_length=1)
    description: str = ""
    reference_image_url: str | None = Field(default=None, alias="referenceImageUrl")
    tags: list[str] = Field(default_factory=list)


class BatchActionRequest(StrictModel):
    action: str = Field(pattern="^(generate|export)$")
    # FR-12.4：按集多比例输出规格（导出清单与产物约定）
    aspect_ratio: str = Field(default="16:9", alias="aspectRatio", pattern="^(16:9|9:16)$")


__all__ = [
    "BatchActionRequest",
    "EpisodeCreateRequest",
    "PropCreateRequest",
    "SeriesCreateRequest",
]
