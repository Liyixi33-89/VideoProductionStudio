// API client：只经 TS 网关（localhost HTTP）访问业务，不直连 worker。
// 后端契约源在 Python Pydantic，TS 侧类型来自 @vps/shared 的 Zod 镜像。

export interface SpecVersionView {
  id: string;
  projectId: string;
  version: number;
  kind: string;
  storyBible: Record<string, unknown>;
  shotList: Record<string, unknown> | null;
  panelScript: Record<string, unknown> | null;
  status: 'DRAFT' | 'APPROVED' | 'SUPERSEDED';
  approvedAt: string | null;
  supersededById: string | null;
  rejectReason: string | null;
  createdAt: string;
}

export interface GenerateSpecResponse {
  storyBible: Record<string, unknown>;
  shotList?: Record<string, unknown>;
  panelScript?: Record<string, unknown>;
}

// ---------- 关键帧 / 视频 / 合成 ----------

export interface KeyframeView {
  id: string;
  shotId: string;
  version: number;
  prompt: string;
  negativePrompt: string | null;
  refImages: string[];
  url: string;
  qcResult: string;
  approvedAt: string | null;
  supersededById: string | null;
  createdAt: string;
}

export interface VideoClipView {
  id: string;
  shotId: string;
  keyframeId: string;
  version: number;
  url: string;
  durationSec: number;
  qcResult: string;
  createdAt: string;
}

export interface ComposeResultView {
  renderJobId: string;
  outputUrl: string;
  srt?: string;
  narrationUrls?: string[];
  language?: string | null;
  translationId?: string | null;
  srtPath?: string | null;
  degradeReason?: string | null;
}

// ---------- 动漫画格 / 排版 ----------

export interface MangaPanelView {
  id: string;
  pageId: string;
  order: number;
  shape: string;
  visualPrompt: string;
  bubbleText: string[] | null;
  shotSize?: string | null;
  hook?: string | null;
  negativePrompt?: string | null;
  bubbleType?: string | null;
  bubblePosition?: Record<string, number> | null;
  layoutHint?: Record<string, unknown> | null;
  refImages: string[];
  locationId?: string | null;
  control?: Record<string, unknown> | null;
  effects?: unknown[];
  imageUrl: string | null;
  regenerateMode?: string | null;
  degradeReason?: string | null;
  approvedAt: string | null;
}

export interface ComposePagesResultView {
  renderJobId: string;
  outputUrl: string;
  format: string;
  panelCount: number;
  effectsApplied: string[];
  textBoxesApplied: string[];
  language?: string | null;
  translationId?: string | null;
}

// ---------- 妆造 / 一致性 ----------

export interface CharacterLookView {
  id: string;
  characterId: string;
  version: number;
  outfit: string;
  makeup: string;
  hairstyle: string;
  accessories: string[];
  episodeRange?: string | null;
  referenceImageUrl?: string | null;
  supersededById?: string | null;
  createdAt: string;
}

export interface CharacterConsistencyView {
  characterId: string;
  checkedAssetIds: string[];
  similarity: number;
  driftPositions: Array<{ assetId: string; field: string; expected: string; found: boolean }>;
  threshold: number;
  consistent: boolean;
  checkedAt: string;
}

// ---------- 多语种译配 ----------

export interface TranslationView {
  id: string;
  specId: string;
  kind: string;
  language: string;
  sourceLanguage: string;
  shots: Record<string, string>;
  panels: Record<string, string[]>;
  createdAt: string;
}

// ---------- 质检 / 内容安全 / 缓存 ----------

export interface QualityReportView {
  assetId: string;
  kind: 'image' | 'video' | 'long_image';
  score: number;
  issues: Array<{ category: string; location: string | null; severity: string; message: string; suggestion: string | null }>;
  redoSuggested: boolean;
  threshold: number;
  modelVersion: string | null;
  checkedAt: string;
}

export interface ModerationResultView {
  passed: boolean;
  reason: string | null;
  source: string;
}

