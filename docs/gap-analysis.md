# 技术栈能力差距分析：调研结论 vs 已定技术栈

> 日期：2026-12-03（**已闭环，2026-12-04 归档**）
> 关联：`architecture.md`、`prd.md`、`tech-stack.md`、`research/generation-technical-notes.md`
> 目的：逐项核对调研出的能力是否已被当前技术栈覆盖，找出缺口并给出补齐方案
>
> ⚠️ **本文为编写时点的快照，其中 G1–G6 缺口与第 4 节契约补丁已全部并入 `architecture.md` §4/§7，结论「动漫需补分格排版层」已过时**——`LayoutPort` / `MangaPage` / `MangaPanel` 已补入架构。后续以 `architecture.md` 为唯一真源，本文仅作决策留档，不再更新。

---

## 1. 结论

**主干能力具备，可以直接开工 M0–M4；双产线共享上游已定，短剧 Port 契约的首尾帧与音轨字段已补齐，基础 TTS 已定 P0、声音高级能力搁置；动漫产线需补分格排版层（`LayoutPort` / `MangaPage` / `MangaPanel`），高级一致性属于 M5+ 演进。**

| 状态 | 数量 | 含义 |
|------|------|------|
| ✅ 具备 | 11 项 | 现有 Port / 工作流 / schema 已可支撑 |
| ⚠️ 部分具备 | 6 项 | 有骨架，缺关键字段或实现，需补契约或排期 |
| ❌ 缺失 | 3 项 | 技术栈里完全没有，需决策后新增 |

---

## 2. 能力对照表

| # | 能力 | 状态 | 现有支撑 | 缺口 |
|---|------|------|----------|------|
| 1 | 剧本结构化 schema | ✅ | Zod + Prompt Registry + `outputSchema` | — |
| 2 | 层级生成 + 人工干预 | ✅ | LangGraph `interrupt()` + `Command(resume)` | — |
| 3 | 故事圣经唯一真相 | ✅ | `StoryBible` + 提示词强制注入 | — |
| 4 | 关键帧逐镜强制确认 | ✅ | `WAITING_KEYFRAME_APPROVAL` + 单镜审批信号 | — |
| 5 | 有限重试 + 幂等 | ✅ | 重试预算 + `idemKey` | — |
| 6 | 按秒预估 + 消耗账本 | ✅ | `estimateCost()` + `CostLedger` + `pricing` | — |
| 7 | 异步 submit/poll + 立即下载 | ✅ | `GenerationPort` + 资产落地 | — |
| 8 | 供应商隔离与降级 | ✅ | `ProtocolRegistry` + `capabilities` + adapter | — |
| 9 | 事件可追溯与失败定位 | ✅ | `WorkflowEvent` + outbox + 实体 id | — |
| 10 | 字幕 SRT + ffmpeg 合成 | ✅ | `ComposerPort` + `ffmpeg-static` | — |
| 11 | 多面板 ≤15 / 时间轴连续 | ✅ | 由 ShotList schema 与提示词约束实现 | — |
| 12 | 角色身份板 / 三视图 | ⚠️ | `ImagePort` + `refImages` | `capabilities` 缺 `maxRefImages`；默认预设可能不支持多参考图 |
| 13 | 场景参考图 | ⚠️ | Port 层可支持 | PRD 列 P1，尚未实现；location 归一未落地 |
| 14 | 首尾帧 I2V | ⚠️ | 6.3 节文字提到关键帧作首帧 | `VideoGenerationRequest` 契约里没有 `lastFrameUrl` / `keyframeUrl` |
| 15 | 原生音轨 vs 自配音 | ⚠️ | `capabilities` 有音频描述的空间 | 缺 `nativeAudio` / `supportsAudioInput` 与 `muteGeneratedAudio` 开关 |
| 16 | TTS / 声音克隆 | ⚠️ | 架构文字提到 `TTSPort` | L4 层未列入，接口未定义，`voiceId`/`speed`/`emotion`/授权字段都没有 |
| 17 | 检索增强参考图选择 | ⚠️ | 调研已记录方案 | 无向量/标签检索基础设施，无历史参考选择服务 |
| 18 | 世界状态 / 多代理一致性闭环 | ⚠️ | LangGraph 可做多代理 | 无「世界状态」实体、无质量闭环节点 |
| 19 | lip-sync 口型同步 | ❌ | — | 与 Node/TS + Electron 栈存在根本冲突，完全未规划 |
| 20 | 配音时长自适应 | ❌ | — | 需要 TTS `speed` 参数 + LLM 改写闭环，两者都不存在 |
| 21 | 多参考图身份锁定生成 | ❌ | — | 需要支持 6–14 张参考图的图像模型，默认 OpenAI 兼容预设不满足 |

