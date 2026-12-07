# 双产线内容生成架构：动漫 + 短剧（独立项目）

> 状态：规划草案 v4（待评审）
> 日期：2026-12-03
> 定位：独立开源项目，不依赖任何现有小说/短剧项目的代码与数据
> 关联：`prd.md`（产品需求）、`tech-stack.md`（前后端与桌面技术栈）
> 已确认决策：
> 1. 独立项目，自建技术栈与数据模型
> 2. 关键帧逐镜强制审核（每个镜头必须人工确认后才进入视频阶段）
> 3. 无套餐：用户自带大模型 / 视频厂商 API Key，系统只做预估与记账
> 4. 提供开箱即用的默认模型协议预设，同时支持自定义模式
> 5. 开源：公开 Web 版源码与 Windows x64 exe，不运营在线服务、不做托管部署
> 6. 基础 TTS 旁白为 P0；声音高级能力（克隆/lip-sync/时长自适应/情绪）搁置后续补；桌面包不做体积/功能限制
> 7. **双产线必备**：AI 生成剧本 → 生成动漫；AI 生成剧本 → 生成短剧。共享上游，分叉下游
> 8. **系列/剧集层级**：Series → Episode → VideoProject 三级结构，角色/场景/画风真相上提到系列级，跨集复用视觉锚点

---

## 1. 项目定位

一个独立的「对话改剧本 → 内容成片」双产线工作台。用户输入剧本或灵感，通过对话把内容改到满意；系统产出共享的故事圣经与视觉锚点，然后按用户选择进入两条产线之一：

- **短剧产线**：逐镜关键帧 → 图生视频 → 基础 TTS 旁白 → 合成为 mp4。
- **动漫产线**：分格脚本 → 逐格图片 → 对白气泡排版 → 导出为页面/PDF。

两条产线都是 P0 必备能力，不是二选一，也不互相依赖。

**不做的事**：不提供模型套餐、不代收模型费用、不托管用户密钥到中心化计费系统。用户自己的 Key，自己承担消耗，系统负责让每一分钱花得可预测、可追溯。

---

## 2. 架构决策记录（ADR）

### ADR-1：双引擎分层，ReAct 不碰付费调用

**决策**：上游用 DSH 式事件循环 / ReAct 做开放创意任务（改剧本、聊分镜、写提示词草稿）；下游用持久化工作流引擎执行所有付费、长耗时、需重试的作业。

**理由**：视频 API 是 submit → poll → download，单镜几十秒到数分钟，要跨重启存活。agent 循环不能当作业宿主，也不能负责任何付费调用。

**规则**：
- Agent 只能做 `estimateCost()` 和提示词草稿；`submit` 只能由工作流节点发起。
- 判断法则：**超过几秒、需跨重启存活、会花钱的步骤 → workflow；其余 → loop。**

### ADR-2：结构化产物是唯一交接契约

**决策**：上下游只通过带版本的不可变结构化产物通信，用 schema 校验。契约源在 **Python 侧 Pydantic v2**，**TS 侧用 Zod 镜像**（服务于交互层的展示与校验）；跨运行时经 OpenAPI/HTTP 传递。

```
StoryBible (vN)  ──注入──>  KeyframeSpec (每镜)  ──锚定──>  VideoSpec (每镜)
```

**规则**：
- 对话结束必须产出 `StoryBible` + `ShotList`，用户确认后生成快照版本。
- 后续所有重跑基于该快照；规格变更只产生新版本，不覆盖已提交快照。
- 每个 `Shot` 带 `sourceShotId`，保证剧本 → 分镜 → 关键帧 → 视频可追溯。

### ADR-3：关键帧前置 + 逐镜强制审核

**决策**：每个镜头先生成关键帧图片，**必须由用户逐镜确认后**才能进入视频阶段。不提供批量确认、不提供「仅异常项确认」的捷径。

**理由**：
- 图片比视频便宜一到两个数量级、速度快，把视觉返工压在便宜阶段。
- 关键帧是视频生成的首帧/参考图，同时是人工确认视觉的载体。
- 用户明确要求逐镜强制：每个镜头的构图、角色形象、场景都要被单独看见和认可。

**规则**：
- `Shot` 必须持有 `approvedKeyframeVersionId` 且对应审批记录有效，工作流才允许为该镜创建视频任务。
- 未批准镜头不进入视频阶段；其余镜头可以并行推进，互不阻塞。
- 逐镜审批是硬门，不是 UI 提示；工作流在 `WAITING_KEYFRAME_APPROVAL` 状态等待显式信号。
- 用户对该镜关键帧不满意时可重绘（最多 3 次），重绘产生新版本并再次要求逐镜确认。

### ADR-4：统一适配器 + 双模协议（默认预设 + 自定义）

**决策**：所有模型/供应商调用走统一 Port；模型接入提供两种模式：

- **默认模式（开箱即用）**：内置一组协议预设（如 OpenAI 兼容 `/v1` 协议等），用户只需选择预设、填入自己的 API Key 和模型 ID 即可开始。
- **自定义模式（高级）**：用户自定义 Base URL、请求/响应映射、模型 ID、鉴权头，适配任意兼容或非兼容接口。

```
用户配置
  ├─ 简单模式：选协议预设 → 填 API Key → 选/填模型 ID
  └─ 自定义模式：Base URL + 协议适配 + 模型 ID + 鉴权方式
                    ↓
             ProtocolRegistry（默认预设 + 用户自定义）
                    ↓
       ImagePort / VideoPort / LLMPort / TTSPort / ComposerPort
                    ↓
        供应商 A / B / C（可插拔 adapter）
```

**理由**：新手用户不应被要求理解协议细节；高级用户不应被内置白名单限制。Key 由用户自己接入，产品不托管、不中转计费。

**规则**：
- 一次内置多家默认预设（OpenAI 兼容、Anthropic、Gemini 等）；预设是可编辑模板，不是硬编码白名单；前端选项来自注册表数据，不写死厂商枚举。
- 自定义模式必须允许用户填写完整请求映射，不得用「选一个内置厂商」糊弄。
- `capabilities()` 声明能力（是否支持参考图、最大时长、是否支持图生视频），不支持则降级并记录。
- 供应商字段不得进入 `StoryBible` / `Shot` 等业务模型。

### ADR-11：能力分层配置（理解 / 图像 / 视频独立）+ 媒体引擎

**决策**：多模态理解、图像生成、视频生成是**三个不同层面的能力**，各自独立选择 provider、模型与密钥；媒体处理引擎（FFmpeg）独立配置，不需要 API Key。不把「图片合成视频」当成需要视频模型的能力，也不把 ControlNet 当成图像模型的必备组件。

**理由**：多模态模型能理解图片 ≠ 能把多张图片合成连续视频；图像模型能生成画面 ≠ 天然具备姿态/深度条件控制。把三者拆开，才能按镜头控制成本，并允许用户用同一家或分别接入不同供应商。

**规则**：

| 业务需求 | 是否需要额外 API | 原因 |
|----------|------------------|------|
| 多张图片输入大模型分析 | 否 | 多模态模型可直接理解图片 |
| 图片局部修改、妆造适配 | 视模型能力而定 | 需要图像编辑或图像生成能力 |
| 多张图片拼接成长图 | 否（FFmpeg/Pillow 即可） | 普通程序完成 |
| 多张图片合成为动态视频（播放+转场+字幕+配音） | 通常只需媒体引擎 | 视频编码，不是视频生成 |
| 静态图片生成动态镜头（人物/场景连续运动） | 需要视频生成 API | 图生视频模型 |
| 多个视频片段合并、转场 | 媒体处理能力即可 | FFmpeg |

