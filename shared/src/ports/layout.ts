import { z } from 'zod';
import { BubbleTypeSchema, PanelShapeSchema } from '../domain/spec.js';

/** 排版层视觉特效（P2）：集中线 / 速度线 / 拟声字贴纸。 */
export const VisualEffectKindSchema = z.enum([
  'concentration_lines',
  'speed_lines',
  'sfx_sticker',
]);
export type VisualEffectKind = z.infer<typeof VisualEffectKindSchema>;

export const VisualEffectSchema = z.object({
  kind: VisualEffectKindSchema,
  intensity: z.number().min(0).max(1).optional(),
  text: z.string().optional(), // sfx_sticker 的拟声字，如「哗啦——」
  position: z.object({ x: z.number(), y: z.number() }).optional(),
});
export type VisualEffect = z.infer<typeof VisualEffectSchema>;

/** 文本框类型：对白气泡 / 旁白矩形框 / 字幕条 / 拟声字贴纸。 */
export const TextBoxKindSchema = z.enum([
  'dialogue_bubble',
  'narration_box',
  'subtitle_bar',
  'sfx_sticker',
]);
export type TextBoxKind = z.infer<typeof TextBoxKindSchema>;

export const LayoutPanelSchema = z.object({
  imageUrl: z.string(),
  shape: PanelShapeSchema,
  bubbleText: z.array(z.string()).optional(),
  bubblePosition: z.object({ x: z.number(), y: z.number() }).optional(),
  bubbleType: BubbleTypeSchema.optional(),
  textBoxKind: TextBoxKindSchema.optional(),
  effects: z.array(VisualEffectSchema).default([]),
});

export const LayoutRequestSchema = z.object({
  panels: z.array(LayoutPanelSchema),
  pageSize: z.enum(['a4', 'webtoon']),
  readingDirection: z.enum(['ltr', 'rtl', 'vertical']),
  format: z.enum(['png', 'pdf']),
  idemKey: z.string(),
});

export const LayoutResultSchema = z.object({
  outputUrl: z.string(),
  format: z.enum(['png', 'pdf']),
  effectsApplied: z.array(z.string()).default([]),
  textBoxesApplied: z.array(z.string()).default([]),
});

export type LayoutPanel = z.infer<typeof LayoutPanelSchema>;
export type LayoutRequest = z.infer<typeof LayoutRequestSchema>;
export type LayoutResult = z.infer<typeof LayoutResultSchema>;
