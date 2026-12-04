"""预算上限服务（M5）：设置/查询项目预算，按消耗账本汇总已花费。

预算只做预估与提示，不触发任何扣费；超限写入 `budget.exceeded` 的前置条件
由本服务的 `exceeded` 字段提供给上层流程使用。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from ...contracts.budget import BudgetView
from ...db import get_session
from ...models import CostLedger, VideoProject


class BudgetError(ValueError):
    """预算参数非法。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _spent(project_id: str) -> tuple[float, str]:
    async with get_session() as session:
        rows = (
            await session.execute(
                select(CostLedger).where(CostLedger.project_id == project_id)
            )
        ).scalars().all()
    spent = sum(float(row.actual if row.actual is not None else row.estimated) for row in rows)
    currency = next((row.currency for row in rows if row.currency), "USD")
    return spent, currency


async def get_budget(project_id: str) -> BudgetView:
    """读取预算；项目不存在时返回「未设置」视图，便于 UI 首次进入。"""
    async with get_session() as session:
        project = await session.get(VideoProject, project_id)
        limit = float(project.budget_limit) if project and project.budget_limit is not None else None
    spent, currency = await _spent(project_id)
    return BudgetView(
        projectId=project_id,
        limit=limit,
        spent=spent,
        currency=currency,
        exceeded=limit is not None and spent > limit,
    )


async def set_budget(project_id: str, limit: float | None) -> BudgetView:
    """设置/取消预算；项目不存在时创建一个 DRAFTING 占位项目。"""
    if limit is not None and (limit < 0 or limit != limit or limit == float("inf")):
        raise BudgetError("limit must be a non-negative finite number or null")

    async with get_session() as session:
        project = await session.get(VideoProject, project_id)
        if project is None:
            now = _now()
            project = VideoProject(
                id=project_id,
                source_text="",
                status="DRAFTING",
                budget_limit=limit,
                created_at=now,
                updated_at=now,
            )
            session.add(project)
        else:
            project.budget_limit = limit
            project.updated_at = _now()
        await session.commit()
    return await get_budget(project_id)


__all__ = ["BudgetError", "get_budget", "set_budget"]
