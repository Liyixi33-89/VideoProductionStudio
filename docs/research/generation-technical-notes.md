# AI 生成链路技术调研：剧本、人物、场景、视频与音频

> 调研日期：2026-12-03
> 用途：为 `VideoProductionStudio` 的产线设计提供技术依据
> 说明：外部资料中的价格、模型状态和接口能力变化很快，落地前需按厂商官方文档复核。所有结论均来自文末列出的公开资料。

---

## 0. 结论速览

| 环节 | 最关键的一条 | 对产线的含义 |
|------|--------------|--------------|
| 剧本生成 | 结构化和「视觉化」比文采更重要；用 schema 强约束字段 | 先产出 StoryBible/ShotList，再进入任何生成环节 |
| 人物形象 | 一致性是分层的：参考图最便宜但漂移 10–30%，适配器更稳，训练类最强 | 角色身份板（设计稿/三视图）作为锚点，逐镜注入 |
| 场景结合 | 场景与人物同样会漂移；location 必须先标准化 | 场景参考图与角色参考图一起进 refImages |
| 图生视频 | I2V 远优于纯 T2V；首尾帧能控制动作起止 | 关键帧逐镜确认后，作为首帧/参考图进入视频 |
| 人物音频 | 原生音频模型已普及；口型同步仍是独立难题 | TTS 与 lip-sync 分开建模，不指望视频模型一次解决 |

---

## 1. 剧本生成要注意什么

### 1.1 评估剧本的三个真实维度

CML-BENCH 对 LLM 生成电影剧本的研究指出，结构上工整的剧本常缺少叙事张力与情感深度。该框架用三个维度评估质量：

- **对白连贯性（Dialogue Coherence）**
- **角色一致性（Character Consistency）**
- **情节合理性（Plot Reasonableness）**

