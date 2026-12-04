import { z } from 'zod';

// M5 预算上限：Pydantic 源在 worker/app/contracts/budget.py，此处为 TS 侧 Zod 镜像。
// 预算只做预估与提示，不触发扣费；limit=null 表示未设上限（默认关闭）。

export const BudgetViewSchema = z.object({
  projectId: z.string(),
  limit: z.number().nonnegative().nullable(),
  spent: z.number().nonnegative(),
  currency: z.string(),
  exceeded: z.boolean(),
});

export const BudgetUpdateRequestSchema = z.object({
  // 显式 null 表示取消上限；缺省等价于不设上限
  limit: z.number().nonnegative().nullable().default(null),
});

export type BudgetView = z.infer<typeof BudgetViewSchema>;
export type BudgetUpdateRequest = z.infer<typeof BudgetUpdateRequestSchema>;
