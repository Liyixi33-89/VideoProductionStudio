# M6 验收报告（FR-12 / ADR-9）

> 生成时间：2026-12-04 · 范围：跨集一致性校验、真实批量导出产物、多比例输出规格。

## 1. 验收标准映射

| PRD 验收项 | 实现 | 证据 |
|------------|------|------|
| 同一系列任意两集主角角色形象（五官/发型/服饰/配色）一致 | `validate_series_consistency()` 的 `character_anchor_match`：比对各集 APPROVED 规格的 `appearance` / `costume` / `referenceImageUrl`，并要求参考图绑定系列级 `CharacterAsset` | `test_consistency_passes_when_series_anchors_are_shared`、`test_consistency_detects_style_anchor_drift_and_duplicate_identity_board` |
| 角色资产在系列内复用，不重复生成身份板 | `no_duplicate_identity_board`：检测同一角色存在多个未废弃且带图的身份板/三视图；合法版本化（旧版标 `supersededById`）不误报 | 同上 |
| 系列内可按集批量导出，且各集画风一致 | `batch_export()` 按集落真实文件；`style_match` 校验各集画风等于系列画风 | `test_batch_export_writes_real_artifacts_and_manifest` |
| 多比例/多分辨率规格输出（FR-12.4） | `aspectRatio`（`16:9` / `9:16`）贯通 Pydantic 契约、Zod 镜像、网关契约门、UI 选择器；导出目录按 `<16x9|9x16>` 隔离 | `test_batch_export_rejects_unsupported_aspect_ratio`、网关 `M6 批量导出路由` 用例 |

## 2. 输出目录约定

沿用 `WORKER_<KIND>_OUTPUT_DIR` → `./data/<kind>`：

```
WORKER_EXPORT_OUTPUT_DIR=./data/exports
<root>/<series>/<16x9|9x16>/manifest.json              全系列清单 + 一致性摘要
<root>/<series>/<16x9|9x16>/episode-NN/episode.json     单集清单
<root>/<series>/<16x9|9x16>/episode-NN/<真实文件>       从 RenderJob.outputUrl 复制
```

`mock://` / 远程 URL 标 `skipped`；每次导出先清空目标目录，保证幂等快照。

## 3. 真实产物样例

`data/exports/series_m6-acceptance/9x16/`（隔离 DB 端到端生成，`data/` 已 gitignore）：

| 文件 | 大小 | 说明 |
|------|------|------|
| `manifest.json` | 2,118 B | `consistent=true`、`verified=true`、`artifactCount=2` |
| `episode-01/episode.json` | 1,043 B | 单集清单 + 产物状态 |
| `episode-01/render_m6_01.mp4` | 5,459 B | FFmpeg libx264 真实合成，`ftyp` 头有效 |
| `episode-02/episode.json` | 1,043 B | 单集清单 + 产物状态 |
| `episode-02/render_m6_02.mp4` | 5,464 B | FFmpeg libx264 真实合成，`ftyp` 头有效 |

## 4. 回归结果

- worker：`85 passed`（含 3 项真实 FFmpeg 合成用例，耗时约 11.6 s）
- 网关：7/7 通过；桌面端凭证：3/3 通过
- 四端 `tsc --noEmit`：shared / server / client / desktop 全通过
- M6 新增 pytest：4 项全通过

## 5. 边界

- 一致性校验为只读检查，不自动改写规格或阻断生成；画风/锚点真相仍由系列级 StoryBible 与资产库驱动。
- `aspectRatio` 目前作为导出规格与目录隔离维度写入清单；产物文件本身是既有 `RenderJob` 的输出，不在此处重新转码。
- 真实视频源由 FFmpeg 合成路径提供（`mock://` 素材用确定性占位图），真实 AI 模型/视频 provider 仍按三层能力独立配置。