来源：[CML-BENCH: A Framework for Evaluating and Enhancing LLM-Powered Movie Scripts Generation](https://browse-export.arxiv.org/pdf/2510.06231)

**含义**：不要只看「格式对不对」，要把这三个维度做成可检查的质量项。

### 1.2 结构化输出优先于自由文本

短剧落地的工程实践普遍采用强类型 schema 约束，字段覆盖后续流水线所需信息：

```
scene_title:    场景名称，含 内/外、日/夜、地点
character_list: 本场出场角色
action_desc:    动作神态描述，直接用于画面提示词
dialogue:       角色对白，直接用于 TTS
hook_tag:       钩子/反转标记
```

用 Pydantic（Python）或 Zod（TypeScript）强类型约束解析输出，保证后续流水线字段统一。

来源：[本地 LLM 实现男频/女频短剧剧本生成与结构化导出｜阿里云开发者社区](https://developer.aliyun.com/article/1777622)

### 1.3 短剧范式的提示词约束

- 给 LLM 注入题材对应的「编剧 Skill」：强制钩子、反转、结尾悬念。
- 避免输出小说式大段心理描写，要求**强视觉化的剧本文本**——因为每个句子后面都跟着一个画面生成任务。
- 分层生成优于一次性长输出：Dramatron 采用从 logline → 角色 → 情节点 → 场景 → 对白的层级生成，并在各层提供人工 rewrite/complete 干预点。

来源：[阿里云实践](https://developer.aliyun.com/article/1777622)、[Dramatron: Hierarchical Story Generation](https://docsearch.algolia.com/mcp/docs/repo/google-deepmind/dramatron)

### 1.4 落地清单

- [x] 用 schema 约束，不用自由文本。
- [x] 每个镜头必须带 `location` / `characters` / `action_desc` / `dialogue`。
- [x] 提示词层强制「可拍摄性」——心理描写不能作为画面输入。
- [x] 规格快照后不再让 LLM 自由改角色外观，交给 StoryBible 约束。

---

## 2. 文生图：人物形象一致性

### 2.1 一致性是一个光谱，不是开关

按成本与保真度，主流技术可分三层：

| 层级 | 技术 | 成本 | 保真度 |
|------|------|------|--------|
| 零训练 | MJ `--cref`、Ideogram Character Reference、Gemini 2.5 Flash（Nano Banana）对话式编辑、gpt-image-1 多图提示 | 秒级、零训练 | 每张图约 10–30% 身份漂移 |
| 免训练适配器 | IP-Adapter-Plus、IP-Adapter-FaceID、InstantID、PhotoMaker、PuLID | 推理时加载 | 人脸/产品身份明显更稳 |
| 训练类 | DreamBooth、LoRA、Textual Inversion | 每个概念 15–60 分钟训练 | 最强，模型学会一个新专有名词 |

来源：[prompt-to-asset：Consistent Character and Mascot](https://github.com/MohamedAbdallah-14/prompt-to-asset/blob/main/docs/research/15-style-consistency-brand/15a-consistent-character-and-mascot.md)

### 2.2 角色身份板（ Character Identity Board ）

实战沉淀的做法是：先一次生成一张「角色身份板」大图，包含英雄全身视角 + 中性全身 + 背面 + 侧面 + 坐姿 + 表情研究 + 细节区（面部/头发/服装关键特征），并用严格的身份锁定约束：

> 在所有视角中保持相同面部、相同面部比例、相同发型、相同服装、相同身体比例、相同姿势语言、相同视觉个性；无裁剪身体、无隐藏肢体、无堆叠人物。

后续每个镜头都从这张身份板取参考图，而不是重新描述角色长相。

来源：[Nomi 角色与场景固化设计](https://github.com/aqm857886159/Nomi/blob/main/docs/design/2026-06-06-character-scene-fixation-design.md)

### 2.3 模型的多参考图能力是地基

固化质量受限于模型能接受几张参考图。有实践记录显示支持 14 张参考图（其中 6 张高保真）的模型在「身份锁定」上表现最好，适合三视图与多表情一致性。选择图像模型时应把 `supportsRefImages` / `maxRefImages` 作为能力声明的一部分。

来源：[Nomi 角色与场景固化设计](https://github.com/aqm857886159/Nomi/blob/main/docs/design/2026-06-06-character-scene-fixation-design.md)

### 2.4 落地清单

- [x] 角色先做身份板，再进分镜生成。
- [x] 身份板包含三视图 + 表情范围 + 服装/发型细节。
- [x] 图像 provider 声明参考图数量上限，按能力组织注入。
- [x] 每个关键帧提示词注入 StoryBible 的身份锁定句。

---

## 3. 场景结合与视觉连续性

### 3.1 场景漂移和人物漂移一样致命

高复用场景（办公室、走廊、家宅）跨镜头不一致会直接破坏观感。但场景与人物有一个重要差别：**场景通常可以用空镜参考图锁定**，且比人物更容易标准化。

### 3.2 落地做法

1. 从分镜聚合 `location` 字段，做同名归一（「总裁办公室」/「办公室」合并）。
2. 每个标准化场景生成一张**横版空镜、无人物**的场景参考图。
3. 镜头生成时把场景参考图并入 `refImages`，与角色参考图一起组成锚点集。
4. 场景参考图可跨集复用，避免每集重新生成。

### 3.3 多面板分镜的限制

有厂商文档明确：多面板 storyboard 目前更适合 **15 个面板以内**；一次输入过多面板（如 18 个）容易产生静帧或顺序错误。时间轴控制建议以 **1 秒为基本单位**，时间区间要连续，不要出现 `0-3s` 后跳到 `5-8s` 这样的空档。

来源：[Dreamina Seedance 2.5 Prompt Guide](https://docs.byteplus.com/id/docs/modelark/seedance-2-5-prompt-guide)

### 3.4 落地清单

- [x] location 先标准化，再生成场景参考图。
- [x] 场景参考图为空镜，不含人物。
- [x] 每个镜头 = 角色锚点 + 场景锚点 + 关键帧。
- [x] 分镜表单次提交面板数控制在 15 以内。

---

## 4. 图生视频：首尾帧与片段控制

### 4.1 I2V 优先于 T2V

行业共识：从一张高质量图片出发做 image-to-video，比纯文本生成视频可控得多。原因很直接——角色、场景、构图在图片阶段已被人工确认，视频模型只需要「让它动起来」。生成前的静态图质量决定成片上限。

来源：[AI 短剧/漫剧制作教程](https://blog.csdn.net/wangzhae/article/details/160806037)

### 4.2 首尾帧的作用

上传两张图——首帧和尾帧，模型自动生成中间过渡帧。适合：

- 角色变身、前后对比
- 镜头推进到细节
- 任何需要确定性起止画面的镜头

Veo 3.1 支持首帧 + 尾帧 + 最多 3 张参考图，是这类需求的典型选择。

来源：[JSON2Video：AI Video Generation APIs](https://json2video.com/video-api/video-generation-api/)

### 4.3 片段长度、扩展与计费

- 单段通常 4–10 秒；Kling 3.0 可达 15 秒。
- Veo 3.1 可按 7 秒为单位扩展，最多 20 次（720p 约 148 秒）。
- 按秒计费时，**废弃片段与保留片段同样收费**。一个 30 秒、4 镜、每镜 3 次尝试的视频，实际生成 96 秒而非 32 秒。
- 生成结果是临时的：Veo 保留 2 天，Runway 输出 URL 24–48 小时过期——**必须下载落自有存储**。
- OpenAI 已在 2026-09-24 下线 Sora Videos API 且无一对一替代，这直接证明了适配层（Port）的必要性。

价格样本（2026-10-18 核对，需复核）：

| 模型 | 单价 | 单段最长 | 音频 |
|------|------|----------|------|
| Veo 3.1 Lite 720p | $0.05/s | 8 s | 总是带音频 |
| Runway Gen-4 Turbo | $0.05/s | 10 s | — |
| Veo 3.1 Standard 720p/1080p | $0.40/s | 8 s（可扩展） | 总是带音频 |
| Kling 3.0 via Runway 720p | $0.09/s 静音 / $0.13/s 带音频 | 15 s | 可选 |
| Luma Ray3.2 720p | $0.90 / 5 s 片段 | 10 s | — |

来源：[JSON2Video：AI Video Generation APIs](https://json2video.com/video-api/video-generation-api/)

### 4.4 落地清单

- [x] 关键帧逐镜确认后才 submit 视频（本产品已定）。
- [x] 关键帧作为首帧，角色/场景参考图作为附加锚点。
- [x] 单镜失败只重跑该镜；幂等键避免重复计费。
- [x] 作业完成后立即下载到本地资产目录，不依赖厂商临时 URL。
- [x] 先用便宜模型测提示词，再上贵模型出终片。
- [x] 字幕、标题、Logo、价格标签不用生成模型，后期用编辑层叠加。

---

## 5. 人物音频：TTS、声音克隆与口型同步

### 5.1 TTS 与声音克隆能力对比

| 服务 | 声音克隆 | 语言 | 情感控制 | 价格（每 1M 字符） |
|------|----------|------|----------|--------------------|
| ElevenLabs | 即时 + 专业 | 32 | 支持 | $30 |
| OpenAI TTS | 不支持 | 57 | 不支持 | $15 |
| Google Cloud TTS | 不支持 | 50+ | SSML | $16 |
| Azure Speech | 自定义神经 | 140+ | SSML | $16 |
| MiniMax TTS | 支持 | 15+ | 支持 | $8 |

来源：[AI Voice Cloning API Comparison 2026](https://crazyrouter.com/en/blog/ai-voice-cloning-api-comparison-2026)

**含义**：如果产品要做「固定角色声线」，必须选支持克隆的服务；普通旁白用 OpenAI/MiniMax 等更经济。声音克隆涉及本人授权与合规，必须让用户确认授权。

### 5.2 原生音频已不是差异化点

截至 2026 年中，主流前沿视频模型大多能在生成画面时同步产出音频：Veo 3.1 始终带音频，Kling 3.0 可选带音频。问题从「有没有声音」变成「能用什么样的声音、能否带入自己的音频」。

来源：[AI Video With Audio: Every Model That Generates Native Sound](https://invideo.io/blog/ai-video-models-with-audio/)

**含义**：产品要声明「保留原生音轨」还是「静音后自行配音」两种模式；旁白类内容通常应静音原生音轨。

### 5.3 口型同步仍是一个独立难题

口型适配有两条路线：

1. **音频侧适配**：分析原视频嘴部运动时序，调整配音节奏对齐辅音/元音发声点。不改画面，但受目标语言语音学限制，完美对齐几乎不可能。
2. **视频侧适配**：用扩散模型类 lip-sync 方案直接修改嘴部区域。质量在提升，但稳定性仍是问题。

开源单人脸 lip-sync 模型包括 Wav2Lip、MuseTalk、LatentSync；多人场景是「检测人脸 → 裁剪 → 按说话时序逐脸推理 → 无缝贴回」的管线，不是单模型能力。

来源：[短剧出海翻译中的音画同步难题](https://cloud.tencent.cn/developer/article/2659326)、[Multi Person Lip Sync From a Group Photo](https://huggingface.co/blog/akagease/multi-person-lip-sync)

### 5.4 配音时长偏差的三层处理

工程上按偏差幅度分层：

| 偏差 | 策略 |
|------|------|
| 5%–20% | 调整 TTS 语速参数 |
| 20%–40% | 约束改写（缩短/扩写文案） |
| ≥ 40% | 混合策略（语速 + 改写 + 分句重排） |

不同语言信息密度差异很大（中译英平均膨胀 30%–50%，中译日/韩压缩 10%–20%），偏差会在整集尺度上累积，必须在每句级校正。

来源：[短剧出海翻译中的音画同步难题](https://cloud.tencent.cn/developer/article/2659326)

### 5.5 落地清单

- [x] TTS 作为独立 Port，支持多家 provider 与声音克隆开关。
- [x] 说话人 → 声线 ID 映射写进角色资产。
- [x] 原生音轨与自配音轨二选一，默认静音原生音轨做旁白。
- [x] 每句对白做时长校验与自适应，不依赖整集总时长对齐。
- [x] lip-sync 等声音高级能力搁置后续补充；基础 TTS 旁白为 P0，不阻塞成片。

---

## 6. 一致性系统工程：从「逐镜提示」到「全局状态」

### 6.1 线性流水线的两个失败模式

Google Research 指出，链式模块虽然自动化，但会因**独立手工提示**产生：

- **语义漂移**：角色服装或场景在镜头间细微变化。
- **级联失败**：上游资产瑕疵破坏下游视频合成，且最终失败难以追溯到具体提示词（经典信度分配问题）。

来源：[Automating coherent long-form video generation](https://research.google/blog/coherent-long-form-video-generation/)

### 6.2 多代理联合导演

Google 的方案是在 Gemini + Veo 之上加一层多代理编排，把长视频生成当成**全局优化与世界状态跟踪**问题：

- **Co-Director**：多模型提示生成与执行编排。
- **CANVAS**：镜头衔接。
- **A?RD / VQQA**：闭环视觉优化与质量评估。

核心思想：把一致性建模为测试时的优化目标，将创意合成与一致性维护解耦。

### 6.3 检索增强的参考图选择

另有研究提出互补式检索增强提示：不盲目使用历史参考，而是按当前镜头所需元素，检索一组**互补且覆盖全面**的历史视觉参考，在满足覆盖的同时减少冗余。这比「把所有历史图都塞进去」更稳。

来源：[Complementary Retrieval-Augmented Prompting for Consistent Long-Form Video Generation](https://export.arxiv.org/pdf/2609.37407)

### 6.4 落地清单

- [x] StoryBible 是唯一真相，每个生成节点强制注入。
- [x] 关键帧是视觉锚点，且逐镜人工确认（本产品已定）。
- [x] 事件日志可追溯失败到具体镜头/提示词。
- [x] 参考图按「角色 + 场景 + 当前关键帧」组合，而非无差别堆历史图。
- [ ] 后续可引入「世界状态」与质量闭环（M5+）。

---

## 7. 成本、失败模式与工程红线

1. **按生成秒数计费**：废弃片段与保留片段同价；重试预算必须硬限制。
2. **作业是异步的**：提交后轮询；Veo 单次请求 11 秒到 6 分钟。
3. **结果临时**：Veo 2 天、Runway 24–48 小时后过期，必须立即下载。
4. **分辨率/时长非线性涨价**：先在低分辨率、短片段验证提示词。
5. **供应商会下线**：Sora API 已于 2026-09-24 下线且无一对一替代；适配层是生存线。
6. **不要生成可编辑元素**：字幕、标题、Logo、图表用编辑层叠加，便宜且精确。
7. **音频别指望一次到位**：原生音轨与自配音分开，口型同步独立处理。

---

## 8. 对本项目产线的映射

| 调研结论 | 对应设计 | 文档位置 |
|----------|----------|----------|
| 剧本要结构化、视觉化 | StoryBible + ShotList + Zod schema | `architecture.md` ADR-2 |
| 角色身份板/三视图 | 角色视觉锚点 + 关键帧逐镜确认 | `architecture.md` ADR-3、`prd.md` FR-4 |
| 场景标准化与参考图 | location 归一 + 场景参考图（P1） | `prd.md` FR-11.2 |
| I2V 优先、首尾帧 | 关键帧作为首帧/参考图 | `architecture.md` 6.3 节、`prd.md` FR-6 |
| 按秒计费、结果过期 | Port `estimateCost` + CostLedger + 立即下载 | `architecture.md` ADR-6、`prd.md` FR-9 |
| 供应商会下线 | ProtocolRegistry + capabilities + adapter | `architecture.md` ADR-4 |
| 原生音轨 vs 自配音 | TTSPort（P0），音轨模式开关 | `prd.md` FR-8.5 |
| 口型同步独立难题 | lip-sync 列 P2，不阻塞 MVP | `prd.md` FR-11 |
| 语义漂移/级联失败 | StoryBible 唯一真相 + 事件可追溯 | `architecture.md` ADR-5、第 8 节 |

**最值得提前做的一件事**：把 `ProtocolDescriptor.capabilities` 设计完整（参考图数量、是否支持首尾帧、最大时长、是否带原生音频、单价）。调研显示模型能力差异很大，能力声明是后续所有降级策略的基础。

---

## 9. 参考来源

1. [CML-BENCH: Evaluating and Enhancing LLM-Powered Movie Scripts Generation](https://browse-export.arxiv.org/pdf/2510.06231)
2. [Dramatron: Hierarchical Story Generation System](https://docsearch.algolia.com/mcp/docs/repo/google-deepmind/dramatron)
3. [本地 LLM 实现短剧剧本生成与结构化导出｜阿里云](https://developer.aliyun.com/article/1777622)
4. [prompt-to-asset: Consistent Character and Mascot](https://github.com/MohamedAbdallah-14/prompt-to-asset/blob/main/docs/research/15-style-consistency-brand/15a-consistent-character-and-mascot.md)
5. [Nomi 角色与场景固化设计](https://github.com/aqm857886159/Nomi/blob/main/docs/design/2026-06-06-character-scene-fixation-design.md)
6. [Dreamina Seedance 2.5 Prompt Guide](https://docs.byteplus.com/id/docs/modelark/seedance-2-5-prompt-guide)
7. [AI Video Generation APIs: Veo, Runway, Luma, Kling (2026)](https://json2video.com/video-api/video-generation-api/)
8. [AI 短剧/漫剧制作教程](https://blog.csdn.net/wangzhae/article/details/160806037)
9. [Google Research: Automating coherent long-form video generation](https://research.google/blog/coherent-long-form-video-generation/)
10. [Complementary Retrieval-Augmented Prompting for Consistent Long-Form Video Generation](https://export.arxiv.org/pdf/2609.37407)
11. [AI Voice Cloning API Comparison 2026](https://crazyrouter.com/en/blog/ai-voice-cloning-api-comparison-2026)
12. [AI Video With Audio: Every Model That Generates Native Sound](https://invideo.io/blog/ai-video-models-with-audio/)
13. [短剧出海翻译中的音画同步难题｜腾讯云](https://cloud.tencent.cn/developer/article/2659326)
14. [Multi Person Lip Sync From a Group Photo](https://huggingface.co/blog/akagease/multi-person-lip-sync)
