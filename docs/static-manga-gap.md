# 静态连贯动漫能力核对与差距

> 日期：2026-12-04
> 状态：**实现状态快照**（P0 三项 + P1 三项 + P2 两项 + §2 遗留两项 + §7 两项 + §8 两项 + §9 一项 + §10 一项均已修，2026-12-04）
> 关联：`prd.md` FR-10A / FR-12 / FR-13、`architecture.md` ADR-7 / ADR-9、`research/generation-technical-notes.md`
> 真源说明：功能定义以 `prd.md` 为准，架构以 `architecture.md` 为准；**本文只记录"文档承诺 vs 代码实现"的核对结果**，不修改需求范围。
> 核对方法：逐项读 worker/client/server 源码取证，标注文件与行号；"✅"表示代码可运行路径已具备，"⚠️"表示有骨架但未接入，"❌"表示代码零实现。

---

## 1. 范围界定

静态连贯动漫（本文核对对象）与另外两种形态的区别：

| 形态 | 相比单张图 | 相比动态动漫短剧 |
|------|-----------|------------------|
| 单张动漫图 | — | — |
| **静态连贯动漫** | 多出**剧情连贯性、角色一致性、分镜排版**要求 | 省去最烧钱、最易崩坏的**图生视频**环节；用静态画面 + 对白框/字幕讲完整故事 |
| 动态动漫短剧 | 具备上述全部 | 需 `VideoPort` + ffmpeg 合成 |

因此本产线的核心不是"画得好看"，而是三件事：**剧情拆格**、**跨格不换脸**、**排版后能读**。

---

## 2. 能力对照表

### 2.1 故事拆解与分镜脚本规划

| 要求 | PRD 覆盖 | 代码实现 | 判定 |
|------|----------|----------|------|
| 剧情切分（打格/分镜） | ✅ `PanelScript` 的 pages/panels/order（FR-10A.1） | ✅ `contracts/spec.py` 有 `MangaPage` / `MangaPanel`；`manga/service.py::generate_panels` 按 page→panel 逐个生成 | ✅ |
| 景别控制（特写/中景/全景） | ❌ 未定义 | ❌ `MangaPanel` 只有 `shape`（`rect/tall/wide/circle` 是**画格形状**，不是景别）；短剧 `Shot` 有 `shot_size` | ❌ 两条产线不对称 |
| 对白台词 | ✅ `bubbleText[]`（FR-10A.4） | ✅ `MangaPanel.bubble_text`，排版时送入 LayoutPort | ✅ |
| 内心独白 / 旁白 / 拟声词区分 | ❌ 未定义 | ❌ `bubble_text: list[str]` 是无类型字符串数组，无法区分"对话/独白/旁白/拟声（哗啦——）" | ❌ |
| 阅读节奏 / 留白规划 | ❌ 无 | ❌ 无字段、无节点 | ❌ |

### 2.2 角色与场景"跨格不换脸"（最核心）

| 要求 | PRD 覆盖 | 代码实现 | 判定 |
|------|----------|----------|------|
| 定妆照与三视图 | ✅ `Character.referenceImageUrl` + 身份板（research 详述） | ⚠️ 字段存在（`contracts/spec.py:57`），但无生成逻辑、无三视图产出 | ⚠️ |
| 角色参考绑定（强制注入定妆照） | ✅ FR-10A.2 明确"复用角色设计稿与场景参考图作为锚点" | ❌ **见 §3 漂移 D1** | ❌ 核心诉求无保证 |
| 固定画风与色调 | ✅ FR-12.3 `VisualStyle.promptPrefix` 注入每个生成节点 | ❌ **见 §3 漂移 D2** | ❌ 预设存在但未接入 |

### 2.3 构图留白与连续镜头控制

| 要求 | PRD 覆盖 | 代码实现 | 判定 |
|------|----------|----------|------|
| 构图留白控制（为气泡预留空白） | ❌ 无 | ❌ 无字段、无提示词节点 | ❌ |
| 多角度 / 草图 / 骨架控制（ControlNet） | ❌ 无 | ❌ 无 | ❌ |
| 局部重绘 Inpainting | ⚠️ 契约 + mock + 路由（FR-13，P1） | ❌ 动漫产线未接入；`regenerate_panel` 是**整图重绘**（`manga/service.py:134-155` 调 `_image_request`），不是"涂抹改眼睛方向" | ❌ |

