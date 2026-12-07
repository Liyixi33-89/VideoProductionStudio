import { z } from 'zod';

// ---------- 分镜结构化维度（景别 / 运镜 / 卡点） ----------

/** 景别：决定画面取景范围，短剧「快节奏、强冲击」的核心控制维度 */
export const ShotSizeSchema = z.enum([
  'extreme_close_up', // 大特写（眼睛/手部）
  'close_up', // 特写（脸）
  'medium', // 中景（半身）
  'medium_long', // 中远景（膝盖以上）
  'long', // 全景（全身 + 环境）
  'extreme_long', // 大远景（交代环境）
  'full', // 全身
]);
export type ShotSize = z.infer<typeof ShotSizeSchema>;

/** 运镜：镜头运动方式，映射为视频生成的运动提示词 */
export const CameraMovementSchema = z.enum([
  'static', // 固定
  'push_in', // 推（推进）
  'pull_out', // 拉（拉远）
  'pan', // 摇（水平）
  'tilt', // 移（俯仰）
  'track', // 横移跟拍
  'follow', // 跟随
  'handheld', // 手持（抖动感）
  'zoom', // 变焦
]);
export type CameraMovement = z.infer<typeof CameraMovementSchema>;

/** 卡点类型：短剧「强冲突、密集反转」的钩子标记 */
export const HookTypeSchema = z.enum(['hook', 'reversal', 'cliffhanger', 'none']);
export type HookType = z.infer<typeof HookTypeSchema>;

// ---------- Story Bible（共享上游，系列级真相） ----------

export const CharacterSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string(),
  appearance: z.string(), // 外貌锚点（不变项）：发型/瞳色/脸型/标志性配饰
  costume: z.string(), // 服装与体型（不变项）：材质/剪裁/配色
  referenceImageUrl: z.string().nullable().optional(), // 三视图/多表情表
  voiceId: z.string().nullable().optional(), // 固定声线（P0 基础 TTS）
  // 情绪标签（可变项）：为台词配音与表情生成提供结构化输入
  emotionTags: z.array(z.string()).optional(),
  // FR-14 妆造分离：固定身份特征（换妆造不可改）
  identityProfile: z
    .object({
      faceShape: z.string(),
      features: z.string(), // 五官描述
      eyeColor: z.string(),
      skinTone: z.string(),
      marks: z.array(z.string()).optional(), // 痣/疤痕等标志
      voice: z.string().optional(),
    })
    .optional(),
});

/** FR-14 角色妆造：与身份特征分离的可变外观，换妆造不重建角色 */
export const CharacterLookSchema = z.object({
  id: z.string(),
  characterId: z.string(),
  version: z.number().int().positive(),
  outfit: z.string(), // 服装
  makeup: z.string().optional(), // 妆容
  hairstyle: z.string().optional(), // 发型
  accessories: z.array(z.string()).optional(), // 配饰
  episodeRange: z.string().nullable().optional(), // 对应剧情阶段
  referenceImageUrl: z.string().nullable().optional(),
  supersededById: z.string().nullable().optional(),
});
export type CharacterLook = z.infer<typeof CharacterLookSchema>;

export const LocationSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string(),
  normalizedName: z.string(),
  referenceImageUrl: z.string().nullable().optional(),
  // FR-19 场景多状态维度
  type: z.string().optional(), // 场景类型（室内/室外/城市/自然…）
  timeOfDay: z.string().nullable().optional(), // 时间状态（day/night/dawn/dusk）
  weather: z.string().nullable().optional(), // 天气
  architectureStyle: z.string().optional(), // 建筑风格
  environmentColor: z.string().optional(), // 环境主色
  lightDirection: z.string().nullable().optional(), // 光照方向
  // 多状态参考图：不同时间/天气状态
  stateReferenceImages: z
    .array(
      z.object({
        state: z.string(), // 如 "night" / "rain"
        referenceImageUrl: z.string(),
      }),
    )
    .optional(),
});

