import { z } from 'zod';
import { PipelineKindSchema, StoryBibleSchema, ShotListSchema, PanelScriptSchema } from './spec.js';

/** 对话轮次中的一条消息 */
export const ChatMessageSchema = z.object({
  role: z.enum(['user', 'assistant']),
  content: z.string(),
});

export type ChatMessage = z.infer<typeof ChatMessageSchema>;

/** 生成规格草稿：用户想法 + 产线类型 + 已有对话 */
export const GenerateSpecRequestSchema = z.object({
  projectId: z.string(),
  kind: PipelineKindSchema,
  idea: z.string().min(1),
  history: z.array(ChatMessageSchema).default([]),
});

/** LLM 产出的结构化草稿（storyBible + 对应分镜） */
export const SpecDraftSchema = z.object({
  storyBible: StoryBibleSchema.omit({
    id: true,
    projectId: true,
    version: true,
    approvedAt: true,
    supersededById: true,
  }),
  shotList: ShotListSchema.omit({
    id: true,
    projectId: true,
    bibleVersionId: true,
    version: true,
  }).optional(),
  panelScript: PanelScriptSchema.omit({
    id: true,
    projectId: true,
    bibleVersionId: true,
    version: true,
  }).optional(),
});

export type SpecDraft = z.infer<typeof SpecDraftSchema>;

/** 提交规格：把草稿固化为不可变快照 */
export const CommitSpecRequestSchema = z.object({
  projectId: z.string(),
  kind: PipelineKindSchema,
  draft: SpecDraftSchema,
});

/** 规格版本视图 */
export const SpecVersionViewSchema = z.object({
  id: z.string(),
  projectId: z.string(),
  version: z.number().int().positive(),
  kind: PipelineKindSchema,
  storyBible: StoryBibleSchema,
  shotList: ShotListSchema.nullable(),
  panelScript: PanelScriptSchema.nullable(),
  status: z.enum(['DRAFT', 'APPROVED', 'SUPERSEDED']),
  approvedAt: z.string().nullable(),
  supersededById: z.string().nullable(),
  createdAt: z.string(),
});

export type SpecVersionView = z.infer<typeof SpecVersionViewSchema>;

/** 驳回规格：授权重新生成新版本 */
export const RejectSpecRequestSchema = z.object({
  projectId: z.string(),
  specVersionId: z.string(),
  reason: z.string().min(1),
});