### 2.4 漫画排版、气泡与视觉特效

| 要求 | PRD 覆盖 | 代码实现 | 判定 |
|------|----------|----------|------|
| 页漫 / 条漫模板 | ✅ `pageSize: a4 \| webtoon`（FR-10A.5） | ✅ `PanelScript.page_size` + `LayoutRequest.page_size`；但无"智能分格"自动布局 | ✅（模板级） |
| 对白气泡 + 位置 | ✅ `bubbleText` + `bubblePosition` | ✅ `LayoutPanel.bubble_position`（`contracts/protocols.py:147`），mock 排版 | ✅（mock） |
| 字幕条 / 旁白矩形框 | ❌ 未区分 | ❌ 无 | ❌ |
| 集中线 / 速度线 / 拟声字贴纸 | ❌ 完全无 | ❌ 无 | ❌ |

---

## 3. 文档与代码不一致（漂移 — 已于 2026-12-04 全部修复）

这三处不是"未做新功能"，而是**文档已经承诺、代码没兑现**，属于修复而非增量开发。以下保留原始问题记录，并附修复结果。

### D1：动漫产线未注入角色锚点（严重）

- 承诺：`prd.md:255` FR-10A.2 —"逐格生成图片，复用角色设计稿与场景参考图作为锚点"
- 实际：
  - `manga/service.py:225` — `ImageGenerationRequest(..., refImages=[], ...)` 硬编码空数组
  - `manga/service.py:34-39` — `_build_panel_prompt` 只拼 `style + visualPrompt`，未注入角色的 `appearance` / `costume`
- 对照短剧（正确实现）：
  - `keyframe/service.py:40-49` — 按 `shot.characterIds` 从 StoryBible 取角色，注入 `appearance` / `costume`
  - `keyframe/service.py:229` — `refImages=shot.get("characterIds") or []`
- 后果：第 1 格与第 10 格的主角是否长一样，当前实现**无法保证**；验收标准"同一剧本导出短剧与动漫，角色形象一致"不成立。

- **✅ 已修（2026-12-04）**：`manga/service.py` 的 `_build_panel_prompt` 按 `panel.characterIds` 从 StoryBible 注入 `appearance`/`costume`，未指定角色时注入全体角色；新增 `_panel_ref_images` 把定妆照 `referenceImageUrl` 传给 `ImageGenerationRequest.refImages`；ORM `MangaPanel.ref_images` 落库，`regenerate_panel` 重绘时复用锚点。回归测试 `test_manga_injects_character_anchors_and_style_prefix`。

### D2：画风预设 `promptPrefix` 未接入生成链路

- 承诺：`prd.md:271` FR-12.3 —"`StoryBible.style` 引用预设 id，`promptPrefix` 注入每个生成节点"
- 实际：
  - `modules/style/presets.py` 定义 8 个预设的 `promptPrefix`，`get_style()` 存在
  - 全仓 grep：`get_style(` 仅出现在自身定义处；`prompt_prefix` 仅出现在 presets.py 内部
  - `main.py:103` 只把 `list_builtin_styles()` 暴露为 `/styles` 路由
  - 生成时 `manga/service.py:37` 与 `keyframe/service.py:35` 读的是 `story_bible.style` **自由文本**，预设前缀从未注入
- 后果：选了"国风"预设不影响画面，`promptPrefix` / `negativePrompt` 形同虚设。

- **✅ 已修（2026-12-04）**：`style/presets.py` 新增 `prompt_prefix_for(style)`（只认预设 id，自由文本返回 None 保持兼容）；`manga/service.py::_build_panel_prompt` 与 `keyframe/service.py::_build_prompt` 均在提示词前部注入 `promptPrefix`。回归测试 `test_manga_injects_character_anchors_and_style_prefix`、`test_style_prefix_keyframe_and_free_text_fallback`。

### D3：景别契约两条产线不对称

