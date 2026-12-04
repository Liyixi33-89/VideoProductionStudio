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
});

export type ProtocolDescriptor = z.infer<typeof ProtocolDescriptorSchema>;

// ---------- 生成请求 ----------

export const ImageGenerationRequestSchema = z.object({
  prompt: z.string(),
  negativePrompt: z.string().optional(),
  refImages: z.array(z.string()),
  aspectRatio: z.string(),
  size: z.string().optional(),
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

export type ImageGenerationRequest = z.infer<typeof ImageGenerationRequestSchema>;
export type VideoGenerationRequest = z.infer<typeof VideoGenerationRequestSchema>;
export type TTSRequest = z.infer<typeof TTSRequestSchema>;

// ---------- 作业状态 ----------

export const JobStatusSchema = z.enum(['pending', 'running', 'done', 'failed', 'cancelled']);

export const GenerationJobSchema = z.object({
  jobId: z.string(),
  status: JobStatusSchema,
  resultUrl: z.string().nullable(),
  error: z.string().nullable(),
  estimatedCost: z.number().nonnegative(),
  actualCost: z.number().nonnegative().nullable(),
});

export type JobStatus = z.infer<typeof JobStatusSchema>;
export type GenerationJob = z.infer<typeof GenerationJobSchema>;

export interface CostEstimate {
  amount: number;
  currency: string;
}