- **严格区分两个概念**：「图片合成视频」= 图片排序播放 + 转场 + 字幕 + 配音；「图片生成视频」= 让画面中的人物/场景产生连续运动。二者不是一回事。
- **三个独立配置中心**：
  - 大模型 Provider：供应商、API Key 引用、模型名、视觉输入能力（理解剧本/角色/画面/镜头/妆造）。
  - 图像模型 Provider：生成、局部编辑、参考图一致性、ControlNet。
  - 视频模型 Provider：图生视频、文生视频、时长、分辨率。
  - 媒体处理引擎单独配置路径，不需要 API Key。
- **可选工作流**，不把视频模型设为必选项：
  - `slideshow`：图片 → 排序 → 转场 → 配音/字幕 → FFmpeg → MP4，**无需视频生成模型**。
  - `image_to_video`：关键帧 → 图生视频 → 合并 → 字幕/配音。
  - `hybrid`：静态图合成 + 高潮/打斗/情绪特写等关键镜头动态生成 —— **AI 短剧/动漫长图生产推荐此模式**，兼顾成本与表现力。
  - 最终输出可为短剧 MP4 / 动漫长图 / 分镜图集。
- **ControlNet 不是必备组件**：它是条件控制技术（姿态/边缘/深度）。某些图像模型已内置参考图、姿态控制或图像编辑能力，无需额外 ControlNet；需要精确控制时可接专用 provider（如本地 SD WebUI）。供应商未声明 `supportsControlnet` 时忽略控制图并在 `GenerationJob.degradeReason` 说明，不静默丢弃。
- 同一家供应商可同时提供三层能力，此时直接调用其对应能力即可；架构不强制拆分，也不强制绑定。
- 密钥只以引用名（如 `env:IMAGE_API_KEY`）进入配置视图，明文仅由环境变量/桌面端注入：`GET /config/providers` 与 `POST /config/providers/select` 永不接收或返回明文。

### ADR-10：多供应商故障转移（备用协议链）

**决策**：`ProtocolDescriptor` 增加 `fallbackProtocolIds`（有序备用协议 id 列表）。主协议 submit 失败时，按声明顺序逐个尝试备用协议；首个成功即停，全部失败才发 `provider.failover` 事件并终止该作业。

**理由**：供应商会下线（Sora API 已于 2026-09 下线且无一对一替代），任务必须可基于快照重放。故障转移是「Port 隔离」主张的直接落地——不让任何单一供应商变成单点。

**规则**：
- 备链是主协议上的有序 id 列表，去重且排除主协议自身；引用了未注册的备用 id 时**解析即抛错**，不静默跳过（避免「声明了备用却无声失败」）。
- 尝试顺序即声明顺序；每次切换写 `provider.failover` 事件（payload 含 `fromProtocolId` / `toProtocolId` / `reason`）。
- 能力声明优先：可通过 `candidates_for_capability` 按 `capabilities` 字段筛出真正支持该能力的候选。
- 故障转移不改变 `StoryBible` / `Shot` 等业务模型的供应商无关性；成本按实际调用方记账。

### ADR-5：事件日志 + hooks 负责「可控」

**决策**：每个阶段写 append-only 事件；hooks 挂进度推送、审批、重试策略与消耗记账。工作流引擎负责「不丢」，事件层负责「可控」。

**规则**：
- 事件不可更新或删除；状态投影由事件派生。
- 状态写入与事件写入在同一事务提交（outbox 模式），避免「状态变了但没事件」。
- 支付与发布类副作用只能在事件确认后触发，且带幂等键。

### ADR-6：无套餐、自带 Key、只做预估与记账

**决策**：产品不提供模型套餐、不代收费用。用户自己配置 API Key，系统负责：

1. 提交前 `estimateCost()` 预估消耗；
2. 用户可自设预算上限（可选，纯本地/项目级），超限阻断并请求确认；
3. 实际消耗（含重试与废弃片段）记入 `CostLedger`，供用户自己核对账单。

**理由**：用户明确不做套餐。成本治理的价值从「扣费」变成「可预测 + 可追溯」。

**规则**：
- 不建设账户余额、支付、套餐、退款等计费系统。
- 预算上限是用户自设的防护栏，不是套餐配额；默认可以不设。
- 成本估算按厂商公开定价配置，允许用户在设置中校正单价。

### ADR-7：双产线共享上游、分叉下游

**决策**：动漫与短剧共享「对话 → 故事圣经 → 角色/场景锚点 → 图片生成」全部上游能力，在分镜层分叉：

- 短剧：`ShotList` → `Keyframe` → `VideoClip` → 视频合成
- 动漫：`PanelScript` → `MangaPanel`（逐格图片）→ 气泡与页面排版 → 图片/PDF 导出

**理由**：两条产线的上游输入完全相同（剧本、角色、场景、画风），下游产物完全不同（时间轴视频 vs 静态页面）。共享上游避免维护两套故事圣经与角色锚点；分叉下游避免把排版逻辑塞进视频工作流。

**规则**：
- `StoryBible`、角色设计稿、场景参考图、`ImagePort`、`ProtocolRegistry`、成本/事件层为共享资产，两条产线都消费。
- 分镜层必须分开：`ShotList`（短剧）与 `PanelScript`（动漫）是不同实体，不强行共用 `Shot`。
- 短剧的 `VideoPort` / `TTSPort` / ffmpeg 合成不进入动漫产线；动漫的排版与 PDF 导出不进入短剧产线。
- 审核粒度各自独立：短剧逐镜、动漫逐格/逐页。

### ADR-8：混合运行时（TS 桌面壳/网关 + Python AI worker）

**决策**：采用双运行时：

- **TS 运行时**（Node ≥22）：Electron 桌面壳、Fastify API 网关、协议配置、静态资源、SSE 转发。不持有业务数据。
- **Python 运行时**（3.11）：FastAPI AI worker，拥有全部业务数据、LangGraph 编排、所有 provider adapter。

两者通过 localhost HTTP 通信（桌面端由 Electron 主进程同时拉起两个服务）。

**理由**：桌面壳与前端同源 TS 集成最顺；AI 编排与 provider 生态（LangGraph Python、Pydantic、图像/视频/音频 SDK、ComfyUI、lip-sync、LoRA）几乎全在 Python。混合架构让两边各用主场，避免把 AI 逻辑硬塞进 TS 或让桌面壳背上 Python sidecar 的全部复杂度。

**规则**：
- **Python 是唯一业务数据所有者**：规格、工作流运行、事件、成本、资产、checkpoint 全部落 Python 侧数据库。TS 网关不直接读写业务库。
- TS → Python 只通过 HTTP；Python 不反向调用 TS。
- 契约以 Pydantic / OpenAPI 为源头，TS 侧用 Zod 镜像定义，M0 阶段手工同步，后续可由 OpenAPI 生成。
- 桌面包不限制体积，可内置 Python 运行时与后续模型权重。

### ADR-9：系列/剧集层级（跨集一致性根）

**决策**：在 `VideoProject`（单集）之上增加 `Series → Episode → VideoProject` 三级结构。角色、场景、画风真相上提到 `Series` 级共享；`StoryBible` 通过 `seriesId` 挂靠系列，跨集复用同一份视觉锚点。

**理由**：短剧/漫剧的真实形态是「几十集连续剧」，核心痛点不是单集产出，而是「第 1 集与第 50 集主角长得一样」。单集工作台无法解决跨集一致性，必须有一个高于单集的容器承载资产复用。