> 注：调研文档第 8 节做了 12 项映射，此处细化为 21 项，多出的是契约层与音频链的具体缺口。

---

## 3. 六个缺口详解

### G1：首尾帧字段缺失（⚠️ → 可直接修）

架构 6.3 节写了「关键帧作为首帧」，但 7.1/7.2 的契约里没有任何字段承载它，`GenerationPort<Req, Job>` 的 `Req` 也没有定义。

**补齐**：在 `VideoGenerationRequest` 增加 `keyframeUrl`、`firstFrameUrl`、`lastFrameUrl`、`refImages[]`；在 `capabilities` 增加 `supportsFirstLastFrame`。已在 `architecture.md` 7.2 节补入。

### G2：能力声明不够用（⚠️ → 可直接修）

当前 `capabilities` 只有三项：参考图、图生视频、最大时长。调研显示模型差异远不止这些。

**补齐**：增加 `maxRefImages`、`supportsFirstLastFrame`、`nativeAudio`、`supportsAudioInput`、`maxDurationSec`、`supportsVoiceCloning`。已在 `architecture.md` 7.1 节补入。

### G3：TTSPort 缺失（⚠️ → 可直接修）

L4 适配器层只列了 `LLMPort / ImagePort / VideoPort / ComposerPort`，没有 TTS。PRD 把配音列在 P1（FR-11.1），但调研结论是：**成片几乎必然需要音频**，把它整个放到 P1 会让 M4 的「成片」交付不完整。

**补齐**：在 L4 加入 `TTSPort`，定义 `synthesize({ text, voiceId, speed, emotion, language }) → audioUrl`，并把 `supportsVoiceCloning` 纳入能力声明。契约已补；**基础 TTS 已定 P0**（见第 5 节）。声音高级能力搁置，相关字段保留。

### G4：音轨模式未定义（⚠️ → 可直接修）

调研指出「保留原生音轨」与「静音后自配音」是两种模式，旁白类通常静音。当前 `ComposerPort` 和视频请求都没有这个开关。

**补齐**：`VideoGenerationRequest.muteGeneratedAudio?: boolean`（默认 true，自配音场景）；`capabilities.nativeAudio` 告知模型是否原生产音。已补入。

### G5：lip-sync 与栈冲突（❌ → 已搁置）

Wav2Lip / MuseTalk / LatentSync 等主流开源方案依赖 Python + PyTorch + 模型权重（通常数百 MB 到 GB）。这与两件事冲突：

- Electron 桌面包已 180–250 MB，再塞 Python 运行时和权重不现实。
- 自建 Web 版是 Node 栈，引入 Python sidecar 会显著增加部署复杂度。

**三个选项**：

| 选项 | 做法 | 优点 | 代价 |
|------|------|------|------|
| A. 云端 API | 调用提供 lip-sync 的第三方 API | 栈不变，桌面/Web 都能用 | 用户需再配一家 Key；依赖外部服务 |
| B. Python sidecar | 仅在自建 Web 版提供，桌面端不支持 | 开源可自托管 | 部署复杂度上升 |
| C. 不做 | 保持 P2 规划，MVP/后续都不实现 | 最省事 | 有对话镜头的成片质量受限 |

