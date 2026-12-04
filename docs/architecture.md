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
| `VideoProject` | `id, sourceText, status, currentSpecVersionId, budgetLimit?, userSettingsId` | 产线根实体；`budgetLimit` 可空，用户自设 |
| `StoryBible` | `id, projectId, version, characters[], locations[], style, constraints, approvedAt, supersededById` | 人物/场景/画风约束，全局唯一真相 |
| `ShotList` | `id, projectId, bibleVersionId, version, shots[]` | 分镜表快照 |
| `Shot` | `id, shotListId, order, durationSec, location, characters[], visualPrompt, motionPrompt, audioCue` | 单镜规格 |
| `Keyframe` | `id, shotId, version, prompt, refImages[], url, protocolId, modelId, qcResult, approvedAt, supersededById` | 关键帧图片，多版本 |
| `KeyframeApproval` | `id, keyframeId, shotId, decision, decidedAt` | 逐镜强制审批记录 |
| `VideoClip` | `id, shotId, keyframeId, version, jobId, protocolId, modelId, url, durationSec, qcResult, supersededById` | 视频片段 |
| `RenderJob` | `id, projectId, timelineSpec, outputUrl` | 短剧视频合成任务 |
| `MangaPage` | `id, projectId, index, layoutSpec, status` | 漫画页，含分格布局 JSON |
| `MangaPanel` | `id, pageId, order, shape, visualPrompt, bubbleText[], imageUrl, approvedAt, supersededById` | 漫画画格，逐格确认 |
| `MangaRenderJob` | `id, projectId, outputUrl, format(png\|pdf), status` | 页面排版导出任务 |
| `WorkflowRun` | `id, projectId, specVersionId, status, currentStage, checkpointRef` | 一次产线运行，绑定不可变规格快照 |
| `WorkflowEvent` | `id, runId, type, payload, idempotencyKey, createdAt` | append-only 事件 |
| `CostLedger` | `id, runId, shotId?, kind, estimated, actual, currency, createdAt` | 消耗账本（非计费） |
| `ModelProtocol` | `id, name, mode(builtin\|custom), baseUrl, authScheme, requestMapping, responseMapping, capabilities, pricing` | 协议预设或用户自定义 |
| `UserCredential` | `id, protocolId, apiKeyRef, modelId, createdAt` | 用户自带 Key 的引用（加密存储，不明文落库） |

**不变量**：
- `VideoClip.keyframeId` 必须指向一个已通过 `KeyframeApproval` 的关键帧（ADR-3）。
- `WorkflowRun.specVersionId` 一旦创建不可变；规格更新必须新建 run。
- `UserCredential.apiKeyRef` 只存密钥引用（如环境变量名或加密后的密文），事件与日志中不得出现明文。
- `MangaPanel` 必须逐格确认后才进入页面排版；`VideoClip` 必须逐镜确认关键帧后才进入视频阶段。两条产线的审批门互不替代。

---

## 5. 状态机与阶段流转

```
DRAFTING ──提交规格──> SPEC_READY ──人工确认──> SPEC_APPROVED
                                                    │
                                             启动 WorkflowRun
                                                    │
                                    KEYFRAMING（每镜并行生成）
                                                    │
                           ┌────────────────────────┴────────────────────────┐
                           │  逐镜 WAITING_KEYFRAME_APPROVAL（强制人工门）      │
                           │  ├─ 通过 → 该镜进入视频阶段                       │
                           │  └─ 驳回 → 重绘（≤3 次）→ 再次逐镜确认             │
                           └────────────────────────┬────────────────────────┘
                                              KEYFRAMES_APPROVED
                                                    │
                                    VIDEO_GENERATING（每镜并行）
                                                    │
                                              CLIPS_QC
                                         ┌──────────┴──────────┐
                                    重试≤2次              通过/放弃
                                         └──────────┬──────────┘
                                              CLIPS_APPROVED
                                                    │
                                              COMPOSING
                                                    │
                                              COMPLETED
```

**旁路状态**：`WAITING_APPROVAL`（规格/片段审批）、`WAITING_RECOVERY`（失败待显式恢复）、`CANCELLED`、`FAILED`。