- 短剧 `contracts/spec.py:96` — `Shot.shot_size: ShotSize | None`
- 动漫 `contracts/spec.py:120-127` — `MangaPanel` 无 `shotSize`，`bubble_text` 无类型区分
- 后果：动漫无法表达"反转前留白用全景、情绪铺垫用特写"，阅读节奏不可控。
- 性质：契约缺口（非文档撒谎，但 ADR-7 承诺两条产线分镜层各自独立且完整，当前不对称）。

- **✅ 已修（2026-12-04）**：Pydantic `MangaPanel` 增加 `shot_size` / `bubble_type`（新增 `BubbleType` 枚举：dialogue/monologue/narration/sfx）与 `character_ids`；TS Zod `MangaPanelSchema` 同步增加 `shotSize` / `bubbleType` / `characterIds`；ORM 与 `_panel_to_view` 一并落库/投影；生成提示词注入 `景别：` / `气泡：`。回归测试 `test_manga_panel_contract_shot_size_and_bubble_type`。

---

## 4. 缺口总表

| 级别 | 项 | 现状 | 处理 |
|------|-----|------|------|
| **P0 修漂移** | D1 角色锚点注入 | ✅ 已修 | `manga/service.py` 注入 appearance/costume + `referenceImageUrl` → `refImages`；重绘复用锚点 |
| **P0 修漂移** | D2 画风前缀接入 | ✅ 已修 | `prompt_prefix_for()` 接入 manga/keyframe 生成；自由文本兼容 |
| **P0 补契约** | D3 景别 + 气泡类型 | ✅ 已修 | `MangaPanel` 加 `shotSize`、`bubbleType`、`characterIds`；Pydantic 与 Zod 双端同步 |
| P1 | Inpainting 接入动漫产线 | ✅ 已修 | `regenerate_panel(mask_image_url=...)` 走 `InpaintPort`；不支持时降级整图并记 `degradeReason`；`POST /panels/{id}/regenerate` 接受 mask body |
| P1 | 构图留白字段 | ✅ 已修 | `MangaPanel` 加 `bubblePosition`/`bubbleAnchor`/`layoutHint`，双端同步；提示词注入留白要求；排版层消费气泡坐标 |
| P1 | 页漫智能分格 | ✅ 已修 | `auto_layout()` 按 shape/order 生成错落布局（页漫双列 / 条漫单列），写入 `MangaPage.layoutSpec`，显式 layoutSpec 优先 |
| P2 | 集中线 / 速度线 / 拟声字贴纸 | ✅ 已修 | `VisualEffect` 契约（kind/intensity/text/position）+ `MangaPanel.effects` 落库；`compose_pages` 送入 `LayoutPanel.effects`；`compose_layout` 回显 `effectsApplied` |
| P2 | ControlNet 草图 / 骨架控制 | ✅ 已修 | `Capabilities.supportsControlnet` + `ImageControl`（sketch/pose/depth）+ `ImageGenerationRequest.control` / `MangaPanel.control` 双端同步；生成与重绘按能力注入或降级记 `degradeReason` |
| §2 遗留 | 定妆照与三视图生成 | ✅ 已修 | `CharacterAsset` 表（身份板/三视图/表情表，版本化）+ `POST /specs/{id}/characters/{cid}/reference-assets`；`resolve_reference_images()` 供关键帧与画格统一消费，不改写不可变快照 |
| §2 遗留 | 字幕条 / 旁白矩形框 | ✅ 已修 | `bubbleType` → `textBoxKind`（dialogue_bubble / narration_box / subtitle_bar / sfx_sticker）送入 `LayoutPanel`；`layoutHint.textBoxKind` 可显式覆盖；排版回显 `textBoxesApplied` |

### 后续补齐说明

