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
  status: z.enum(['pending', 'running', 'done', 'failed']),
  outputUrl: z.string().nullable(),
});

export type RenderJob = z.infer<typeof RenderJobSchema>;