export const StoryBibleSchema = z.object({
  id: z.string(),
  projectId: z.string(),
  seriesId: z.string().nullable().optional(), // 系列级真相：跨集复用同一 StoryBible
  version: z.number().int().positive(),
  logline: z.string(),
  genre: z.string(),
  style: z.string(), // 画风：自由文本，或引用 VisualStyle 预设 id（如 "anime-clean"）保证系列一致
  characters: z.array(CharacterSchema),
  locations: z.array(LocationSchema),
  constraints: z.array(z.string()),
  approvedAt: z.string().nullable(),
  supersededById: z.string().nullable(),
});

export type Character = z.infer<typeof CharacterSchema>;
export type Location = z.infer<typeof LocationSchema>;
export type StoryBible = z.infer<typeof StoryBibleSchema>;

// ---------- 短剧分镜 ----------

export const ShotSchema = z.object({
  id: z.string(),
  order: z.number().int().nonnegative(),
  durationSec: z.number().positive(),
  locationId: z.string().nullable(),
  characterIds: z.array(z.string()),
  visualPrompt: z.string(),
  motionPrompt: z.string(),
  audioCue: z.string().nullable().optional(),
  dialogue: z.string().nullable().optional(),
  // 结构化分镜维度（由 LLM 输出，非自由文本；用于提示词模板与节奏控制）
  shotSize: ShotSizeSchema.optional(),
  cameraMovement: CameraMovementSchema.optional(),
  hook: HookTypeSchema.optional(),
  emotion: z.string().optional(), // 本镜主导情绪标签，驱动配音与表情
  // ADR-2：追溯链，指向本镜的来源（如剧本分镜 ID 或重拍前的旧镜），首镜可为空
  sourceShotId: z.string().nullable().optional(),
  // ADR-3：逐镜门——指向已获批的关键帧版本，未审批前为 null
  approvedKeyframeVersionId: z.string().nullable().optional(),
});

export const ShotListSchema = z.object({
  id: z.string(),
  projectId: z.string(),
  bibleVersionId: z.string(),
  version: z.number().int().positive(),
  shots: z.array(ShotSchema),
});

export type Shot = z.infer<typeof ShotSchema>;
export type ShotList = z.infer<typeof ShotListSchema>;

// ---------- 系列 / 剧集 / 资产库（跨集一致性核心） ----------

/** 系列：多集连续剧的顶层容器，角色/场景/画风真相在此共享 */
export const SeriesSchema = z.object({
  id: z.string(),
  title: z.string(),
  genre: z.string(),
  style: z.string(), // 全系列统一画风（日漫/韩漫/国风/赛博等预设）
  status: z.enum(['drafting', 'producing', 'completed', 'archived']),
  createdAt: z.string(),
  updatedAt: z.string(),
});

/** 剧集：系列下的一集，对应一个 VideoProject 的产线运行单元 */
export const EpisodeSchema = z.object({
  id: z.string(),
  seriesId: z.string(),
  index: z.number().int().nonnegative(), // 集数
  title: z.string(),
  synopsis: z.string(), // 本集梗概
  projectId: z.string(), // 关联的 VideoProject
  status: z.enum(['outline', 'scripted', 'producing', 'completed']),
});

/** 道具/资产：跨集复用的场景、道具、服装参考 */
export const PropSchema = z.object({
  id: z.string(),
  seriesId: z.string(),
  kind: z.enum(['prop', 'costume', 'scene', 'vehicle', 'other']),
  name: z.string(),
  description: z.string(),
  referenceImageUrl: z.string().nullable().optional(),
  tags: z.array(z.string()),
});

// 请求契约：网关契约门与 Pydantic 源对齐，缺省值由 worker 侧补齐
export const SeriesCreateRequestSchema = z.object({
  title: z.string().min(1),
  genre: z.string().default(''),
  style: z.string().min(1),
});

export const EpisodeCreateRequestSchema = z.object({
  index: z.number().int().nonnegative(),
  title: z.string().min(1),
  synopsis: z.string().default(''),
});

export const PropCreateRequestSchema = z.object({
  kind: z.enum(['prop', 'costume', 'scene', 'vehicle', 'other']),
  name: z.string().min(1),
  description: z.string().default(''),
  referenceImageUrl: z.string().nullable().optional(),
  tags: z.array(z.string()).default([]),
});