export interface CacheEntryView {
  id: string;
  cacheKey: string;
  assetUrl: string | null;
  hitCount: number;
  expiresAt: string | null;
  createdAt: string;
}

// ---------- 媒体引擎 ----------

export interface MediaResultView {
  outputUrl: string;
  [key: string]: unknown;
}

export interface ProductionPlanView {
  mode: string;
  [key: string]: unknown;
}

// ---------- M5 自定义模式：协议 / provider 配置 ----------

export type ProtocolMode = 'builtin' | 'custom';
export type AuthScheme = 'bearer' | 'header' | 'none';

export interface CapabilitiesView {
  supportsRefImages: boolean;
  supportsImageToVideo: boolean;
  maxRefImages?: number | null;
  supportsFirstLastFrame?: boolean | null;
  maxDurationSec?: number | null;
  nativeAudio?: boolean | null;
  supportsAudioInput?: boolean | null;
  supportsVoiceCloning?: boolean | null;
  supportsInpainting?: boolean | null;
  supportsOutpainting?: boolean | null;
  supportsControlnet?: boolean | null;
}

export interface PricingView {
  currency: string;
  costPerImage?: number | null;
  costPerSecond?: number | null;
  costPer1kChars?: number | null;
}

export interface ProtocolDescriptorView {
  id: string;
  name: string;
  mode: ProtocolMode;
  baseUrl: string;
  authScheme: AuthScheme;
  requestMapping: Record<string, unknown>;
  responseMapping: Record<string, unknown>;
  capabilities: CapabilitiesView;
  pricing?: PricingView | null;
  fallbackProtocolIds?: string[];
}

export interface ProviderConfigView {
  role: string;
  provider: string;
  modelName: string;
  apiKeyRef: string | null;
  baseUrl: string | null;
  enabled: boolean;
  capabilities: string[];
}

export interface ProviderPresetView {
  id: string;
  name: string;
  roles: string[];
  authScheme: string;
  defaultModels: Record<string, string>;
  keyEnv: Record<string, string[]>;
  capabilities: string[];
  note?: string | null;
}

export interface ProviderSelectionResultView {
  role: string;
  providerId: string;
  model: string;
  apiKeyRef: string | null;
  enabled: boolean;
}

export interface TestConnectionResultView {
  ok: boolean;
  [key: string]: unknown;
}

export interface LlmTestResult {
  ok: boolean;
  statusCode: number;
  apiKind: string;
  model: string;
  reply: string;
}

// ---------- M5 预算上限 ----------

export interface BudgetView {
  projectId: string;
  limit: number | null; // null = 未设上限（默认关闭）
  spent: number;
  currency: string;
  exceeded: boolean;
}

// ---------- M6 系列化生产 ----------

export interface SeriesView {
  id: string;
  title: string;
  genre: string;
  style: string;
  status: string;
  createdAt: string;
  updatedAt: string;
}

export interface EpisodeView {
  id: string;
  seriesId: string;
  index: number;
  title: string;
  synopsis: string;
  projectId: string;
  status: string;
}

export interface PropView {
  id: string;
  seriesId: string;
  kind: string;
  name: string;
  description: string;
  referenceImageUrl: string | null;
  tags: string[];
}

export interface VisualStyleView {
  id: string;
  name: string;
  kind: string;
  description: string;
  promptPrefix: string;
  negativePrompt: string | null;
  builtin: boolean;
}

export interface SeriesDetail extends SeriesView {
  episodes: EpisodeView[];
  props: PropView[];
}

export interface ReuseContext {
  seriesId: string;
  style: string;
  promptPrefix: string | null;
  negativePrompt: string | null;
  specId: string | null;
  characters: Array<Record<string, unknown>>;
  locations: Array<Record<string, unknown>>;
  characterAssets: Array<{ characterId: string; kind: string; imageUrl: string | null }>;
  props: PropView[];
}

export interface ConsistencyCheck {
  code: string;
  passed: boolean;
  severity: 'error' | 'warning';
  message: string;
  episodes: number[];
  [key: string]: unknown;
}

