import type { CodeSynthesisResponse, VisualAnalysisResponse } from '../types/visual';
import type {
  ApiErrorEnvelope,
  WorkspaceBatchSaveResponse,
  WorkspaceFileContentResponse,
  WorkspaceListResponse,
  WorkspacePreviewResponse,
  WorkspaceProjectResponse,
} from '../types/workspace';
import { notifyIfSessionExpired, withSessionSecurity } from './requestSecurity';

export class WorkspaceApiError extends Error {
  readonly statusCode: number;
  readonly errorCode: string;

  constructor(statusCode: number, errorCode: string, message: string) {
    super(message);
    this.name = 'WorkspaceApiError';
    this.statusCode = statusCode;
    this.errorCode = errorCode;
  }
}

const API_BASE = '/api/v1/workspaces';

export interface WorkspaceRequestOptions {
  signal?: AbortSignal;
}

export function isAbortError(err: unknown): boolean {
  if (err instanceof DOMException && err.name === 'AbortError') {
    return true;
  }
  return typeof err === 'object' && err !== null && (err as { name?: unknown }).name === 'AbortError';
}

async function requestJson<T>(input: string, init?: RequestInit): Promise<T> {
  const response = await fetch(input, withSessionSecurity(init));
  notifyIfSessionExpired(response);
  let parsed: unknown = null;
  try {
    parsed = await response.json();
  } catch {
    parsed = null;
  }

  if (!response.ok) {
    const errObj = (parsed ?? {}) as Partial<ApiErrorEnvelope>;
    throw new WorkspaceApiError(
      response.status,
      errObj.error_code ?? `HTTP_${response.status}`,
      errObj.message ?? `Request failed with status ${response.status}.`,
    );
  }
  return parsed as T;
}

export const workspaceClient = {
  listProjects(options?: WorkspaceRequestOptions): Promise<WorkspaceListResponse> {
    return requestJson<WorkspaceListResponse>(
      API_BASE,
      options?.signal ? { signal: options.signal } : undefined,
    );
  },

  createProject(payload: {
    name: string;
    description?: string;
    starter_template?: 'blank' | 'static_html';
  }): Promise<WorkspaceProjectResponse> {
    return requestJson<WorkspaceProjectResponse>(API_BASE, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  openProject(
    projectId: string,
    options?: WorkspaceRequestOptions,
  ): Promise<WorkspaceProjectResponse> {
    return requestJson<WorkspaceProjectResponse>(
      `${API_BASE}/${encodeURIComponent(projectId)}`,
      options?.signal ? { signal: options.signal } : undefined,
    );
  },

  renameProject(
    projectId: string,
    payload: { name: string; description?: string },
  ): Promise<WorkspaceProjectResponse> {
    return requestJson<WorkspaceProjectResponse>(`${API_BASE}/${encodeURIComponent(projectId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  resetProject(projectId: string): Promise<WorkspaceProjectResponse> {
    return requestJson<WorkspaceProjectResponse>(
      `${API_BASE}/${encodeURIComponent(projectId)}/reset`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ confirm: true }),
      },
    );
  },

  deleteProject(projectId: string): Promise<{ deleted_project_id: string; status: 'deleted' }> {
    return requestJson(`${API_BASE}/${encodeURIComponent(projectId)}?confirm=true`, {
      method: 'DELETE',
    });
  },

  synthesizeAndInit(formData: FormData): Promise<WorkspaceProjectResponse> {
    return requestJson<WorkspaceProjectResponse>(`${API_BASE}/synthesize-and-init`, {
      method: 'POST',
      body: formData,
    });
  },

  initFromSynthesisJson(payload: {
    project_name: string;
    description?: string;
    synthesis_result: unknown;
    allow_duplicate_import?: boolean;
  }): Promise<WorkspaceProjectResponse> {
    return requestJson<WorkspaceProjectResponse>(`${API_BASE}/init-from-synthesis`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  readFile(
    projectId: string,
    filePath: string,
    options?: WorkspaceRequestOptions,
  ): Promise<WorkspaceFileContentResponse> {
    const q = new URLSearchParams({ path: filePath });
    return requestJson<WorkspaceFileContentResponse>(
      `${API_BASE}/${encodeURIComponent(projectId)}/file?${q.toString()}`,
      options?.signal ? { signal: options.signal } : undefined,
    );
  },

  createEntry(
    projectId: string,
    payload: { path: string; kind: 'file' | 'folder'; content?: string; overwrite?: boolean },
  ): Promise<WorkspaceProjectResponse> {
    return requestJson<WorkspaceProjectResponse>(
      `${API_BASE}/${encodeURIComponent(projectId)}/files`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    );
  },

  saveFile(
    projectId: string,
    payload: { path: string; content: string; expected_sha256?: string | null },
  ): Promise<WorkspaceFileContentResponse> {
    return requestJson<WorkspaceFileContentResponse>(
      `${API_BASE}/${encodeURIComponent(projectId)}/files`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    );
  },

  batchSaveFiles(
    projectId: string,
    files: Array<{ path: string; content: string; expected_sha256?: string | null }>,
  ): Promise<WorkspaceBatchSaveResponse> {
    return requestJson<WorkspaceBatchSaveResponse>(
      `${API_BASE}/${encodeURIComponent(projectId)}/files/batch`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ files }),
      },
    );
  },

  moveEntry(
    projectId: string,
    payload: { source_path: string; dest_path: string; overwrite?: boolean },
  ): Promise<WorkspaceProjectResponse> {
    return requestJson<WorkspaceProjectResponse>(
      `${API_BASE}/${encodeURIComponent(projectId)}/files/move`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    );
  },

  deleteEntry(projectId: string, filePath: string): Promise<WorkspaceProjectResponse> {
    const q = new URLSearchParams({ path: filePath, confirm: 'true' });
    return requestJson<WorkspaceProjectResponse>(
      `${API_BASE}/${encodeURIComponent(projectId)}/files?${q.toString()}`,
      { method: 'DELETE' },
    );
  },

  buildPreview(
    projectId: string,
    entryPath?: string,
    options?: WorkspaceRequestOptions,
  ): Promise<WorkspacePreviewResponse> {
    const suffix = entryPath ? `?${new URLSearchParams({ entry_path: entryPath }).toString()}` : '';
    return requestJson<WorkspacePreviewResponse>(
      `${API_BASE}/${encodeURIComponent(projectId)}/preview${suffix}`,
      {
        method: 'POST',
        ...(options?.signal ? { signal: options.signal } : {}),
      },
    );
  },

  analyzeDesign(
    formData: FormData,
    options?: WorkspaceRequestOptions,
  ): Promise<VisualAnalysisResponse> {
    return requestJson<VisualAnalysisResponse>('/api/v1/analyze', {
      method: 'POST',
      body: formData,
      ...(options?.signal ? { signal: options.signal } : {}),
    });
  },

  synthesizeCode(
    formData: FormData,
    options?: WorkspaceRequestOptions,
  ): Promise<CodeSynthesisResponse> {
    return requestJson<CodeSynthesisResponse>('/api/v1/synthesize', {
      method: 'POST',
      body: formData,
      ...(options?.signal ? { signal: options.signal } : {}),
    });
  },
};
