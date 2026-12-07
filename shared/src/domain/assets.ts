import { z } from 'zod';

// ---------- 关键帧 / 视频片段（短剧） ----------

export const KeyframeSchema = z.object({
  id: z.string(),
  shotId: z.string(),
  version: z.number().int().positive(),
  prompt: z.string(),
  refImages: z.array(z.string()),
  url: z.string().nullable(),
  protocolId: z.string(),
  modelId: z.string(),
  qcResult: z.enum(['pending', 'passed', 'failed']),
  approvedAt: z.string().nullable(),
  supersededById: z.string().nullable(),
});

export const VideoClipSchema = z.object({
  id: z.string(),
  shotId: z.string(),
  keyframeId: z.string(),
  version: z.number().int().positive(),
  jobId: z.string(),
  protocolId: z.string(),
  modelId: z.string(),
  url: z.string().nullable(),
  durationSec: z.number().positive(),
  qcResult: z.enum(['pending', 'passed', 'failed']),
  supersededById: z.string().nullable(),
});

export type Keyframe = z.infer<typeof KeyframeSchema>;
export type VideoClip = z.infer<typeof VideoClipSchema>;

// ---------- 渲染任务 ----------

export const RenderJobSchema = z.object({
  id: z.string(),
  projectId: z.string(),
  kind: z.enum(['video', 'manga']),
  status: z.enum(['pending', 'queued', 'running', 'retrying', 'done', 'failed', 'cancelled']),
  outputUrl: z.string().nullable(),
});

export type RenderJob = z.infer<typeof RenderJobSchema>;

// ---------- 角色视觉资产（身份板 / 三视图 / 表情表） ----------

export const CharacterAssetKindSchema = z.enum([
  'identity_board',
  'three_view',
  'expression_sheet',
]);

export const CharacterAssetSchema = z.object({
  id: z.string(),
  characterId: z.string(),
  seriesId: z.string().nullable().optional(),
  kind: CharacterAssetKindSchema,
  version: z.number().int().positive(),
  prompt: z.string(),
  refImages: z.array(z.string()),
  imageUrl: z.string().nullable(),
  supersededById: z.string().nullable(),
  createdAt: z.string(),
});

export type CharacterAssetKind = z.infer<typeof CharacterAssetKindSchema>;
export type CharacterAsset = z.infer<typeof CharacterAssetSchema>;