**规则**：
- `Series` 持有全系列统一画风 `style` 与角色/场景/道具资产库（`Prop`）。
- `StoryBible.seriesId` 指向系列；同系列内 `characters` / `locations` 的 `referenceImageUrl`（三视图/身份板/场景参考图）跨集复用，不逐集重抽。
- `Episode` 关联一个 `VideoProject`，记录集数、梗概与状态；同一系列的剧集共享上游视觉锚点，仅分镜（ShotList / PanelScript）逐集独立。
- 供应商字段、成本账本仍按集（`WorkflowRun`）记账，不进 `Series`。

---

## 3. 分层架构

图例：**【TS】** = TS 运行时（Node ≥22：React 客户端 + Electron 桌面壳 + Fastify 网关）；**【Py】** = Python 运行时（3.11：FastAPI AI worker）。两层运行时只经 `localhost` HTTP 通信。

```
┌──────────────────────────────────────────────────────────────┐
│ 【TS】L1 交互层：创作对话 / 工作台                               │
│   React client + Electron 桌面壳 + Fastify 网关（SSE 转发）     │
│   改剧本、聊分镜、逐镜/逐格确认、审批入口                        │
│   DSH 式事件循环（ReAct），有轮次/token 预算                     │
│   归属：不持有业务数据；持协议配置、静态资源、密钥加密引用        │
└───────────────────────────┬──────────────────────────────────┘
                            │ HTTP（localhost）· 契约 Pydantic/OpenAPI（TS 侧 Zod 镜像）
                            │ 结构化产物 + 版本快照
┌───────────────────────────▼──────────────────────────────────┐
│ 【Py】L2 规格层：StoryBible(共享) / ShotList / PanelScript       │
│   Pydantic 校验、不可变快照、一致性约束注入                       │
│   归属：规格快照（业务数据）                                     │
└───────────────┬──────────────────────────▲───────────────────┘
                │ 命令                      │ 事件 / 信号 / 进度
┌───────────────▼──────────────────────────┴───────────────────┐
│ 【Py】L3 编排层：持久化 Workflow Engine                          │
│   LangGraph(Python) + SQLite/Postgres checkpointer             │
│   并行镜头/画格分支、逐镜/逐格审批门、重试预算、恢复语义          │
│   归属：WorkflowRun / checkpoint / 事件（业务数据）              │
└───────────────┬──────────────────────────────────────────────┘
                │ 任务
┌───────────────▼──────────────────────────────────────────────┐
│ 【Py】L4 适配器层：LLM/Image/Video/TTS/Layout/Composer Port      │
│   ProtocolRegistry：默认协议预设 + 用户自定义模式                │
│   统一 submit → poll → cancel → estimateCost                   │
│   归属：无状态，不落业务库；provider adapter 全部在 Python 侧     │
└───────────────┬──────────────────────────────────────────────┘
                │
┌───────────────▼──────────────────────────────────────────────┐
│ 【Py】L5 基础设施：SQLite/Postgres + 本地目录/对象存储           │
│   + ffmpeg + Pillow(排版) + Prompt Registry                    │
│   归属：唯一业务数据所有者（DB / 资产 / CostLedger）             │
└──────────────────────────────────────────────────────────────┘
```

**运行时归属**：L1 属于 **TS 运行时**（Node ≥22）；L2–L5 属于 **Python 运行时**（3.11，FastAPI AI worker）。跨运行时只经 `localhost` HTTP，Python 不反向调用 TS；业务数据只存于 Python 侧（L2–L5），TS 网关不读写业务库（ADR-8）。

| 层 | 运行时归属 | 承载进程 | 数据职责 |
|----|-----------|----------|----------|
| L1 交互层 | TS（Node ≥22） | React client + Electron 主进程 + Fastify 网关 | 不持有业务数据；协议配置、静态资源、SSE 转发、密钥加密引用 |
| L2 规格层 | Python（3.11） | FastAPI worker | 规格快照：StoryBible / ShotList / PanelScript |
| L3 编排层 | Python（3.11） | FastAPI worker（LangGraph） | WorkflowRun / checkpoint / 事件 |
| L4 适配器层 | Python（3.11） | FastAPI worker | 无状态；provider adapter 与 ProtocolRegistry |
| L5 基础设施 | Python（3.11） | FastAPI worker | 唯一业务数据所有者：DB / 资产 / CostLedger |

**依赖方向**：L1 → L2 → L3 → L4 → L5。禁止反向 import；L3 不得直接调用 L1 的对话能力；L4 不得读取业务模型。跨层通信只能通过 Port / 命令 / 事件；跨运行时通信只能通过 HTTP。

---

## 4. 数据契约（领域模型）

> 业务数据全部落 **Python 侧**：SQLAlchemy 2 + aiosqlite（桌面版）/ asyncpg + Postgres（服务端版），详见 `tech-stack.md`。TS 网关不直连业务库。所有「版本化」实体采用「新建记录 + 旧记录标 `supersededById`」，不覆盖历史。