export interface SeriesConsistency {
  seriesId: string;
  style: string;
  consistent: boolean;
  verified: boolean;
  checkedEpisodes: number[];
  unverifiedEpisodes: number[];
  episodes: Array<Record<string, unknown>>;
  checks: ConsistencyCheck[];
  issues: ConsistencyCheck[];
  warnings: ConsistencyCheck[];
  checkedAt: string;
}

export interface ExportedArtifact {
  renderJobId: string;
  kind: string;
  status: string;
  outputUrl: string | null;
  exportStatus: 'exported' | 'skipped' | 'failed';
  reason?: string;
  path?: string;
  relativePath?: string;
  sizeBytes?: number;
}

export interface BatchResult extends EpisodeView {
  action?: string;
  reason?: string;
  runId?: string;
  specId?: string | null;
  runStatus?: string | null;
  outputs?: Array<{ renderJobId: string; kind: string; status: string; outputUrl: string | null }>;
  artifacts?: ExportedArtifact[];
  exportedCount?: number;
  exportPath?: string;
  totalCost?: number;
}

// ---------- M5 恢复语义：运行记录 ----------

export interface RunView {
  id: string;
  projectId: string;
  kind: string;
  specVersionId: string;
  status: string;
  currentStage: string;
  checkpointRef?: string | null;
  createdAt: string;
  updatedAt: string;
}

// list_runs 的只读投影（FR-10.1）
export interface RunListView extends RunView {
  totalCost: number;
  keyframeCount: number;
  clipCount: number;
  lastError: Record<string, unknown> | null;
  sourceRoute: string;
}

export interface WorkflowEventView {
  id: string;
  runId: string;
  type: string;
  payload: Record<string, unknown>;
  createdAt: string;
}

// 桌面端渲染进程从 file:// 加载页面，绝对路径 /api 无效：直接指向Electron主进程拉起的网关。
// Web/开发模式走 Vite 的 /api 代理（vite.config.ts 会去掉前缀）。
interface DesktopBridge {
  gatewayPort?: number;
  credentials?: {
    save(name: string, key: string): Promise<{ name: string; apiKeyRef: string }>;
    list(): Promise<Array<{ name: string; apiKeyRef: string }>>;
    remove(name: string): Promise<boolean>;
  };
}

function desktopBridge(): DesktopBridge | undefined {
  return (globalThis as { vps?: DesktopBridge }).vps;
}

function apiBase(): string {
  const port = desktopBridge()?.gatewayPort;
  return port ? `http://127.0.0.1:${port}` : '/api';
}