**决策**：声音高级能力整体搁置，本期不建 `LipSyncPort`。因桌面包不做体积/功能限制，后续可选本地 sidecar 或云端 API，不受包体积约束。

### G6：高级一致性基础设施缺失（⚠️ / ❌）

检索增强参考图选择需要「按当前镜头所需元素检索历史视觉参考」的能力，世界状态跟踪需要显式实体。当前技术栈里没有向量库、没有标签检索、没有世界状态模型。

**建议**：
- **自建 Web 版**：可用 pgvector（Postgres 扩展）做参考图检索，M5+ 引入。
- **桌面版**：不做向量检索，用 `Shot` 上的结构化标签（角色 / 场景 / 服装 / 时间）做简单过滤，足够覆盖「互补参考」的大部分场景。
- **世界状态**：在 `WorkflowRun` 上增加 `worldState` 字段（人物当前服装、所在场景、时间），由关键帧审批后更新。LangGraph 的节点可读写它。

---

## 4. 已修的契约补丁

本次已直接修改 `architecture.md`，补齐以下明确缺口（不涉及产品优先级变更）：

```ts
// capabilities 扩展
capabilities: {
  supportsRefImages: boolean;
  maxRefImages?: number;              // 新增：身份板/多参考图能力上限
  supportsFirstLastFrame?: boolean;   // 新增：首尾帧插值能力
  supportsImageToVideo: boolean;
  maxDurationSec?: number;
  nativeAudio?: boolean;              // 新增：是否原生产音
  supportsAudioInput?: boolean;       // 新增：是否可带入自定义音频
  supportsVoiceCloning?: boolean;     // 新增：声音克隆（TTS）
};

// 视频请求扩展
interface VideoGenerationRequest {
  prompt: string;
  negativePrompt?: string;
  keyframeUrl?: string;       // 已批准关键帧（优先参考图）
  firstFrameUrl?: string;     // 新增
  lastFrameUrl?: string;      // 新增
  refImages?: string[];
  aspectRatio: string;
  durationSec: number;
  muteGeneratedAudio?: boolean;  // 新增：默认 true
  idemKey: string;
}

// 新增 TTSPort
interface TTSPort extends GenerationPort<TTSRequest, TTSJob> {
  synthesize(req: {
    text: string;
    voiceId: string;
    speed?: number;
    emotion?: string;
    language?: string;
    authorizedForCloning?: boolean;  // 声音克隆授权标记
  }): Promise<TTSJob>;
}
```

`ProtocolDescriptor.pricing` 也补了 `costPer1kChars?: number`，用于 TTS 预估。

---

## 5. 已决策的三件事

1. **TTS 提前到 P0**：最小方案为 OpenAI TTS / MiniMax TTS + 固定声线映射；M4 交付带旁白成片。
2. **声音高级能力搁置**：声音克隆、lip-sync、配音时长自适应、情绪控制后续补充；本期不建 `LipSyncPort`。
3. **身份板模型增加**：默认预设增加支持 6–14 张参考图的图像模型，身份板作为 P1 能力补入。

详见 `decisions.md`。

---

## 6. 不需要改的部分

以下设计经核对完全够用，无需调整：

- 双引擎分层、ReAct 不碰付费调用
- 结构化产物唯一交接契约、版本快照
- 逐镜强制审批门与等待状态
- 事件日志 + outbox + 幂等键
- 用户自带 Key、无套餐、预算自设
- Electron 桌面壳 + 双模存储 + x64 首发
- 工作流失败重试预算与恢复语义

---

## 7. 交付判断

**可以开工 M0–M4**：共享上游与短剧能力链完整，Port 契约已补齐首尾帧与音轨开关；动漫产线的 `LayoutPort` 与 `MangaPage` / `MangaPanel` 模型已补入架构，M2/M4 增加对应交付。

**M4 的「成片」定义**：交付「带旁白成片 + SRT 字幕」，不含 lip-sync 与声音克隆（见第 5 节）。