| 实体 | 关键字段 | 说明 |
|------|----------|------|
| `Series` | `id, title, genre, style, status` | 系列顶层容器；全系列统一画风，角色/场景/道具资产库 |
| `Episode` | `id, seriesId, index, title, synopsis, projectId, status` | 系列下的一集，关联一个 `VideoProject` |
| `Prop` | `id, seriesId, kind(prop\|costume\|scene\|vehicle\|other), name, description, referenceImageUrl, tags[]` | 跨集复用的道具/服装/场景/载具资产 |
| `VisualStyle` | `id, name, kind, description, promptPrefix, negativePrompt?, builtin` | 画风预设（P2）：`StoryBible.style` 可引用其 id 保证系列调性一致 |
| `VideoProject` | `id, sourceText, status, currentSpecVersionId, budgetLimit?, userSettingsId` | 产线根实体（单集）；`budgetLimit` 可空，用户自设 |
| `SpecVersion` | `id, projectId, version, kind, storyBibleJson, shotListJson?, panelScriptJson?, status, approvedAt, supersededById` | 不可变规格快照容器；StoryBible + 对应分镜的固化版本 |
| `StoryBible` | `id, projectId, seriesId?, version, characters[], locations[], style, constraints, approvedAt, supersededById` | 人物/场景/画风约束，全局唯一真相；`seriesId` 挂靠系列跨集复用 |
| `ShotList` | `id, projectId, bibleVersionId, version, shots[]` | 分镜表快照 |
| `Shot` | `id, shotListId, order, durationSec, location, characters[], visualPrompt, motionPrompt, audioCue, shotSize, cameraMovement, hook, emotion, sourceShotId, approvedKeyframeVersionId` | 单镜规格；`shotSize/cameraMovement/hook/emotion` 为结构化分镜维度，`sourceShotId` 保追溯链，`approvedKeyframeVersionId` 指向已批关键帧 |
| `PanelScript` | `id, projectId, bibleVersionId, version, readingDirection, pageSize, pages[]` | 动漫分格脚本快照（与 ShotList 分叉，ADR-7） |
| `Keyframe` | `id, shotId, version, prompt, refImages[], url, protocolId, modelId, qcResult, approvedAt, supersededById, inpaintJobId?` | 关键帧图片，多版本；`inpaintJobId` 记录局部重绘作业（P1） |
| `KeyframeApproval` | `id, keyframeId, shotId, decision, decidedAt` | 逐镜强制审批记录 |
| `VideoClip` | `id, shotId, keyframeId, version, jobId, protocolId, modelId, url, durationSec, qcResult, supersededById` | 视频片段 |
| `RenderJob` | `id, projectId, kind(video\|manga), status, outputUrl` | 合成/排版导出任务（短剧 `video` + 动漫 `manga` 合并一个实体） |
| `MangaPage` | `id, projectId, index, panels[], layoutSpec, status` | 漫画页，含分格布局 JSON |
| `MangaPanel` | `id, pageId, order, shape, visualPrompt, bubbleText[], imageUrl, approvedAt` | 漫画画格，逐格确认；重绘走「新建 + 旧格标废弃」，不保留多版本 |
| `CharacterAsset` | `id, characterId, seriesId?, kind(identity_board\|three_view\|expression_sheet), version, prompt, refImages[], imageUrl, protocolId, modelId, supersededById` | 角色身份板/三视图/表情表，跨格跨集复用的视觉锚点；版本化沿用「新建 + 旧记录标废弃」 |
| `AdaptationPlan` | `id, panelId, specId, version, kind(identify\|decided\|applied\|no_change), planJson, status` | FR-12.5 局部视觉/妆造适配计划：按画格版本化，不改写不可变规格 |
| `DialogueTranslation` | `id, specId, kind, language, sourceLanguage, shots{}, panels{}, createdAt` | FR-12.5 多语种译文快照（spec + language 唯一），源规格保持不可变 |
| `ProviderJob` | `jobKey, providerId, externalId?, degradeReason?, createdAt` | 真实 provider 异步作业映射 + 能力降级说明；独立表避免旧库迁移 |
| `WorkflowRun` | `id, projectId, kind(drama\|manga), specVersionId, status, currentStage, checkpointRef` | 一次产线运行，绑定不可变规格快照 |
| `WorkflowEvent` | `id, runId, type, payload, idempotencyKey, createdAt` | append-only 事件 |
| `CostLedger` | `id, runId, projectId, shotId?, kind, estimated, actual, currency, createdAt` | 消耗账本（非计费） |
| `ModelProtocol` | `id, name, mode(builtin\|custom), baseUrl, authScheme, requestMapping, responseMapping, capabilities, pricing, fallbackProtocolIds[]` | 协议预设或用户自定义；`fallbackProtocolIds` 为故障转移备用链；**注册/选择持久化落库，worker 启动时恢复**（决策 #36） |
| `UserCredential` | `id, protocolId, apiKeyRef, encryptedKey?, modelId, createdAt` | 用户自带 Key：`apiKeyRef` 为环境变量引用名；`encryptedKey` 为前端直填后 Fernet 加密的密文（决策 #37）；两者至少其一 |
| `CharacterLook` | `id, characterId, version, outfit, makeup, hairstyle, accessories[], episodeRange?, referenceImageUrl, supersededById` | 迭代一 FR-14 角色妆造：与身份特征分离的可变外观，换妆造不重建角色 |
| `QualityReport` | `id, assetId, kind(image\|video\|long_image), score, issues[{category, location, severity, suggestion}], modelVersion?, createdAt` | 迭代一 FR-16 质量检测结果：规则 + AI 辅助，评分不替代人工验收 |
| `GenerationCache` | `id, cacheKey(prompt+refImages+params+model 哈希), assetUrl, hitCount, expiresAt` | 迭代一 FR-20 生成缓存：命中不扣费，账本记 `cacheHit` |
| `CharacterConsistencyCheck` | `id, seriesId, characterId, checkedAssetIds[], similarity, driftPositions[], threshold, createdAt` | 迭代一 FR-17 跨画格/镜头一致性检测结果 |

> 迭代一新增实体（`CharacterLook / QualityReport / GenerationCache / CharacterConsistencyCheck`）与 PRD FR-14/16/17/20 对应，随里程碑 I1~I4 落库；任务状态机（FR-21）扩展 `GenerationJob.status` 枚举（`Queued` / `Retrying`），内容安全（FR-22）与分段导出（FR-18）复用既有 `RenderJob` / `GenerationJob` 扩展字段。契约以 Pydantic + Zod 双端冻结为唯一真源。

> **实现状态**：M0 已在 Python `models.py` 落库的表为 `VideoProject / WorkflowRun / WorkflowEvent / CostLedger / ModelProtocol / UserCredential / SpecVersion / Keyframe / VideoClip / MangaPage / MangaPanel / GenerationJob / Series / Episode / Prop`。`KeyframeApproval` 与 `RenderJob` 为设计实体，随 M2/M4 落库；`StoryBible / ShotList / Shot / PanelScript` 作为 `SpecVersion` 内的 JSON 快照承载（非独立表）。`Series / Episode / Prop` 已落库，系列化生产能力（`prd.md` FR-12）随 M6 实现。**规格 JSON 快照在落库前经 `modules/spec/service.py` 的 Pydantic 契约强校验**（`validate_story_bible` / `validate_shot_list` / `validate_panel_script`），`Shot` 的结构化字段不再退化为自由态。**恢复语义已落地**（`modules/workflow/`）：失败事件进入 `WAITING_RECOVERY` 并把当前阶段存入 `checkpoint_ref`；该状态下普通事件被闸门拒绝，仅 `resume_run` 显式恢复可清除并回到 checkpoint 阶段。**FR-12.5 相关表** `CharacterAsset / AdaptationPlan / DialogueTranslation` 与真实 provider 作业映射 `ProviderJob` 均已落库。

**不变量**：
- `VideoClip.keyframeId` 必须指向一个已通过 `KeyframeApproval` 的关键帧（ADR-3）；等价地，`Shot.approvedKeyframeVersionId` 必须已获批。
- `WorkflowRun.specVersionId` 一旦创建不可变；规格更新必须新建 run。
- `UserCredential.apiKeyRef` 只存密钥引用（如环境变量名或加密后的密文），事件与日志中不得出现明文。
- `MangaPanel` 必须逐格确认后才进入页面排版；`VideoClip` 必须逐镜确认关键帧后才进入视频阶段。两条产线的审批门互不替代。

---

## 5. 状态机与阶段流转

共享上游统一，进入产线后按 `WorkflowRun.kind`（`drama` / `manga`）分叉为两条独立状态链（ADR-7）。两条产线的审批门互不替代。

```
DRAFTING ──提交规格──> SPEC_READY ──人工确认──> SPEC_APPROVED
                                                    │
                                           启动 WorkflowRun
                                          kind = drama | manga
                                                    │
              ┌─────────────────────────────────────┴─────────────────────────────────────┐
              │ drama（短剧）                          manga（动漫）                        │
              ▼                                                                    ▼
        KEYFRAMING（每镜并行生成）                                       PANEL_GENERATING（每格并行生成）
              │                                                                    │
              ▼                                                                    ▼
   WAITING_KEYFRAME_APPROVAL（逐镜强制门）                            WAITING_PANEL_APPROVAL（逐格强制门）
     ├─ 通过 → 该镜进入视频阶段                                            ├─ 通过 → 该格进入页面排版
     └─ 驳回 → 重绘（≤3 次）→ 再次逐镜确认                                 └─ 驳回 → 重绘（≤3 次）→ 再次逐格确认
              │                                                                    │
              ▼                                                                    ▼
        VIDEO_GENERATING（每镜并行）                                      LAYOUT_RENDERING（气泡排版 + PNG/PDF 导出）
              │                                                                    │
              ▼                                                                    ▼
          CLIPS_QC                                                        COMPLETED
     ┌────────┴────────┐
  重试≤2次         通过/放弃
     └────────┬────────┘
              ▼
        COMPOSING（合成 + 字幕 + TTS 旁白）
              │
              ▼
          COMPLETED
```

**旁路状态**：`WAITING_RECOVERY`（失败待显式恢复）、`CANCELLED`、`FAILED`。

