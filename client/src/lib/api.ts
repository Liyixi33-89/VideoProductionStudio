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

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error((body as { error?: string }).error ?? `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  listSpecs: (projectId: string) => request<{ items: SpecVersionView[] }>(`/projects/${projectId}/specs`),

  getSpec: (specId: string) => request<SpecVersionView>(`/specs/${specId}`),

  generateSpec: (projectId: string, kind: string, idea: string) =>
    request<GenerateSpecResponse>(`/projects/${projectId}/generate-spec`, {
      method: 'POST',
      body: JSON.stringify({ kind, idea, history: [] }),
    }),

  approveSpec: (specId: string) =>
    request<SpecVersionView>(`/specs/${specId}/approve`, { method: 'POST' }),

  rejectSpec: (specId: string, reason: string) =>
    request<SpecVersionView>(`/specs/${specId}/reject`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
};
