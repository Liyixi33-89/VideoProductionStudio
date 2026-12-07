import { z } from 'zod';

// ---------- 协议能力声明 ----------

export const CapabilitiesSchema = z.object({
  supportsRefImages: z.boolean(),
  maxRefImages: z.number().int().nonnegative().optional(),
  supportsFirstLastFrame: z.boolean().optional(),
  supportsImageToVideo: z.boolean(),
  maxDurationSec: z.number().positive().optional(),
  nativeAudio: z.boolean().optional(),
  supportsAudioInput: z.boolean().optional(),
  supportsVoiceCloning: z.boolean().optional(),
  supportsInpainting: z.boolean().optional(), // 局部重绘（修补穿帮细节，不整张重抽）
  supportsOutpainting: z.boolean().optional(), // 扩图（补背景/改变画幅）
  supportsControlnet: z.boolean().optional(), // ControlNet 草图/骨架/深度控制（P2）
});

export type Capabilities = z.infer<typeof CapabilitiesSchema>;

export const PricingSchema = z.object({
  costPerImage: z.number().nonnegative().optional(),
  costPerSecond: z.number().nonnegative().optional(),
  costPer1kChars: z.number().nonnegative().optional(),
  currency: z.string(),
});

export type Pricing = z.infer<typeof PricingSchema>;

export const ProtocolDescriptorSchema = z.object({
  id: z.string(),
  name: z.string(),
  mode: z.enum(['builtin', 'custom']),
  baseUrl: z.string(),
  authScheme: z.enum(['bearer', 'header', 'none']),
  requestMapping: z.record(z.unknown()),
  responseMapping: z.record(z.unknown()),
  capabilities: CapabilitiesSchema,
  pricing: PricingSchema.optional(),
  // 故障转移链：主协议不可用时，按顺序尝试备用协议（FR-11.4）
  fallbackProtocolIds: z.array(z.string()).default([]),
});

export type ProtocolDescriptor = z.infer<typeof ProtocolDescriptorSchema>;

// ---------- ControlNet（P2：草图垫图 / 骨架姿势 / 深度控制） ----------

/** ControlNet 控制模式：对齐 Pydantic ControlMode。 */
export const ControlModeSchema = z.enum(['sketch', 'pose', 'depth']);
export type ControlMode = z.infer<typeof ControlModeSchema>;

/** 控制参数：imageUrl 为草图/骨架/深度图；strength 控制影响强度 0~1。 */
export const ImageControlSchema = z.object({
  mode: ControlModeSchema,
  imageUrl: z.string(),
  strength: z.number().min(0).max(1).optional(),
});
export type ImageControl = z.infer<typeof ImageControlSchema>;

// ---------- 生成请求 ----------

export const ImageGenerationRequestSchema = z.object({
  prompt: z.string(),
  negativePrompt: z.string().optional(),
  refImages: z.array(z.string()),
  aspectRatio: z.string(),
  size: z.string().optional(),
  control: ImageControlSchema.optional(), // 不支持 ControlNet 的供应商忽略并记录
  idemKey: z.string(),
});

export const VideoGenerationRequestSchema = z.object({
  prompt: z.string(),
  negativePrompt: z.string().optional(),
  keyframeUrl: z.string().optional(),
  firstFrameUrl: z.string().optional(),
  lastFrameUrl: z.string().optional(),
  refImages: z.array(z.string()),
  aspectRatio: z.string(),
  durationSec: z.number().positive(),
  muteGeneratedAudio: z.boolean().default(true),
  idemKey: z.string(),
});

export const TTSRequestSchema = z.object({
  text: z.string(),
  voiceId: z.string(),
  speed: z.number().positive().optional(),
  emotion: z.string().optional(),
  language: z.string().optional(),
  authorizedForCloning: z.boolean().optional(),
  idemKey: z.string(),
});

/**
 * 局部重绘（Inpainting）请求：只重画 mask 区域，保留其余部分。
 * mask 为「要重画的区域」遮罩；maskMode 决定遮罩语义。
 */
export const InpaintRequestSchema = z.object({
  sourceImageUrl: z.string(), // 原图（已生成的关键帧/画格）
  maskImageUrl: z.string(), // 遮罩图（白色=重画区域，黑色=保留）
  prompt: z.string(), // 重绘内容的描述
  negativePrompt: z.string().optional(),
  maskMode: z.enum(['replace', 'expand']).default('replace'), // replace=局部重绘，expand=扩图
  strength: z.number().min(0).max(1).optional(), // 重绘强度，控制保留程度
  refImages: z.array(z.string()).default([]),
  idemKey: z.string(),
});

export type ImageGenerationRequest = z.infer<typeof ImageGenerationRequestSchema>;
export type VideoGenerationRequest = z.infer<typeof VideoGenerationRequestSchema>;
export type TTSRequest = z.infer<typeof TTSRequestSchema>;
export type InpaintRequest = z.infer<typeof InpaintRequestSchema>;

// ---------- 作业状态 ----------

export const JobStatusSchema = z.enum(['pending', 'queued', 'running', 'retrying', 'done', 'failed', 'cancelled']);

export const GenerationJobSchema = z.object({
  jobId: z.string(),
  status: JobStatusSchema,
  resultUrl: z.string().nullable(),
  error: z.string().nullable(),
  estimatedCost: z.number().nonnegative(),
  actualCost: z.number().nonnegative().nullable(),
  degradeReason: z.string().nullable().optional(), // 供应商不支持的能力已忽略（如 ControlNet）
});

export type JobStatus = z.infer<typeof JobStatusSchema>;
export type GenerationJob = z.infer<typeof GenerationJobSchema>;

export interface CostEstimate {
  amount: number;
  currency: string;
}
