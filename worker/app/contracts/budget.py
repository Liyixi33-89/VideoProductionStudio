"""预算上限契约：用户自设、只做预估与记账，不触发扣费。"""

from __future__ import annotations

from pydantic import Field

from .protocols import StrictModel


class BudgetView(StrictModel):
    project_id: str = Field(alias="projectId")
    limit: float | None  # None = 未设上限
    spent: float
    currency: str
    exceeded: bool


class BudgetUpdateRequest(StrictModel):
    # 显式 null 表示取消上限；Zod 镜像见 shared/src/domain/budget.ts
    limit: float | None = Field(default=None, ge=0)


__all__ = ["BudgetUpdateRequest", "BudgetView"]
