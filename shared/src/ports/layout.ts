import { z } from 'zod';
import { PanelShapeSchema } from '../domain/spec.js';

export const LayoutPanelSchema = z.object({
  imageUrl: z.string(),
  shape: PanelShapeSchema,
  bubbleText: z.array(z.string()).optional(),
  bubblePosition: z.object({ x: z.number(), y: z.number() }).optional(),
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
});

export type LayoutPanel = z.infer<typeof LayoutPanelSchema>;
export type LayoutRequest = z.infer<typeof LayoutRequestSchema>;
export type LayoutResult = z.infer<typeof LayoutResultSchema>;