| 阶段 | 进入条件 | 产物 | 人工门 | 失败处理 |
|------|----------|------|--------|----------|
| `DRAFTING` | 用户进入创作对话 | StoryBible + ShotList 草稿 | 用户确认 | 材料不足 → 提示补全，不静默降级 |
| `SPEC_READY` | 快照已写 | 冻结的 `specVersionId` | 规格确认 | 驳回 → 回到 DRAFTING |
| `KEYFRAMING` | 规格已确认 | 每镜 Keyframe（多版本） | **逐镜强制确认** | 生成失败/QC 不过 → 最多 3 次重绘；仍失败标记需人工 |
| `VIDEO_GENERATING` | 该镜关键帧已逐镜确认 | 每镜 VideoClip | 片段审核 | 失败/QC 不过 → 最多 2 次重试；仍失败发信号回对话 |
| `COMPOSING` | 所有片段已批准 | 成片 mp4 + 字幕 | 发布前确认 | ffmpeg 失败 → 保留时间轴，可单独重跑合成 |
| `COMPLETED` | 成片产出 | 成片 + 消耗审计报告 | — | — |

**硬规则**：
- 逐镜审批是强制门，工作流不接受批量跳过；未获批准的镜头不得创建视频任务。
- 局部质量问题不得自动升级为整条产线失败；有可用产物时降级为「质量债」继续。
- 只有明确的重规划指令、无可用产物、运行安全/数据完整性问题才暂停整条产线。
- 人工暂停只能通过显式信号恢复；后台轮询不得清除 `WAITING_RECOVERY`。

---

## 6. 关键流程

### 6.1 对话收敛 → 规格提交

1. 用户在对话中改剧本、聊分镜（ReAct，设 `recursion_limit` / token 预算，不无限闲聊）。
2. LLM 按 Pydantic schema 输出 `StoryBible` + `ShotList`（Python worker 侧）；校验失败走 JSON repair，不用关键词兜底。
3. 展示结构化规格摘要；用户确认后写入不可变快照。
4. 工作流收到 `StartRun(specVersionId)`，创建 `WorkflowRun`。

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
  }): Promise<{ outputUrl: string }>;
}
```

### 7.3 工作流命令与信号

```
StartRun(specVersionId)
ApproveSpec(runId)
ApproveKeyframe(runId, shotId, keyframeId)   // 逐镜强制，单镜调用
RejectKeyframe(runId, shotId, reason)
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
video.submitted / video.completed / video.failed / video.qc_passed / video.qc_failed
clip.approval_requested / clip.approved / clip.rejected
budget.estimated / budget.exceeded
render.started / render.completed
run.completed / run.failed / run.cancelled
```

事件 payload 必须含 `runId`、实体 id、`idempotencyKey`，且不含任何密钥信息。

---

## 8. 一致性、失败与密钥策略

### 8.1 视觉一致性

- 唯一真相：`StoryBible` 的角色、场景、画风、约束；每个提示词节点强制注入。
- 锚点链：角色设计稿 → 关键帧 → 视频参考图。
- location 先做同名归一，再生成场景参考图。
- 禁止各镜头独立生成角色外观描述。

### 8.2 重试预算

| 步骤 | 最大重试 | 超出后行为 |
|------|----------|------------|
| 关键帧生成 | 3 次 | 标记需人工，不阻塞其他镜头 |
| 视频生成 | 2 次 | 发信号回对话，等待用户决策 |
| 合成 | 2 次 | 保留时间轴，人工介入 |

重试必须幂等：`idemKey` 相同则复用已有作业结果，避免重复消耗用户 Key。

### 8.3 密钥与成本

- API Key 只存加密引用；不得进入事件、日志、提示词上下文或前端响应。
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

## 11. 相关文档

- `prd.md`：本架构对应的产品需求文档。
- `tech-stack.md`：前后端技术栈与 Windows 桌面 exe 交付方案（含双模存储修正）。
- `research/generation-technical-notes.md`：生成链路技术调研（剧本、人物、场景、视频、音频）。