- **视觉特效**：Pydantic `VisualEffect`（`concentration_lines` / `speed_lines` / `sfx_sticker`）与 TS Zod `VisualEffectSchema` 双端对齐；`MangaPanel.effects` 随规格快照落库，排版时按已确认画格收集并传给 `LayoutPort`。mock 排版层按 kind 去重保序回显 `effectsApplied`，真实绘制实现替换 mock 时契约不变。
- **ControlNet**：`sketch` / `pose` / `depth` 三种控制模式与强度参数进入图片生成请求；能力来源为 `ProtocolRegistry` 的 `supportsControlnet`（未指定 `protocolId` 时以 mock 图像端口声明为准）。协议不支持时忽略控制参数、整图重绘并记录 `degradeReason`，与 Inpaint 降级策略一致。
- **角色视觉资产**：`Character` 定义在规格快照内且不可变，生成结果落独立的 `CharacterAsset` 表（同类新版本标旧版 `supersededById`）。关键帧与动漫画格都通过 `resolve_reference_images()` 取 `StoryBible.referenceImageUrl` + 最新资产 URL，修复了原先关键帧把角色 id 当 `refImages` 的问题。
- **文本框类型**：对白气泡 / 旁白矩形框 / 字幕条 / 拟声字贴纸以 `textBoxKind` 显式区分，默认由 `bubbleType` 映射，`layoutHint.textBoxKind` 可覆盖；仍属 mock 排版，真实绘制待 Pillow 排版层接入。

---

## 5. 修复验收标准（P0 / P2）

| 项 | 验收 |
|----|------|
| D1 | 给定一个含 2 个角色、`referenceImageUrl` 已填的 `StoryBible`，生成画格时提示词包含角色 `appearance`/`costume`，且 `ImageGenerationRequest.refImages` 非空并指向对应定妆照；新增 pytest 断言 |
| D2 | `StoryBible.style` 为预设 id（如 `guofeng`）时，生成提示词以该预设 `promptPrefix` 开头；新增 pytest 断言；自由文本 style 保持兼容 |
| D3 | Pydantic `MangaPanel` 与 TS Zod `MangaPanelSchema` 同时具备 `shotSize` / `bubbleType`；`pnpm typecheck` + `pytest` 通过；既有测试不回归 |
| P2 视觉特效 | `MangaPanel.effects` / `LayoutPanel.effects` / `LayoutResult.effectsApplied` 双端契约齐备；`compose_pages` → `compose_layout` 链路回显实际应用的特效；新增 pytest 断言 |
| P2 ControlNet | `ImageControl.mode` 非法枚举被拒；支持协议的画格请求携带 `control` 且提示词注入控制参考，不支持协议的画格记 `degradeReason`；新增 pytest 断言 |
| 定妆照/三视图 | 生成结果版本化且旧版被 superseded；规格快照不被改写；关键帧与画格的 `refImages` 含资产 URL；非法 kind 被拒 |
| 字幕条/旁白框 | `bubbleType`/`textBoxKind` 双端契约齐备且非法枚举被拒；`compose_pages` 回显四种文本框类型；新增 pytest 断言 |

---

## 6. 与既有文档的关系

- `gap-analysis.md` 已于 2026-12-04 归档、不再更新；本文是其后新增的**实现状态核对**，不替代它。
- `architecture.md` 仍是架构唯一真源；本文只暴露"代码未兑现文档"的具体位置。
- P0 三项、P1 三项、P2 两项、§2 遗留两项、§7 两项、§8 两项、§9 一项与 §10 一项均已于 2026-12-04 修复（**66 项 pytest + 全仓 typecheck 通过**）；§4 总表已无 ❌ 项，本文转为完整实现状态快照。

---

## 7. 本轮补齐：阅读节奏与画风负面词（2026-12-04）

| 项 | 处理 | 回归测试 |
|----|------|----------|
| 阅读节奏显式表达 | `MangaPanel.hook`（Pydantic + Zod）落库并注入 `卡点：` 提示词；`auto_layout` 对 reversal/cliffhanger 前加大留白，并在 `layoutSpec.cells` 写入 `rhythm` 节奏节点 | `test_manga_hook_rhythm_contract_prompt_and_layout` |
| 画风 negativePrompt 接入 | `presets.negative_prompt_for()`（只认预设 id，自由文本返回 None）；画格生成/重绘、关键帧生成/重绘、角色资产生成的图片请求与 inpaint 请求均填 `negativePrompt`；画格与关键帧落库并在视图回显，重绘沿用 | `test_negative_prompt_for_preset_and_free_text`、`test_manga_negative_prompt_wired_to_generation_and_redraw`、`test_keyframe_negative_prompt_wired_and_free_text_fallback` |

