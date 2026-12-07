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
};