| 阶段 | 产线 | 进入条件 | 产物 | 人工门 | 失败处理 |
|------|------|----------|------|--------|----------|
| `DRAFTING` | 共享 | 用户进入创作对话 | StoryBible + ShotList / PanelScript 草稿 | 用户确认 | 材料不足 → 提示补全，不静默降级 |
| `SPEC_READY` | 共享 | 快照已写 | 冻结的 `specVersionId` | 规格确认 | 驳回 → 回到 DRAFTING |
| `KEYFRAMING` | 短剧 | 规格已确认 | 每镜 Keyframe（多版本） | **逐镜强制确认** | 生成失败/QC 不过 → 最多 3 次重绘；仍失败标记需人工 |
| `PANEL_GENERATING` | 动漫 | 规格已确认 | 每格 MangaPanel（图片） | **逐格强制确认** | 生成失败 → 最多 3 次重绘；仍失败标记需人工 |
| `VIDEO_GENERATING` | 短剧 | 该镜关键帧已逐镜确认 | 每镜 VideoClip | 片段审核 | 失败/QC 不过 → 最多 2 次重试；仍失败发信号回对话 |
| `LAYOUT_RENDERING` | 动漫 | 所有画格已逐格确认 | 气泡排版 + PNG/PDF | 发布前确认 | 排版失败 → 保留布局，可单独重跑导出 |
| `COMPOSING` | 短剧 | 所有片段已批准 | 成片 mp4 + 字幕 + 旁白 | 发布前确认 | ffmpeg 失败 → 保留时间轴，可单独重跑合成 |
| `COMPLETED` | 共享 | 成片/页面产出 | 成片 + 消耗审计报告（或页面/PDF） | — | — |

**硬规则**：
- 逐镜（短剧）与逐格（动漫）审批都是强制门，工作流不接受批量跳过；未获批准不得进入下一阶段。
- 局部质量问题不得自动升级为整条产线失败；有可用产物时降级为「质量债」继续。
- 只有明确的重规划指令、无可用产物、运行安全/数据完整性问题才暂停整条产线。
- 人工暂停只能通过显式信号恢复；后台轮询不得清除 `WAITING_RECOVERY`。

---

## 6. 关键流程

### 6.1 对话收敛 → 规格提交

1. 用户在对话中改剧本、聊分镜（ReAct，设 `recursion_limit` / token 预算，不无限闲聊）。
2. LLM 按 Pydantic schema 输出 `StoryBible` + 分镜（短剧 `ShotList` / 动漫 `PanelScript`，按产线二选一；Python worker 侧）；校验失败走 JSON repair，不用关键词兜底。
3. 展示结构化规格摘要；用户确认后写入不可变快照。
4. 工作流收到 `StartRun(specVersionId)`，创建 `WorkflowRun`（`kind` 决定下游分叉）。

### 6.2 关键帧生成 + 逐镜强制确认

1. 每镜一个并行分支：`KeyframePromptNode` 注入 `StoryBible` + 角色锚点 + 景别/运镜。
2. `ImagePort.estimateCost()` → 用户预算校验（若设） → `submit()` → `poll()` → 落库。
3. 图片 QC：尺寸/格式/明显失败校验；不通过则预算内重绘（≤3 次）。
4. **逐镜确认**：用户逐张查看并批准；未确认镜头停在 `WAITING_KEYFRAME_APPROVAL`。
5. 驳回的镜头重绘后再次逐镜确认；已批准镜头的审批记录写入 `KeyframeApproval`。

### 6.3 图生视频编排 + QC + 合成

1. `VideoPromptNode` 基于已批准关键帧生成运动提示词。
2. 组装参考图：`approvedKeyframe` → 角色设计稿 → 场景参考图；provider 不支持则降级 T2V 并记录。
3. `VideoPort.estimateCost()` → 用户预算校验 → `submit(idemKey)` → `poll()` → 下载 → 落库。
4. QC：时长、黑帧、解码失败、明显破损；不通过则有限重试（≤2 次）。
5. 人工审核片段；驳回则发信号回对话，用户调整提示词后 `resume`。
6. 全部通过 → `ComposerPort` 按时间轴合成：拼接、转场、字幕 → 成片 + 消耗审计报告。

### 6.4 动漫分格生成 + 逐格确认 + 排版导出

1. 从已确认的 `StoryBible` 生成 `PanelScript`：分页、分格形状、阅读顺序（`PanelScriptNode`）。
2. 每格一个并行分支：`PanelPromptNode` 注入 `StoryBible` + 角色设计稿 + 场景参考图。
3. `ImagePort.estimateCost()` → 用户预算校验（若设） → `submit()` → `poll()` → 落库。
4. 图片 QC：尺寸/格式/明显失败校验；不通过则预算内重绘（≤3 次）。
5. **逐格确认**：用户逐张批准；未确认画格停在 `WAITING_PANEL_APPROVAL`，审批记录写入。
6. 全部通过 → `LayoutPort.composePages()` 叠加气泡与文字、页面排版 → PNG / PDF 导出 + 消耗审计报告。

### 6.5 局部视觉/妆造适配（FR-12.5，P2 可选）

三段式：**识别 → 决策 → 执行**；不改写不可变规格快照，适配结果按画格版本化落 `AdaptationPlan`。

1. **识别**：结构化 `observations` 或画格 `visualIssues` 给出 8 个维度的问题：妆容 / 发型头饰 / 服装配饰 / 面部 / 身体 / 光影 / 背景 / 特效。真实视觉模型接入后只替换取数来源，契约不变。
2. **决策**：每个目标带权限层级（固定 / 半固定 / 状态 / 镜头特征）、保护区域与继承/融合/验收约束。固定特征锁死并记录冲突；严重度 `none/minor/major/critical` 映射为「保持 / 微调 / 替换 / 重构」。规则优先级硬约束：**剧情正确性 > 角色一致性 > 时空 > 连续性**，之后才是情绪 > 审美 > 细节；表情属状态特征而非固定脸型。
3. **执行**：全保持 → 记 `no_change`，不触发重绘；非保持目标 → 生成计划并调用 `regenerate_panel(mask=...)` 走 `InpaintPort` 局部重绘，避免整图重抽导致的角色漂移；不支持 inpaint 的 provider 降级整图重绘并记 `degradeReason`。
4. 入口：`POST /panels/{id}/adapt`（`observations/directives/maskImageUrl/protocolId`）、`GET /panels/{id}/adaptations`；多语种译配走 `POST/GET /specs/{id}/translations`，译文在短剧合成与动漫排版时按需覆盖对白视图。
5. 边界：识别当前由结构化输入驱动（非真实视觉识别）；与 ADR-11 的图像/视频 provider 独立配置一致，适配只消耗图像能力，不触发视频模型。

---

## 7. 接口契约

### 7.1 ProtocolRegistry（双模协议）

```ts
interface ProtocolDescriptor {
  id: string;
  name: string;
  mode: 'builtin' | 'custom';
  baseUrl: string;
  authScheme: 'bearer' | 'header' | 'none';
  requestMapping: Record<string, unknown>;   // 自定义模式可编辑
  responseMapping: Record<string, unknown>;
  capabilities: {
    supportsRefImages: boolean;
    maxRefImages?: number;              // 身份板/多参考图能力上限
    supportsFirstLastFrame?: boolean;   // 首尾帧插值能力
    supportsImageToVideo: boolean;
    maxDurationSec?: number;
    nativeAudio?: boolean;              // 是否原生产音
    supportsAudioInput?: boolean;       // 是否可带入自定义音频
    supportsVoiceCloning?: boolean;     // 声音克隆（搁置，字段保留）
    supportsInpainting?: boolean;       // 局部重绘（修补穿帮细节，不整张重抽）
    supportsOutpainting?: boolean;      // 扩图（补背景/改变画幅）
  };
  pricing?: {
    costPerImage?: number;
    costPerSecond?: number;
    costPer1kChars?: number;            // TTS 预估
    currency: string;
  };
}
```

