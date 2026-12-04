import { z } from 'zod';

// ---------- Story Bible（共享上游） ----------

export const CharacterSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string(),
  appearance: z.string(),
  costume: z.string(),
  referenceImageUrl: z.string().nullable().optional(),
  voiceId: z.string().nullable().optional(),
});

export const LocationSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string(),
  normalizedName: z.string(),
  referenceImageUrl: z.string().nullable().optional(),
});

export const StoryBibleSchema = z.object({
  id: z.string(),
  projectId: z.string(),
  version: z.number().int().positive(),
  logline: z.string(),
  genre: z.string(),
  style: z.string(),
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

// ---------- 动漫分格 ----------

export const PanelShapeSchema = z.enum(['rect', 'tall', 'wide', 'circle']);

export const MangaPanelSchema = z.object({
  id: z.string(),
  order: z.number().int().nonnegative(),
  shape: PanelShapeSchema,
  visualPrompt: z.string(),
  bubbleText: z.array(z.string()),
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
