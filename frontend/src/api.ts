import type { ActionResponse, Difficulty, Job, MapSummary, Material, Result, Snapshot, WrongNote } from './types.ts';

/** 백엔드 오류. code는 백엔드가 정한 값, message는 화면에 그대로 보여 줄 한국어 문장. */
export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new ApiError(0, 'network', '서버에 연결하지 못했어요. 백엔드가 켜져 있는지 확인해 주세요.');
  }
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    // 형태가 세 가지다: {code, message} (자료 API) / {detail: {code, message}} / {detail: "문장"} (인증 API)
    const detail = body?.detail ?? body;
    const code = typeof detail === 'object' && detail ? String(detail.code ?? 'error') : 'error';
    const message =
      typeof detail === 'string' ? detail
        : typeof detail?.message === 'string' ? detail.message
          : '요청을 처리하지 못했어요. 잠시 뒤 다시 시도해 주세요.';
    throw new ApiError(response.status, code, message);
  }
  return body as T;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

export const api = {
  listMaps: () => request<MapSummary[]>('/api/maps'),
  getMap: (id: string) => request<Snapshot>(`/api/maps/${encodeURIComponent(id)}`),
  act: (id: string, action: Record<string, unknown>) =>
    request<ActionResponse>(`/api/maps/${encodeURIComponent(id)}/actions`, json('POST', action)),
  result: (id: string) => request<Result>(`/api/maps/${encodeURIComponent(id)}/result`),
  wrongNote: (id: string, nodeId?: string) =>
    request<WrongNote>(`/api/maps/${encodeURIComponent(id)}/wrong-note${nodeId ? `?node_id=${encodeURIComponent(nodeId)}` : ''}`),
  updateMap: (id: string, patch: { title?: string; favorite?: boolean }) =>
    request<MapSummary>(`/api/maps/${encodeURIComponent(id)}`, json('PATCH', patch)),
  deleteMap: (id: string) => request<void>(`/api/maps/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  uploadMaterial: (files: File[]) => {
    const form = new FormData();
    const batch = files.length > 1;
    for (const file of files) form.append(batch ? 'files' : 'file', file);
    return request<Material>(batch ? '/api/materials/batch' : '/api/materials', { method: 'POST', body: form });
  },
  startGeneration: (body: { material_id: string; title: string; difficulty: Difficulty; file_name: string }) =>
    request<Job>('/api/maps/generate', json('POST', body)),
  job: (id: string) => request<Job>(`/api/maps/jobs/${encodeURIComponent(id)}`),
  createSample: (body: { title: string; difficulty: Difficulty }) =>
    request<{ mapId: string }>('/api/maps/sample', json('POST', body)),

  authStatus: () => request<{ authenticated: boolean; models?: string[]; model?: string }>('/api/auth/status'),
  chooseModel: (model: string) => request<{ model: string }>('/api/auth/model', json('PUT', { model })),
  logout: () => request<{ authenticated: boolean }>('/api/auth/logout', { method: 'POST' }),
  login: () => request<{ authenticated: boolean }>('/api/auth/login', { method: 'POST' }),
};