- 默认预设：一次内置多家开箱即用的协议模板，用户只填 API Key 与模型 ID。
- 自定义模式：用户编辑 `baseUrl`、`requestMapping`、`authScheme`，适配任意接口。
- 前端选项来自注册表数据，不写死厂商枚举。

### 7.2 GenerationPort

```ts
interface GenerationPort<Req, Job> {
  capabilities(): Capabilities;
  estimateCost(req: Req): CostEstimate;
  submit(req: Req): Promise<Job>;      // 幂等：idemKey 相同直接返回已有 job
  poll(jobId: string): Promise<Job>;
  cancel(jobId: string): Promise<void>;
}

interface GenerationJob {
  jobId: string;
  status: 'pending' | 'running' | 'done' | 'failed' | 'cancelled';
  resultUrl: string | null;           // 真实 provider 资产落地为 file://
  error: string | null;
  estimatedCost: number;
  actualCost: number | null;
  degradeReason?: string | null;      // 不支持的 ControlNet / 参考图 / 尾帧等已忽略并说明
}
```

**视频请求（补齐首尾帧与音轨开关）**：

```ts
interface VideoGenerationRequest {
  prompt: string;
  negativePrompt?: string;
  keyframeUrl?: string;         // 已批准关键帧，优先作为参考图
  firstFrameUrl?: string;
  lastFrameUrl?: string;        // 首尾帧插值
  refImages?: string[];
  aspectRatio: string;
  durationSec: number;
  muteGeneratedAudio?: boolean; // 默认 true：自配音场景静音原生音轨
  idemKey: string;
}
```

**TTS Port（音频链，P0；声音高级能力搁置）**：

```ts
interface TTSPort extends GenerationPort<TTSRequest, TTSJob> {
  synthesize(req: {
    text: string;
    voiceId: string;
    speed?: number;              // 配音时长自适应的第一层手段
    emotion?: string;
    language?: string;
    authorizedForCloning?: boolean;  // 声音克隆授权标记
  }): Promise<TTSJob>;
}
```

**Layout Port（动漫页面排版）**：

```ts
interface LayoutPort {
  composePages(req: {
    panels: Array<{
      imageUrl: string;
      shape: 'rect' | 'tall' | 'wide' | 'circle';
      bubbleText?: string[];
      bubblePosition?: { x: number; y: number };
    }>;
    pageSize: 'a4' | 'webtoon';
    readingDirection: 'ltr' | 'rtl' | 'vertical';
    format: 'png' | 'pdf';
    idemKey: string;            // 幂等键
  }): Promise<{ outputUrl: string; format: 'png' | 'pdf' }>;
}
```

**Inpaint Port（局部重绘，P1；修补穿帮细节）**：

> 关键帧/画格「脸崩了但动作好」「手指/配饰出错」时，框选局部重绘，避免整张重抽、省成本。能力由 `capabilities.supportsInpainting` 声明，不支持时降级为整图重绘并记录。

```ts
interface InpaintPort extends GenerationPort<InpaintRequest, GenerationJob> {
  inpaint(req: {
    sourceImageUrl: string;   // 原图（已生成的关键帧/画格）
    maskImageUrl: string;     // 遮罩图（白=重画区域，黑=保留）
    prompt: string;           // 重绘内容描述
    negativePrompt?: string;
    maskMode: 'replace' | 'expand';  // replace=局部重绘，expand=扩图
    strength?: number;        // 重绘强度 0~1，控制保留程度
    refImages?: string[];
    idemKey: string;
  }): Promise<GenerationJob>;
}
```

### 7.3 工作流命令与信号

```
StartRun(specVersionId)
ApproveSpec(runId)
ApproveKeyframe(runId, shotId, keyframeId)   // 逐镜强制，单镜调用（短剧）
RejectKeyframe(runId, shotId, reason)
ApprovePanel(runId, pageId, panelId)         // 逐格强制，单格调用（动漫）
RejectPanel(runId, panelId, reason)
ApproveClip(runId, shotId)
RejectClip(runId, shotId, reason)
SetBudget(runId, limit)                      // 用户自设，可空
CancelRun(runId)
ResumeFromRecovery(runId)                    // 仅显式调用可清除 WAITING_RECOVERY
```

### 7.4 事件类型（最小集）

```
spec.committed / spec.approved
keyframe.submitted / keyframe.completed / keyframe.failed
keyframe.approval_requested / keyframe.approved / keyframe.rejected
panel.submitted / panel.completed / panel.approval_requested / panel.approved / panel.rejected
video.submitted / video.completed / video.failed / video.qc_passed / video.qc_failed
clip.approval_requested / clip.approved / clip.rejected
budget.estimated / budget.exceeded
render.started / render.completed
provider.failover
run.completed / run.failed / run.cancelled
```

事件 payload 必须含 `runId`、实体 id、`idempotencyKey`，且不含任何密钥信息。

### 7.5 能力分层配置接口（ADR-11 落地）

```
GET  /config/providers            // 三个角色的当前配置 + 可选预设；apiKeyRef 只有引用名
POST /config/providers/select     // { role, providerId, model?, baseUrl?, apiKeyRef? }，拒绝明文 Key
GET  /config/media                // ffmpeg 路径、输出目录、可用性（无需 API Key）
POST /production/plan             // { mode: slideshow|image_to_video|hybrid } → 链路/可行性
POST /media/stitch                // 多图纵向拼接长图（无 AI API）
POST /media/slideshow             // 图片合成视频：真实 FFmpeg → MP4（无需视频生成模型；stdout/stderr 重定向临时文件而非管道）
```

- 环境变量样例见 `worker/.env.example`；未配置 provider 时对应端口回退 mock，保持无 Key 开发链路可用。
- `slideshow` 的 `requiresVideoModel=false`；只有 `image_to_video` / `hybrid` 需要视频 provider。
- 适配相关：`POST /panels/{id}/adapt`、`GET /panels/{id}/adaptations`、`POST/GET /specs/{id}/translations`。
- **网关代理**：TS Fastify 网关已注册上述全部业务路由（含规格/审批/关键帧/视频/画格/运行/凭证/渲染），请求原样转发到 worker，网关不持有业务数据；`POST /config/providers/select` 与 `POST /production/plan` 先用 Zod 镜像契约做网关侧校验（失败 400、不跨进程），权威校验仍在 worker。实现见 `server/src/routes/business.ts`。

---

## 8. 一致性、失败与密钥策略

### 8.1 视觉一致性

- 唯一真相：`StoryBible` 的角色、场景、画风、约束；每个提示词节点强制注入。
- 锚点链：角色设计稿 → 关键帧 → 视频参考图。
- location 先做同名归一，再生成场景参考图。
- 禁止各镜头独立生成角色外观描述。
- **系列级复用（ADR-9）**：同系列的 `characters` / `locations` 参考图（三视图/身份板/场景参考图）跨集复用，不逐集重抽；`Prop` 资产库提供道具/服装/场景/载具的可复用参考。
- **画风统一（P2）**：`StoryBible.style` 可引用 `VisualStyle` 预设 id（如 `anime-clean` / `guofeng-ink` / `cyberpunk-neon`），`promptPrefix` 在每个生成节点前统一注入，`negativePrompt` 作为该画风通用负面词，保证整部剧视觉调性一致。
- **跨集一致性校验（M6）**：`GET /series/{seriesId}/consistency` 只读比较各集 APPROVED 规格的画风、角色集合、`appearance/costume/referenceImageUrl` 锚点与系列级 `CharacterAsset`，并检测重复生成身份板/三视图；返回 `consistent` / `verified` / `checks` / `issues`，不修改规格快照。
- **批量导出产物目录（M6）**：沿用 `WORKER_<KIND>_OUTPUT_DIR` → `./data/<kind>` 约定，新增 `WORKER_EXPORT_OUTPUT_DIR`（默认 `./data/exports`）；`POST /series/{seriesId}/batch {"action":"export","aspectRatio":"16:9|9:16"}` 在 `<root>/<series>/<16x9|9x16>/` 落 `manifest.json`、`episode-NN/episode.json` 与从 `RenderJob.outputUrl` 复制的真实文件；`mock://` / 远程 URL 记 `skipped`，不重新生成。