- 两项均为契约 + 服务层改动，未引入依赖；本轮新增 4 项 pytest，全仓 58 项 pytest + 四端 `tsc --noEmit` 通过。
- 仍为 mock 的部分（真实模型/ControlNet 调用、Pillow 气泡与特效绘制、ffmpeg 合成）不在本轮范围；多语种翻译的确定性 mock 实现见 §8。

---

## 8. 本轮补齐：场景参考图与多语种译配（2026-12-04）

| 项 | 处理 | 回归测试 |
|----|------|----------|
| 场景参考图接入 | `MangaPanel.locationId`（Pydantic + Zod + ORM）落库回显；`resolve_reference_images()` 在角色锚点之外解析 `StoryBible.locations[].referenceImageUrl`，去重保序；关键帧与画格均注入场景描述与参考图 | `test_location_reference_images_reach_both_pipelines` |
| 多语种译配（FR-12.5，P2 可选） | 译文落独立表 `DialogueTranslation`（spec_id + language 唯一），不改写不可变规格；`translate_text()` 为确定性 mock（词表命中给译文，其余加 `[lang]` 占位）；`POST/GET /specs/{id}/translations` 路由；`compose_video(language=)` 用译文生成 SRT 并下发 `TTSRequest.language`，`compose_pages(language=)` 用译文替换气泡文本 | `test_translation_mock_and_language_validation`、`test_translation_endpoints_smoke`、`test_translations_generated_and_consumed_by_compose` |

- 两项均为契约 + 服务层改动，未引入依赖；本轮新增 4 项 pytest，全仓 62 项 pytest + 四端 `tsc --noEmit` 通过。
- 边界：真实翻译模型未接入（替换 `translate_text()` 即可，契约与链路不变）；FR-12.5 中的「局部视觉/妆造适配」未实现。

---

## 9. 本轮补齐：真实 Pillow 排版渲染（2026-12-04）

| 项 | 处理 | 回归测试 |
|----|------|----------|
| 气泡/文本框/特效真实绘制 | 新增 `modules/render/service.py::render_layout()`：按 `textBoxKind` 真实绘制对白气泡（带尾巴）、旁白框、字幕条、拟声贴纸；按 `VisualEffect.kind` 绘制集中线、速度线、拟声字；逐格拼页并写出真实 PNG/PDF，`outputUrl` 为 `file://` 真实文件 | `test_pillow_render_layout_writes_real_png_and_pdf` |

- 依赖：`Pillow>=11,<13`（worker venv 实装 12.3.0）；配置 `WORKER_RENDER_OUTPUT_DIR`，默认 `./data/renders`；路由 `POST /render/layout`。
- 与 mock 共存：原 `compose_layout` / `compose_pages` 行为不变，真实渲染为独立可调用路径（契约 `LayoutRequest`/`LayoutResult` 相同，替换 mock 时调用方零改动）。
- 边界：`mock://asset` 底图用确定性占位图；真实图片下载、ffmpeg 视频合成、真实模型/ControlNet 调用仍待 provider 决策。

---

## 10. 本轮补齐：局部视觉/妆造适配框架（2026-12-04）

把产品侧适配规则沉淀为可执行契约 + 服务，三模块拆分为识别 / 决策 / 执行：

| 层 | 实现 | 说明 |
|----|------|------|
| 契约 `contracts/adaptation.py` | 8 维度（妆容/发型头饰/服装配饰/面部/身体/光影/背景/特效）、7 规则、4 权限层（固定/半固定/状态/镜头）、4 动作（保持/微调/替换/重构） | `RULE_PRIORITY` 硬约束在前；`DIMENSION_TIER` + `TAG_TIER_OVERRIDE` 表达「表情属状态特征而非固定脸型」；每条目标带保护区域 + 继承/融合/验收约束 |
| 识别 `identify()` | 结构化 `observations` 或画格 `visualIssues` | 视觉模型接入后只替换取数来源，契约不变 |
| 决策 `decide()` | 固定特征锁死并记录冲突；严重度 none/minor/major/critical → 保持/微调/替换/重构；按 7 规则优先级排序 | 剧情正确性 > 角色一致性 > 时空 > 连续性（四项硬约束），再情绪 > 审美 > 细节 |
| 执行 `execute()` | 计划落 `adaptation_plans`（按画格版本化），非保持目标走 `regenerate_panel(mask=...)` → InpaintPort 局部重绘 | 全保持时记 `no_change`，不触发重绘 |

