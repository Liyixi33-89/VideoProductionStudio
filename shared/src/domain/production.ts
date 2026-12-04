import { z } from 'zod';

/** 三层能力独立配置的 Zod 镜像（Pydantic 契约为源，见 worker/app/contracts/production.py）。 */
export const ProviderRoleSchema = z.enum(['llm', 'image', 'video']);
export type ProviderRole = z.infer<typeof ProviderRoleSchema>;

export const ProviderCapabilitySchema = z.enum([
  'vision',
  'image_edit',
  'ref_images',
  'controlnet',
  'image_to_video',
  'text_to_video',
]);
export type ProviderCapability = z.infer<typeof ProviderCapabilitySchema>;

export const VideoProductionModeSchema = z.enum([
  'slideshow',
  'image_to_video',
  'hybrid',
]);
export type VideoProductionMode = z.infer<typeof VideoProductionModeSchema>;

export const ProviderConfigSchema = z.object({
  role: ProviderRoleSchema,
  provider: z.string(),
  modelName: z.string(),
  apiKeyRef: z.string().nullable().optional(),
  baseUrl: z.string().nullable().optional(),
  enabled: z.boolean().default(true),
  capabilities: z.array(ProviderCapabilitySchema).default([]),
});
export type ProviderConfig = z.infer<typeof ProviderConfigSchema>;

export const ProviderPresetInfoSchema = z.object({
  id: z.string(),
  name: z.string(),
  roles: z.array(ProviderRoleSchema),
  authScheme: z.enum(['bearer', 'header', 'none']),
  defaultModels: z.record(z.string()).default({}),
  keyEnv: z.record(z.array(z.string())).default({}),
  capabilities: z.array(ProviderCapabilitySchema).default([]),
  note: z.string().nullable().optional(),
});
export type ProviderPresetInfo = z.infer<typeof ProviderPresetInfoSchema>;

export const ProviderSelectionRequestSchema = z.object({
  role: ProviderRoleSchema,
  providerId: z.string(),
  model: z.string().optional(),
  baseUrl: z.string().optional(),
  apiKeyRef: z.string().optional(),
});
export type ProviderSelectionRequest = z.infer<typeof ProviderSelectionRequestSchema>;

export const ProviderSelectionResultSchema = z.object({
  role: ProviderRoleSchema,
  providerId: z.string(),
  model: z.string(),
  apiKeyRef: z.string().nullable().optional(),
  enabled: z.boolean(),
});
export type ProviderSelectionResult = z.infer<typeof ProviderSelectionResultSchema>;

export const MediaEngineConfigSchema = z.object({
  ffmpegPath: z.string(),
  outputDir: z.string(),
  allowMockFallback: z.boolean().default(false),
});
export type MediaEngineConfig = z.infer<typeof MediaEngineConfigSchema>;

export const ProductionPlanRequestSchema = z.object({
  mode: VideoProductionModeSchema.default('slideshow'),
});
export type ProductionPlanRequest = z.infer<typeof ProductionPlanRequestSchema>;

export const ProductionPlanSchema = z.object({
  mode: VideoProductionModeSchema,
  steps: z.array(z.string()),
  requiresVideoModel: z.boolean(),
  requiresMediaEngine: z.boolean(),
  feasible: z.boolean(),
  blockedReason: z.string().nullable().optional(),
  usedProviders: z.array(z.string()).default([]),
});
export type ProductionPlan = z.infer<typeof ProductionPlanSchema>;