/** 桌面端凭证桥（DPAPI 加密，只回传 env:XXX 引用名）；Web/开发模式为 null。 */
export function desktopCredentials(): DesktopBridge['credentials'] | null {
  return desktopBridge()?.credentials ?? null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? 'GET').toUpperCase();
  // Fastify 对「Content-Type: application/json 但空 body」返回 400；无 body 的写操作统一补 {}。
  const needsEmptyBody = ['POST', 'PUT', 'PATCH', 'DELETE'].includes(method) && init?.body === undefined;
  const res = await fetch(`${apiBase()}${path}`, {
    ...init,
    method,
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    ...(needsEmptyBody ? { body: '{}' } : {}),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error((body as { error?: string }).error ?? `HTTP ${res.status}`);
  }
  // DELETE 返回 204，无 body
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

function jsonBody(value: unknown): string {
  return JSON.stringify(value);
}

export const api = {
  // 规格 / 对话收敛
  listSpecs: (projectId: string) => request<{ items: SpecVersionView[] }>(`/projects/${projectId}/specs`),

  getSpec: (specId: string) => request<SpecVersionView>(`/specs/${specId}`),

  generateSpec: (projectId: string, kind: string, idea: string) =>
    request<GenerateSpecResponse>(`/projects/${projectId}/generate-spec`, {
      method: 'POST',
      body: jsonBody({ kind, idea, history: [] }),
    }),

  // 提交规格草稿为不可变快照（落库，DRAFT 态）
  commitSpec: (
    projectId: string,
    kind: string,
    storyBible: Record<string, unknown>,
    shotList?: Record<string, unknown> | null,
    panelScript?: Record<string, unknown> | null,
  ) =>
    request<{ id: string; projectId: string; version: number; kind: string; status: string }>(
      `/projects/${projectId}/specs`,
      {
        method: 'POST',
        body: jsonBody({ kind, storyBible, shotList, panelScript }),
      },
    ),

  approveSpec: (specId: string) =>
    request<SpecVersionView>(`/specs/${specId}/approve`, { method: 'POST' }),

  rejectSpec: (specId: string, reason: string) =>
    request<SpecVersionView>(`/specs/${specId}/reject`, {
      method: 'POST',
      body: jsonBody({ reason }),
    }),

  // ---------- 自定义模式 ----------
  listProtocols: () => request<{ items: ProtocolDescriptorView[] }>('/protocols'),

  registerProtocol: (descriptor: ProtocolDescriptorView) =>
    request<ProtocolDescriptorView>('/protocols', {
      method: 'POST',
      body: jsonBody(descriptor),
    }),

  unregisterProtocol: (id: string) =>
    request<void>(`/protocols/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  testConnection: (id: string) =>
    request<TestConnectionResultView>(`/protocols/${encodeURIComponent(id)}/test-connection`, {
      method: 'POST',
    }),

  // 决策 #37：前端直填 Key，worker 加密落库（不回传明文/密文）
  saveApiKey: (protocolId: string, apiKey: string, modelId: string) =>
    request<{ hasEncryptedKey: boolean; persistent: boolean }>('/credentials/key', {
      method: 'POST',
      body: jsonBody({ protocolId, apiKey, modelId }),
    }),

  // 最小真实请求验证当前 LLM 的 Key / 端点 / 模型；密钥不回显
  testLlm: () => request<LlmTestResult>('/llm/test', { method: 'POST' }),

  listProviderConfigs: () =>
    request<{ items: ProviderConfigView[]; presets: ProviderPresetView[] }>('/config/providers'),

  selectProvider: (selection: {
    role: string;
    providerId: string;
    model?: string;
    baseUrl?: string;
    apiKeyRef?: string;
  }) =>
    request<ProviderSelectionResultView>('/config/providers/select', {
      method: 'POST',
      body: jsonBody(selection),
    }),

  // ---------- 预算上限 ----------
  getBudget: (projectId: string) =>
    request<BudgetView>(`/projects/${encodeURIComponent(projectId)}/budget`),

  setBudget: (projectId: string, limit: number | null) =>
    request<BudgetView>(`/projects/${encodeURIComponent(projectId)}/budget`, {
      method: 'PUT',
      body: jsonBody({ limit }),
    }),

  // ---------- 运行记录 / 恢复 ----------
  listRuns: (projectId?: string) =>
    request<{ items: RunListView[] }>(`/runs${projectId ? `?projectId=${encodeURIComponent(projectId)}` : ''}`),

  getRun: (runId: string) => request<RunView>(`/runs/${encodeURIComponent(runId)}`),

  listRunEvents: (runId: string) =>
    request<{ items: WorkflowEventView[] }>(`/runs/${encodeURIComponent(runId)}/events`),

  resumeRun: (runId: string, reason: string) =>
    request<RunView>(`/runs/${encodeURIComponent(runId)}/resume`, {
      method: 'POST',
      body: jsonBody({ reason }),
    }),

  // ---------- M6 系列化生产 ----------
  listStyles: () => request<{ items: VisualStyleView[] }>('/styles'),

  listSeries: () => request<{ items: SeriesView[] }>('/series'),

  createSeries: (input: { title: string; genre: string; style: string }) =>
    request<SeriesView>('/series', { method: 'POST', body: jsonBody(input) }),

  getSeries: (seriesId: string) =>
    request<SeriesDetail>(`/series/${encodeURIComponent(seriesId)}`),

  createEpisode: (
    seriesId: string,
    input: { index: number; title: string; synopsis: string },
  ) =>
    request<EpisodeView>(`/series/${encodeURIComponent(seriesId)}/episodes`, {
      method: 'POST',
      body: jsonBody(input),
    }),

  createProp: (
    seriesId: string,
    input: {
      kind: string;
      name: string;
      description: string;
      referenceImageUrl?: string | null;
      tags?: string[];
    },
  ) =>
    request<PropView>(`/series/${encodeURIComponent(seriesId)}/props`, {
      method: 'POST',
      body: jsonBody(input),
    }),

  getReuseContext: (seriesId: string) =>
    request<ReuseContext>(`/series/${encodeURIComponent(seriesId)}/reuse-context`),

  getSeriesConsistency: (seriesId: string) =>
    request<SeriesConsistency>(`/series/${encodeURIComponent(seriesId)}/consistency`),

  batchSeries: (seriesId: string, action: 'generate' | 'export', aspectRatio: '16:9' | '9:16' = '16:9') =>
    request<{ items: BatchResult[] }>(`/series/${encodeURIComponent(seriesId)}/batch`, {
      method: 'POST',
      body: jsonBody({ action, aspectRatio }),
    }),

  // ---------- 关键帧（M2） ----------
  generateKeyframes: (specId: string) =>
    request<{ items: KeyframeView[] }>(`/specs/${encodeURIComponent(specId)}/keyframes`, {
      method: 'POST',
    }),

  regenerateKeyframe: (keyframeId: string) =>
    request<KeyframeView>(`/keyframes/${encodeURIComponent(keyframeId)}/regenerate`, { method: 'POST' }),

  approveKeyframe: (keyframeId: string) =>
    request<KeyframeView>(`/keyframes/${encodeURIComponent(keyframeId)}/approve`, { method: 'POST' }),

  rejectKeyframe: (keyframeId: string, reason: string) =>
    request<KeyframeView>(`/keyframes/${encodeURIComponent(keyframeId)}/reject`, {
      method: 'POST',
      body: jsonBody({ reason }),
    }),

  // ---------- 视频（M3） ----------
  generateVideos: (specId: string) =>
    request<{ items: VideoClipView[] }>(`/specs/${encodeURIComponent(specId)}/videos`, {
      method: 'POST',
    }),

  listVideos: (specId: string) =>
    request<{ items: VideoClipView[] }>(`/specs/${encodeURIComponent(specId)}/videos`),

  // ---------- 合成（M4） ----------
  composeVideo: (specId: string, language?: string) =>
    request<ComposeResultView>(`/specs/${encodeURIComponent(specId)}/compose`, {
      method: 'POST',
      body: jsonBody({ language }),
    }),

  // ---------- 动漫画格（M4） ----------
  generatePanels: (specId: string, protocolId?: string) =>
    request<{ items: MangaPanelView[] }>(`/specs/${encodeURIComponent(specId)}/panels`, {
      method: 'POST',
      body: jsonBody({ protocolId }),
    }),

  approvePanel: (panelId: string) =>
    request<MangaPanelView>(`/panels/${encodeURIComponent(panelId)}/approve`, { method: 'POST' }),

  rejectPanel: (panelId: string, reason: string) =>
    request<MangaPanelView>(`/panels/${encodeURIComponent(panelId)}/reject`, {
      method: 'POST',
      body: jsonBody({ reason }),
    }),

  regeneratePanel: (panelId: string, opts?: { maskImageUrl?: string; maskMode?: string; protocolId?: string }) =>
    request<MangaPanelView>(`/panels/${encodeURIComponent(panelId)}/regenerate`, {
      method: 'POST',
      body: jsonBody(opts ?? {}),
    }),

  adaptPanel: (panelId: string, payload?: { observations?: unknown[]; directives?: unknown[]; maskImageUrl?: string; protocolId?: string }) =>
    request<Record<string, unknown>>(`/panels/${encodeURIComponent(panelId)}/adapt`, {
      method: 'POST',
      body: jsonBody(payload ?? {}),
    }),

  listAdaptations: (panelId: string) =>
    request<{ items: Record<string, unknown>[] }>(`/panels/${encodeURIComponent(panelId)}/adaptations`),

  composePages: (specId: string, format: 'pdf' | 'png' = 'pdf', language?: string) =>
    request<ComposePagesResultView>(`/specs/${encodeURIComponent(specId)}/compose-pages`, {
      method: 'POST',
      body: jsonBody({ format, language }),
    }),

  // ---------- 角色视觉资产（FR-12.5） ----------
  generateReferenceAsset: (specId: string, characterId: string, kind = 'identity_board', style?: string) =>
    request<Record<string, unknown>>(
      `/specs/${encodeURIComponent(specId)}/characters/${encodeURIComponent(characterId)}/reference-assets`,
      { method: 'POST', body: jsonBody({ kind, style }) },
    ),

  listReferenceAssets: (characterId: string) =>
    request<{ items: Record<string, unknown>[] }>(`/characters/${encodeURIComponent(characterId)}/reference-assets`),

  // ---------- 妆造 / 一致性（迭代一 FR-14/17） ----------
  createLook: (characterId: string, payload: Record<string, unknown>) =>
    request<CharacterLookView>(`/characters/${encodeURIComponent(characterId)}/looks`, {
      method: 'POST',
      body: jsonBody(payload),
    }),

  listLooks: (characterId: string) =>
    request<{ items: CharacterLookView[] }>(`/characters/${encodeURIComponent(characterId)}/looks`),

  checkCharacterConsistency: (characterId: string, identityProfile: Record<string, unknown>, assetIds: string[]) =>
    request<CharacterConsistencyView>(`/characters/${encodeURIComponent(characterId)}/consistency`, {
      method: 'POST',
      body: jsonBody({ identityProfile, assetIds }),
    }),

  // ---------- 多语种译配（FR-12.5） ----------
  generateTranslations: (specId: string, language = 'en', sourceLanguage = 'zh') =>
    request<TranslationView>(`/specs/${encodeURIComponent(specId)}/translations`, {
      method: 'POST',
      body: jsonBody({ language, sourceLanguage }),
    }),

  listTranslations: (specId: string) =>
    request<{ items: TranslationView[] }>(`/specs/${encodeURIComponent(specId)}/translations`),

  getTranslation: (specId: string, language: string) =>
    request<TranslationView>(`/specs/${encodeURIComponent(specId)}/translations/${encodeURIComponent(language)}`),

  // ---------- 质检 / 内容安全 / 缓存（迭代一 I2~I4） ----------
  checkQuality: (payload: Record<string, unknown>) =>
    request<QualityReportView>('/quality/check', {
      method: 'POST',
      body: jsonBody(payload),
    }),

  checkModeration: (text: string) =>
    request<ModerationResultView>('/moderation/check', {
      method: 'POST',
      body: jsonBody({ text }),
    }),

  cacheLookup: (payload: Record<string, unknown>) =>
    request<{ hit: boolean; cacheKey: string } & Partial<CacheEntryView>>('/cache/lookup', {
      method: 'POST',
      body: jsonBody(payload),
    }),

  cachePut: (payload: Record<string, unknown>) =>
    request<CacheEntryView>('/cache/put', {
      method: 'POST',
      body: jsonBody(payload),
    }),

  cacheInvalidate: (cacheKey: string) =>
    request<void>(`/cache/${encodeURIComponent(cacheKey)}`, { method: 'DELETE' }),

  renderLayoutSegments: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/render/layout/segments', {
      method: 'POST',
      body: jsonBody(payload),
    }),

  // ---------- 媒体引擎 / 生产计划 ----------
  productionPlan: (mode: string) =>
    request<ProductionPlanView>('/production/plan', {
      method: 'POST',
      body: jsonBody({ mode }),
    }),

  mediaStitch: (payload: { imageUrls: string[]; idemKey?: string; format?: string }) =>
    request<MediaResultView>('/media/stitch', {
      method: 'POST',
      body: jsonBody(payload),
    }),

  mediaSlideshow: (payload: Record<string, unknown>) =>
    request<MediaResultView>('/media/slideshow', {
      method: 'POST',
      body: jsonBody(payload),
    }),
};