路由：`POST /panels/{id}/adapt`（body: observations/directives/maskImageUrl/protocolId）、`GET /panels/{id}/adaptations`。

回归测试 `test_adaptation_contracts_and_priority`、`test_adaptation_decision_protects_fixed_features_and_orders_by_priority`、`test_adaptation_end_to_end`。本轮新增 3 项 pytest，全仓 66 项 pytest + 四端 `tsc --noEmit` 通过。

边界：识别当前由结构化输入驱动（非真实视觉识别）；局部重绘仍走 InpaintPort 的 mock 实现。真实视觉识别与真实修补模型待 provider 决策。

---

## 11. 本轮补齐：真实模型调用 / ControlNet provider + FFmpeg 合成（2026-12-04）

按「理解 / 图像生成 / 视频生成三层能力独立」的规则落地，不把 ControlNet 或视频模型设为必选项。

| 项 | 处理 | 回归测试 |
|----|------|----------|
| 三层 provider 独立配置 | `contracts/production.py` 扩展 + `modules/protocols/providers.py` 预设目录（Anthropic / OpenAI 兼容 / Gemini 兼容 / 本地 SD WebUI / custom-*）+ `resolver.py` 运行时解析；图像选真实 provider 不影响视频（仍回退 mock） | `test_provider_presets_separate_understanding_image_video_and_controlnet`、`test_resolver_selects_per_role_and_never_exposes_key` |
| 密钥 hygiene | 配置端点只返回 `env:XXX` 引用名，`POST /config/providers/select` 拒绝明文 Key；明文仅由环境变量注入，HTTP 适配器不落库不打印 | `test_http_image_adapter_calls_provider_and_records_controlnet_degradation`、`test_config_endpoints_and_provider_selection` |
| 真实图像/视频调用 | `http_adapter.py` 实现 OpenAI / Gemini / SD WebUI 的 submit、异步 operation 轮询、base64/URL 资产落地 `file://`；业务模块（keyframe / manga / video / character）统一经 `get_port()` 取端口 | `test_http_video_adapter_polls_async_operation_and_saves_asset` |
| ControlNet 可选控制 | 供应商声明不支持时忽略控制图并在 `degradeReason`（契约 + Zod 镜像）说明；需要草图/骨架/深度时用 `sd-webui-local` 预设携带 `controlnet` 参数 | `test_http_image_adapter_sends_controlnet_when_preset_supports_it` |
| FFmpeg 合成 | `pnpm add -Dw ffmpeg-static` 下载随包二进制（根 `node_modules/ffmpeg-static/ffmpeg.exe`）；`resolve_ffmpeg_path()` 自动探测；`compose_slideshow()` 真实执行 FFmpeg（concat manifest + sidecar SRT/mov_text + libx264），成片落真实 MP4 | `test_ffmpeg_static_is_available_without_path_configuration`、`test_compose_slideshow_really_runs_ffmpeg`、`test_compose_render_uses_ffmpeg_for_real_clips`、`test_media_slideshow_endpoint_creates_mp4` |

- 规则已并入架构真源：ADR-11（三层能力独立 + 媒体引擎 + ControlNet 可选）、§4（新增实体）、§6.5（FR-12.5 识别→决策→执行）、§7.5（配置接口）；决策记录见 `decisions.md` #28–#30。
- 配置入口：`GET /config/providers`、`POST /config/providers/select`、`GET /config/media`、`POST /production/plan`、`POST /media/slideshow`、`POST /media/stitch`；样例见 `worker/.env.example`。
- 边界：未配置 provider 时仍走 mock（旧链路零改动）；视频片段是 `mock://` 占位时成片合成降级为 mock URL；远程素材下载需先由 provider 落地为 `file://`。

---

## 12. 本轮补齐：真实 API Key 的安全接入（2026-12-04）