export const BatchActionRequestSchema = z.object({
  action: z.enum(['generate', 'export']),
  // FR-12.4：按集多比例输出规格（与 Pydantic BatchActionRequest 对齐）
  aspectRatio: z.enum(['16:9', '9:16']).default('16:9'),
});

export type Series = z.infer<typeof SeriesSchema>;
export type Episode = z.infer<typeof EpisodeSchema>;
export type Prop = z.infer<typeof PropSchema>;

// ---------- 动漫分格 ----------

export const PanelShapeSchema = z.enum(['rect', 'tall', 'wide', 'circle']);

/** 气泡类型：对话/独白/旁白/拟声（对齐 Pydantic BubbleType） */
export const BubbleTypeSchema = z.enum(['dialogue', 'monologue', 'narration', 'sfx']);

/** 气泡锚点：画面预留空白的方位（构图留白控制） */
export const BubbleAnchorSchema = z.enum(['top_left', 'top_right', 'bottom_left', 'bottom_right', 'center']);

export const MangaPanelSchema = z.object({
  id: z.string(),
  order: z.number().int().nonnegative(),
  shape: PanelShapeSchema,
  visualPrompt: z.string(),
  bubbleText: z.array(z.string()),
  shotSize: ShotSizeSchema.optional(),
  hook: HookTypeSchema.optional(), // 卡点：钩子/反转/悬念（阅读节奏）
  bubbleType: BubbleTypeSchema.optional(),
  bubblePosition: z.object({ x: z.number(), y: z.number() }).nullable().optional(),
  bubbleAnchor: BubbleAnchorSchema.optional(),
  layoutHint: z.record(z.unknown()).nullable().optional(),
  characterIds: z.array(z.string()).default([]),
  locationId: z.string().nullable().optional(), // 场景锚点（FR-10A.2）
  control: z.record(z.unknown()).nullable().optional(), // ControlNet：{mode, imageUrl, strength}（P2）
  effects: z.array(z.record(z.unknown())).default([]), // 视觉特效贴纸（P2）
  imageUrl: z.string().nullable(),
  approvedAt: z.string().nullable(),
});

export const MangaPageSchema = z.object({
  id: z.string(),
  projectId: z.string(),
  index: z.number().int().nonnegative(),
  panels: z.array(MangaPanelSchema),
  layoutSpec: z.record(z.unknown()),
});

export const PanelScriptSchema = z.object({
  id: z.string(),
  projectId: z.string(),
  bibleVersionId: z.string(),
  version: z.number().int().positive(),
  readingDirection: z.enum(['ltr', 'rtl', 'vertical']),
  pageSize: z.enum(['a4', 'webtoon']),
  pages: z.array(MangaPageSchema),
});

export type PanelShape = z.infer<typeof PanelShapeSchema>;
export type MangaPanel = z.infer<typeof MangaPanelSchema>;
export type MangaPage = z.infer<typeof MangaPageSchema>;
export type PanelScript = z.infer<typeof PanelScriptSchema>;

// ---------- 产线类型 ----------

export const PipelineKindSchema = z.enum(['drama', 'manga']);
export type PipelineKind = z.infer<typeof PipelineKindSchema>;

// ---------- 画风预设（P2：全系列统一视觉调性） ----------

/** 画风预设：可编辑模板，StoryBible.style 可引用其 id 保证系列调性一致 */
export const VisualStyleSchema = z.object({
  id: z.string(),
  name: z.string(),
  kind: z.enum(['anime', 'manhwa', 'guofeng', 'realistic3d', 'cyberpunk', 'watercolor', 'chibi']),
  description: z.string(),
  promptPrefix: z.string(), // 注入生成提示词前的画风固定前缀
  negativePrompt: z.string().optional(), // 该画风应避免的通用负面提示词
  builtin: z.boolean().default(true), // true=内置预设，false=用户自定义
});

export type VisualStyle = z.infer<typeof VisualStyleSchema>;