### 8.2 重试预算

| 步骤 | 最大重试 | 超出后行为 |
|------|----------|------------|
| 关键帧生成 | 3 次 | 标记需人工，不阻塞其他镜头 |
| 局部重绘（Inpainting） | 3 次 | 回退为整图重绘或标记需人工（P1） |
| 视频生成 | 2 次 | 发信号回对话，等待用户决策 |
| 合成 | 2 次 | 保留时间轴，人工介入 |

重试必须幂等：`idemKey` 相同则复用已有作业结果，避免重复消耗用户 Key。

### 8.3 密钥与成本

- API Key 只存加密引用；不得进入事件、日志、提示词上下文或前端响应。
- **桌面端实现**：Electron 主进程 `safeStorage`（Windows DPAPI）加密落 `%APPDATA%/VideoProductionStudio/credentials.json`；渲染进程经 preload IPC 只提交一次明文并拿到 `env:XXX` 引用，列表接口不返回密钥值。主进程是唯一解密点，在 spawn worker 时注入环境变量；网关与 SQLite 全程不见明文。凭证名仅允许 `*_API_KEY`，防止覆盖 `PATH` 等进程变量；密钥轮换需重启应用。
- **自建 Web**：由部署方把 Key 注入 worker 进程环境（systemd / Docker secrets），同样只向 `/config/providers/select` 传 `env:XXX` 引用；明文 Key 永不进仓库或 API 请求体。
- 成本按实际消耗（含重试与废弃）记入 `CostLedger`，仅供用户核对，不触发扣费。
- 用户自设预算上限（可选）；超限阻断并请求确认，默认不设限。

---

## 9. 项目结构与技术栈

> 独立项目，从零搭建，不复用任何既有项目代码。

```
VideoProductionStudio/
  package.json / pnpm-workspace.yaml / tsconfig.base.json
  shared/          # 【TS】Zod schema、领域类型、事件契约（Python Pydantic 契约的镜像）
  server/          # 【TS 网关】只做代理与配置，不持有业务数据
    src/app/       # 启动与路由挂载
    src/platform/  # config / protocol 配置 / 静态资源 / SSE 转发 / 密钥加密引用
  worker/                    # 【Python AI worker】FastAPI + LangGraph + SQLAlchemy，唯一业务数据所有者
    pyproject.toml
    app/
      main.py                # FastAPI 启动
      config.py
      db.py                  # SQLAlchemy + aiosqlite
      models.py              # SQLAlchemy ORM（业务数据所有者）
      prompting/             # Prompt Registry
      modules/
        spec/                # 对话收敛、StoryBible、ShotList、版本快照
        keyframe/            # 关键帧生成、QC、逐镜审批
        video/               # 视频编排、QC、片段审批
        render/              # ffmpeg 合成、字幕（短剧）
        manga/               # 分格脚本、逐格图片、气泡与页面排版、导出（动漫）
        protocols/           # ProtocolRegistry、默认预设、自定义模式
        cost/                # 预估、预算、账本
  client/          # 【TS】React 工作台（Web 与桌面共用）
  desktop/         # 【TS】Electron 主进程 / preload / electron-builder（拉起 gateway + worker）
  docs/            # architecture / prd / tech-stack / 后续 wiki
```

> 归属说明：`server/` 与 `client/`、`desktop/`、`shared/` 属于 TS 运行时；所有业务模块（spec / keyframe / video / render / manga / protocols / cost）与业务数据表都归属 `worker/` 的 Python 运行时。TS → Python 只通过 localhost HTTP，Python 不反向调用 TS。

| 项 | 起步 | 生产演进 |
|----|------|----------|
| 运行时 | TS 网关（Node ≥22）+ Python worker（3.11，uv 管理） | 不变 |
| 工作流引擎 | LangGraph Python `StateGraph` + checkpointer | Temporal |
| 队列 | 桌面无外部依赖；服务端 Celery/Redis | Temporal 任务队列 |
| 结构化输出 | Pydantic v2（契约源）+ TS Zod 镜像 | 由 OpenAPI 生成 TS 客户端 |
| 存储 | SQLAlchemy + aiosqlite（桌面）/ Postgres（服务端） | 不变 |
| 合成 | ffmpeg 随包二进制 | 独立合成服务 |
| 协议接入 | 默认预设 + 自定义模式（Python 侧） | 预设库扩充 + 能力声明 |

**混合运行时原因**：桌面壳与前端同源 TS 集成最顺；AI 编排与 provider 生态在 Python 更完整。Python 为唯一业务数据所有者，TS 网关只做代理与配置。

### 里程碑

| 里程碑 | 范围 | Exit Criteria |
|--------|------|----------------|
| M0 | ProtocolRegistry、Port 契约、数据模型、事件/账本表 | ✅ 类型检查通过；✅ mock 跑通 submit/poll 与幂等 |
| M1 | 对话收敛 + 规格快照 | 产出并确认 StoryBible + ShotList，快照不可变 |
| M2 | 关键帧 + 逐镜强制审批；动漫分格脚本 + 逐格图片 | 短剧未逐镜确认不进视频；动漫未逐格确认不进排版 |
| M3 | 视频编排 + QC + 有限重试 | 单镜失败重跑不影响其他镜头 |
| M4 | 合成 + 字幕 + TTS 旁白；动漫气泡排版 + PDF 导出 | 产出带旁白 mp4 + SRT；产出漫画页/PDF |
| M5 | 自定义协议 + 预算 + 恢复语义 | 自定义模式接入成功；中断可显式恢复 |

---

## 10. 风险与开放问题

| 风险 | 影响 | 缓解 |
|------|------|------|
| 逐镜确认导致操作量大 | 用户需确认每个镜头 | 已明确选择逐镜强制；用缩略图网格 + 键盘快捷键降低单镜成本 |
| 自定义协议配置错误 | 调用失败 | 提供连接测试与请求预览；错误回显到配置页 |
| 用户 Key 泄露 | 安全事故 | 加密存储 + 引用隔离 + 日志脱敏 |
| 参考图本地 URL 不可访问 | I2V 降级 T2V | 按 capabilities 决定 base64 内联或临时上传；降级写事件 |
| 素材版本泛滥 | 存储成本上升 | 版本上限 + 归档策略；前端版本抽屉 |
| 供应商变动 | 产线中断 | Port + 能力声明；新增 adapter 不改核心；任务可基于快照重放 |

**已决策**：默认预设一次内置多家、预算默认关闭、自定义协议配置在设置页、基础 TTS 为 P0、声音高级能力搁置、桌面包不做体积/功能限制。详见 `decisions.md`。

**剩余开放问题（P2）**：官方 Docker 镜像、文档站是否单独部署、是否扩展 macOS/Linux、原生音轨默认模式。

---

## 11. 迭代一契约设计（FR-14~22）

> 状态：规划草案（待契约冻结）。迭代一 PRD 见 `docs/迭代一/prd.md`，实施计划见 `docs/迭代一/implementation-plan.md`。本节只给契约与实体设计骨架，落地时先冻结契约再动实现（延续 M1「协议冻结」纪律）。

### 11.1 妆造分离（FR-14）

