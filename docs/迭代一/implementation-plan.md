# 迭代一实施计划

> 日期：2026-12-07
> 关联：`../docs/迭代一/prd.md`、`../docs/decisions.md`、`../docs/architecture.md`
> 定位：把迭代一 PRD 的 FR-14~22 + UI 规范重构拆解为可执行任务，标注实现顺序与验收门。

---

## 0. 总览

迭代一包含两条工作线，可并行：

| 工作线 | 内容 | 依赖 |
|--------|------|------|
| **A. UI 规范重构** | Tailwind + shadcn/ui + Apple 风格 token，全量重构 5 页 | 无后端依赖，先做 |
| **B. 功能深化** | FR-14~22（妆造/质检/适配/分段导出/缓存/任务状态/内容安全/一致性检测） | 依赖现有 worker 模块 |

---

## 1. 工作线 A：UI 规范重构

### 1.1 目标

把当前「原生 HTML + 内联 style」的 5 个页面，重构为 Tailwind + shadcn/ui 组件 + Apple HIG 设计 token 的统一视觉体系。

### 1.2 落地步骤（按序）

| 步骤 | 内容 | 产出 |
|------|------|------|
| A1 | 引入 Tailwind CSS v4 + 配置（`tailwind.config` 或 v4 CSS-first） | `tailwind.config.ts` / `index.css` |
| A2 | 建立 design tokens：颜色（浅/深两套）、字号、间距、圆角、阴影 | `styles/tokens.css` + Tailwind theme 扩展 |
| A3 | 落地 shadcn/ui 核心组件（Button / Input / Textarea / Select / Card / Table / Badge） | `components/ui/*` |
| A4 | 建立布局壳（AppShell：侧边导航 + 顶栏 + 内容区），替代各页手写的 `<Link>` 导航串 | `components/layout/*` |
| A5 | 重构 5 个页面（顺序见下） | `features/*` |
| A6 | 可访问性收口：focus 态、对比度、disabled 态、aria 标签 | 全局 |

### 1.3 页面重构顺序

| 序 | 页面 | 复杂度 | 说明 |
|----|------|--------|------|
| 1 | `WorkspacePage` | 低 | 样板页，先做验证 token 与组件 |
| 2 | `SpecPage` | 中 | 卡片 + 状态徽章 + 恢复区 |
| 3 | `RunsPage` | 中 | 表格 + 状态着色 |
| 4 | `SettingsPage` | 高 | 表单最密，拆卡片 + 分组 |
| 5 | `SeriesPage` | 高 | 表格 + 表单 + 报告卡片混排 |

### 1.4 Apple HIG 规范落地要点

参考 `apple-design-skill` 的 8 条设计原则 + 可访问性硬指标：

| 原则 | 落地 |
|------|------|
| 清晰/简洁 | 一屏一个主操作；辅助信息降噪为次要色 |
| 一致性 | 所有按钮/输入/卡片统一组件，禁用裸 HTML |
| 可访问性 | 对比度 ≥ 4.5:1；focus 可见；点击目标 ≥ 44pt |
| 深浅色 | token 双主题，跟随系统 |
| 反馈 | loading / error / success 统一反馈组件，不用散落 `<p>` |

### 1.5 验收门

- 5 页无内联 `style={{}}`（或仅用于一次性动态值）。
- 颜色/间距/字号全部来自 token。
- `pnpm typecheck` + `vite build` 通过。
- 键盘 Tab 可遍历所有交互元素，focus 可见。

---

## 2. 工作线 B：功能深化（FR-14~22）

### 2.1 任务拆解与依赖

| FR | 能力 | 涉及层 | 依赖 | 里程碑 |
|----|------|--------|------|--------|
| FR-14 | 角色妆造管理 | 契约 + ORM + 服务 + UI | 无 | I1 |
| FR-17 | 角色一致性检测 | 契约 + 服务 | FR-14 的 identity_profile | I1 |
| FR-15 | 局部视觉适配产品化 | 服务 + UI（编辑器） | 已有 adaptation 框架 | I2 |
| FR-16 | 质量检测系统 | 契约 + 服务 | 无 | I2 |
| FR-18 | 长图分段导出 | 服务 + 契约 | 已有 render 层 | I3 |
| FR-19 | 场景多状态维度 | 契约 + ORM | 无 | I3 |
| FR-20 | 生成缓存 | 服务 + 契约 | 已有 GenerationJob | I4 |
| FR-21 | 任务状态机补全 | 契约 + 服务 | 无 | I4 |
| FR-22 | 内容安全 | 服务 + 契约 | 无 | I4 |

### 2.2 里程碑

| 里程碑 | 交付 | 验收 |
|--------|------|------|
| I1 妆造与一致性 | FR-14 妆造分离、FR-17 一致性检测 | 换妆造不改身份；跨画格漂移可检出 |
| I2 适配与质量 | FR-15 适配产品化、FR-16 质量检测 | 局部修改不改未选区；质检输出分数+建议 |
| I3 长图与场景 | FR-18 分段导出、FR-19 场景多状态 | 超长图可分段；场景多状态参考图可用 |
| I4 成本与安全 | FR-20 缓存、FR-21 任务状态、FR-22 内容安全 | 缓存命中不扣费；限流进队列；违规拦截 |

### 2.3 每个 FR 的落地顺序（统一模式）

```
契约（Pydantic + Zod 双端）→ ORM/服务 → 路由 → 前端接线 → 测试 → 文档同步
```

契约是唯一真源，先冻结契约再动实现（延续 M1 的「协议冻结」纪律）。

---

## 3. 文档同步任务（本次先做）

| 项 | 目标文档 | 内容 |
|----|----------|------|
| 拍板项登记 | `decisions.md` | UI 选型（Tailwind + shadcn/ui + Apple token）、FR-14~22 是否立项、优先级确认 |
| 契约设计 | `architecture.md` | 妆造 `CharacterLook`、质检 `QualityReport`、缓存 `GenerationCache`、任务状态 `Queued/Retrying` 的契约与实体 |

---

## 4. 执行顺序建议

1. **先文档**：decisions 拍板 + architecture 契约（本文档配套任务）。
2. **再 UI 样板**：工作线 A 的 A1~A5 中先做 WorkspacePage 样板，验证 token。
3. **UI 全量**：推广到其余 4 页。
4. **功能 I1**：FR-14 + FR-17（妆造与一致性，最贴近产品差异化）。
5. **功能 I2~I4**：按里程碑推进。

---

## 5. 风险与边界

- **UI 重构不碰业务逻辑**：只改展示层，`lib/api.ts` 与后端契约不动。
- **契约冻结纪律**：FR 契约先冻结再实现，避免重复 M1 的「文档 vs 代码漂移」。
- **组件库零运行时依赖**：shadcn/ui 是复制源码，不引入额外依赖树。
- **Apple HIG 是规范不是硬编码**：token 参照 HIG 精神（清晰/一致/可访问），不照搬 Apple 视觉（非 macOS 应用）。