| 项 | 处理 | 回归测试 |
|----|------|----------|
| 桌面端密钥落盘 | `desktop/src/credentials.ts`：主进程 `safeStorage`（Windows DPAPI）加密写 `userData/credentials.json`（0600/原子写），IPC 只返回 `{name, apiKeyRef:'env:XXX'}`；凭证名限 `*_API_KEY`，防止覆盖 `PATH` | `desktop/src/credentials.test.ts`（3 项）：密文落盘、list 不泄明文、拒绝非法名与安全存储不可用 |
| 唯一解密点 | `desktop/src/main.ts` 在 spawn worker 时注入解密后的环境变量；preload 暴露 `credentials.save/list/remove`，渲染进程与网关永远拿不到已存 Key | 全仓 typecheck + build |
| 文档化接入步骤 | README「真实 API Key 的最安全接入方式」+ architecture §8.3 + tech-stack §4.3：桌面 DPAPI / 自建 Web 环境变量两种路径，`/config/providers/select` 只传引用名 | — |

- 边界：LLM/图像/视频已消费 Key；翻译、视觉识别、TTS 仍是确定性 mock，待替换对应函数即可，契约不变。

---

## 13. 本轮补齐：M6 验收（跨集一致性 + 真实批量导出产物，2026-12-04）

| 项 | 处理 | 回归测试 |
|----|------|----------|
| 跨集一致性校验 | 新增 `validate_series_consistency()` / `GET /series/{id}/consistency`：比较各集 APPROVED 规格的画风是否等于系列画风、角色集合是否一致、`appearance/costume/referenceImageUrl` 锚点是否漂移且绑定系列级 `CharacterAsset`，并检测重复生成身份板/三视图；返回 `consistent/verified/checks/issues/warnings`，只读不改快照 | `test_consistency_passes_when_series_anchors_are_shared`、`test_consistency_detects_style_anchor_drift_and_duplicate_identity_board` |
| 真实批量导出产物 | `batch_export(series_id, aspect_ratio)` 按输出目录约定落真实文件，不再只返回只读清单：`manifest.json` + `episode-NN/episode.json` + 从 `RenderJob.outputUrl` 复制的 mp4/png/pdf；`mock://`/远程 URL 标 `skipped`，不重新生成；目录先验空重建，导出幂等 | `test_batch_export_writes_real_artifacts_and_manifest`、`test_batch_export_rejects_unsupported_aspect_ratio` |
| 多比例输出（FR-12.4） | `BatchActionRequest` / Zod `BatchActionRequestSchema` 增加 `aspectRatio`（16:9 默认，9:16 可选）；网关 Zod 契约门与 UI 比例选择同步 | `server/src/routes/business.test.ts`：非法比例 400 且不过进程 |
| 网关/UI 打通 | `GET /series/:id/consistency` 代理注册；客户端 `batchSeries(..., aspectRatio)`、`getSeriesConsistency()` 与系列页一致性报告、落盘路径/产物数展示 | 四端 `tsc --noEmit` + 网关 7 项测试通过 |

- **输出目录约定**：沿用 `WORKER_<KIND>_OUTPUT_DIR` → `./data/<kind>`，新增 `WORKER_EXPORT_OUTPUT_DIR`（默认 `./data/exports`，见 `worker/.env.example`）。导出布局为 `<root>/<series>/<16x9|9x16>/{manifest.json,episode-NN/episode.json,episode-NN/<真实文件>}`。
- **验收产物样例**：`data/exports/series_m6-acceptance/9x16/` 已由隔离 DB 端到端生成（2 集、2 个由 FFmpeg 真实 libx264 合成的 mp4，均带 `ftyp` 头、约 5.4 KB，一致性 `consistent=true`）；`data/` 被 gitignore，仅作产物证据。
- **媒体引擎适配**：`run_ffmpeg()` 的 stdout/stderr 由管道改为临时文件重定向，避免长视频输出驻留内存，同时规避受限 Windows 环境命名管道不可用（`WinError 5`）；返回 `(stdout, stderr)` 契约与失败时 stderr 摘要不变。
- **回归结果**：worker 全量 85 项 pytest 全通过（含 3 项真实 FFmpeg 合成用例）；四端 `tsc --noEmit` 与网关 7 项测试通过。
- 逐项验收映射、产物清单与边界见 `docs/m6-acceptance.md`。