```
Character（身份特征，固定）
  identity_profile: { faceShape, features, eyeColor, skinTone, marks, voice }
  └─ CharacterLook（可变妆造，多版本）
       outfit / makeup / hairstyle / accessories[] / episodeRange? / referenceImageUrl
```

- 规则：`Character` 与 `CharacterLook` 分离；生成时「身份锚点 + 当前妆造」注入提示词与参考图，二者不可互相覆盖。
- 实体：`CharacterLook`（版本化，换妆造标旧版 `supersededById`）。

### 11.2 质量检测（FR-16）

```
QualityReport
  kind: image | video | long_image
  score: 0~1
  issues: [{ category, location, severity(none|minor|major|critical), suggestion }]
```

- 图片维度：身份一致性/面部/手部/多余肢体/服装/配饰/模糊/乱码/背景/光影。
- 视频维度：黑屏/变脸/动作/闪烁/音画同步/镜头缺失/时长。
- 长图维度：画格顺序/跨格漂移/对白溢出/气泡遮挡/间距/空白/乱码/清晰度。
- 评分不替代人工验收（决策 #34）。

### 11.3 一致性检测（FR-17）

```
CharacterConsistencyCheck
  characterId, checkedAssetIds[], similarity, driftPositions[], threshold
```

- 只读，不改写不可变快照与已批准产物。

### 11.4 长图分段导出（FR-18）

- 复用 `RenderJob`，扩展 `segmentSpec`（分段/分页/切片边界）；切片不得切断气泡或画格。

### 11.5 生成缓存（FR-20）

```
GenerationCache
  cacheKey = hash(prompt + refImages + params + model)
  assetUrl, hitCount, expiresAt
```

- 命中返回既有产物，`CostLedger` 记 `cacheHit`；资产版本更新时关联缓存失效。

### 11.6 任务状态机补全（FR-21）

- `GenerationJob.status` 枚举扩展：`Pending | Queued | Running | Retrying | Success | Failed | Cancelled`。
- 失败处理：超时重试、限流进 `Queued`、参数错误提示、部分成功保留不重复扣费。

### 11.7 内容安全（FR-22）

- 上传检查 + 生成审核 + 违规拦截 + 来源记录 + 举报。契约：`ModerationResult { passed, reason, source }`。

### 11.8 网关 ↔ worker 路由对照表（防漏代理）

网关（`server/src/routes/`）是纯转发层，不含业务逻辑（ADR-8）。**新增 worker 端点时，必须同步在网关登记代理路由**，否则前端经 `/api` 会命中 404（历史上已多次漏登：`/credentials/key`、迭代一 9 个新路由）。

| Worker 端点 | 方法 | 网关登记文件 | 状态 |
|---|---|---|---|
| `/health` | GET | `routes/health.ts` | ✅ |
| `/protocols` | GET/POST/DELETE | `routes/protocols.ts` | ✅ |
| `/protocols/{id}/test-connection` | POST | `routes/protocols.ts` | ✅ |
| `/styles` | GET | `routes/business.ts` | ✅ |
| `/config/providers` | GET | `routes/business.ts` | ✅ |
| `/config/providers/select` | POST | `routes/business.ts`（Zod 门） | ✅ |
| `/config/media` | GET | `routes/business.ts` | ✅ |
| `/llm/test` | POST | `routes/business.ts` | ✅ |
| `/projects/{id}/budget` | GET/PUT | `routes/business.ts`（PUT 过 Zod 门） | ✅ |
| `/production/plan` | POST | `routes/business.ts`（Zod 门） | ✅ |
| `/media/stitch`、`/media/slideshow` | POST | `routes/business.ts` | ✅ |
| `/credentials` | GET/POST | `routes/business.ts` | ✅ |
| `/credentials/key` | POST | `routes/business.ts` | ✅（决策 #37） |
| `/projects/{id}/generate-spec` | POST | `routes/business.ts` | ✅ |
| `/projects/{id}/specs` | GET/POST | `routes/business.ts` | ✅ |
| `/specs/{id}` | GET | `routes/business.ts` | ✅ |
| `/specs/{id}/approve`、`/reject` | POST | `routes/business.ts` | ✅ |
| `/specs/{id}/keyframes` | POST | `routes/business.ts` | ✅ |
| `/keyframes/{id}/regenerate`、`/approve`、`/reject` | POST | `routes/business.ts` | ✅ |
| `/specs/{id}/videos` | POST/GET | `routes/business.ts` | ✅ |
| `/specs/{id}/compose` | POST | `routes/business.ts` | ✅ |
| `/specs/{id}/panels` | POST | `routes/business.ts` | ✅ |
| `/panels/{id}/approve`、`/reject`、`/regenerate`、`/adapt` | POST | `routes/business.ts` | ✅ |
| `/panels/{id}/adaptations` | GET | `routes/business.ts` | ✅ |
| `/specs/{id}/compose-pages` | POST | `routes/business.ts` | ✅ |
| `/specs/{specId}/characters/{id}/reference-assets` | POST | `routes/business.ts` | ✅ |
| `/characters/{id}/reference-assets` | GET | `routes/business.ts` | ✅ |
| `/characters/{id}/looks` | POST/GET | `routes/business.ts` | ✅（FR-14） |
| `/characters/{id}/consistency` | POST | `routes/business.ts` | ✅（FR-17） |
| `/specs/{id}/translations` | POST/GET | `routes/business.ts` | ✅ |
| `/specs/{id}/translations/{lang}` | GET | `routes/business.ts` | ✅ |
| `/series` | GET/POST | `routes/business.ts`（POST 过 Zod 门） | ✅ |
| `/series/{id}` | GET | `routes/business.ts` | ✅ |
| `/series/{id}/episodes`、`/props` | POST | `routes/business.ts`（Zod 门） | ✅ |
| `/series/{id}/reuse-context`、`/consistency` | GET | `routes/business.ts` | ✅ |
| `/series/{id}/batch` | POST | `routes/business.ts`（Zod 门） | ✅ |
| `/runs` | POST/GET | `routes/business.ts` | ✅ |
| `/runs/{id}` | GET | `routes/business.ts` | ✅ |
| `/runs/{id}/events` | POST/GET | `routes/business.ts` | ✅ |
| `/runs/{id}/resume` | POST | `routes/business.ts` | ✅ |
| `/render/layout` | POST | `routes/business.ts` | ✅ |
| `/render/layout/segments` | POST | `routes/business.ts` | ✅（FR-18） |
| `/quality/check` | POST | `routes/business.ts` | ✅（FR-16） |
| `/cache/lookup`、`/cache/put` | POST | `routes/business.ts` | ✅（FR-20） |
| `/cache/{key}` | DELETE | `routes/business.ts` | ✅（FR-20） |
| `/moderation/check` | POST | `routes/business.ts` | ✅（FR-22） |
| `/mock/*` | POST/GET | 不代理（仅 worker 本地测试用） | — |

> 维护约定：worker 新增 `@app.*` 路由时，同步在本表登记并确认网关有对应 `proxy`；迭代一新增路由集中在 `business.ts` 末尾的「I2~I4」注释块。

---

## 12. 相关文档

- `prd.md`：本架构对应的产品需求文档（P0 基线）。
- `迭代一/prd.md`：迭代一增量需求（FR-14~22）。
- `迭代一/implementation-plan.md`：迭代一实施计划。
- `tech-stack.md`：前后端技术栈与 Windows 桌面 exe 交付方案（含双模存储修正）。
- `research/generation-technical-notes.md`：生成链路技术调研（剧本、人物、场景、视频、音频）。
- `static-manga-gap.md`：静态连贯动漫能力的**实现状态核对**——记录文档承诺与代码实现的差距。
