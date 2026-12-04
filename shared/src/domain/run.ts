import { z } from 'zod';
import { PipelineKindSchema } from './spec.js';

// ---------- 工作流状态 ----------

export const RunStatusSchema = z.enum([
  'DRAFTING',
  'SPEC_READY',
  'SPEC_APPROVED',
  'KEYFRAMING',
  'WAITING_KEYFRAME_APPROVAL',
  'PANEL_GENERATING',
  'WAITING_PANEL_APPROVAL',
  'VIDEO_GENERATING',
  'CLIPS_QC',
  'LAYOUT_RENDERING',
  'COMPOSING',
  'WAITING_RECOVERY',
  'COMPLETED',
  'FAILED',
  'CANCELLED',
]);

export const WorkflowRunSchema = z.object({
  id: z.string(),
  projectId: z.string(),
  kind: PipelineKindSchema,
  specVersionId: z.string(),
  status: RunStatusSchema,
  currentStage: z.string(),
  createdAt: z.string(),
  updatedAt: z.string(),
});

export type RunStatus = z.infer<typeof RunStatusSchema>;
export type WorkflowRun = z.infer<typeof WorkflowRunSchema>;

// ---------- 事件（append-only） ----------

export const WorkflowEventTypeSchema = z.enum([
  'spec.committed',
  'spec.approved',
  'keyframe.submitted',
  'keyframe.completed',
  'keyframe.failed',
  'keyframe.approval_requested',
  'keyframe.approved',
  'keyframe.rejected',
  'panel.submitted',
  'panel.completed',
  'panel.approval_requested',
  'panel.approved',
  'panel.rejected',
  'video.submitted',
  'video.completed',
  'video.failed',
  'video.qc_passed',
  'video.qc_failed',
  'clip.approval_requested',
  'clip.approved',
  'clip.rejected',
  'budget.estimated',
  'budget.exceeded',
  'render.started',
  'render.completed',
  'provider.failover',
  'run.completed',
  'run.failed',
  'run.cancelled',
]);

export const WorkflowEventSchema = z.object({
  id: z.string(),
  runId: z.string(),
  type: WorkflowEventTypeSchema,
  payload: z.record(z.unknown()),
  idempotencyKey: z.string(),
  createdAt: z.string(),
});

export type WorkflowEventType = z.infer<typeof WorkflowEventTypeSchema>;
export type WorkflowEvent = z.infer<typeof WorkflowEventSchema>;

// ---------- 成本账本 ----------

export const CostLedgerEntrySchema = z.object({
  id: z.string(),
  runId: z.string(),
  shotId: z.string().nullable(),
  kind: z.enum(['image', 'video', 'tts', 'layout']),
  estimated: z.number().nonnegative(),
  actual: z.number().nullable(),
  currency: z.string(),
  createdAt: z.string(),
});

export type CostLedgerEntry = z.infer<typeof CostLedgerEntrySchema>;
