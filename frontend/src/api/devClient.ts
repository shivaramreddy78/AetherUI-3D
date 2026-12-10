import { WorkspaceApiError } from './workspaceClient';
import type { ApiErrorEnvelope } from '../types/workspace';
import type {
  AIRuntimeStatus,
  CodeExplainResponse,
  DevelopmentPlanResponse,
  ErrorDiagnosisResponse,
  PlanListResponse,
  ProjectAnalysisResponse,
  ProjectValidationResponse,
} from '../types/devIntelligence';
import { notifyIfSessionExpired, withSessionSecurity } from './requestSecurity';

async function requestDevJson<T>(
  input: string,
  init?: RequestInit
): Promise<T> {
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
      errObj.message ?? `Request failed with status ${response.status}.`
    );
  }
  return parsed as T;
}

export const devClient = {
  getRuntimeStatus(signal?: AbortSignal): Promise<AIRuntimeStatus> {
    return requestDevJson<AIRuntimeStatus>('/api/v1/ai/runtime', { signal });
  },

  updateRuntimeConfig(
    payload: {
      execution_mode?: 'demo_mock' | 'live_ai';
      model_id?: string;
      thinking_level?: 'low' | 'medium' | 'high';
    },
    signal?: AbortSignal
  ): Promise<AIRuntimeStatus> {
    return requestDevJson<AIRuntimeStatus>('/api/v1/ai/runtime', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal,
    });
  },

  verifyRuntimeModel(signal?: AbortSignal): Promise<AIRuntimeStatus> {
    return requestDevJson<AIRuntimeStatus>('/api/v1/ai/verify', {
      method: 'POST',
      signal,
    });
  },

  analyzeProject(
    projectId: string,
    payload: { focus?: string | null; include_ai_summary?: boolean } = {},
    signal?: AbortSignal
  ): Promise<ProjectAnalysisResponse> {
    return requestDevJson<ProjectAnalysisResponse>(
      `/api/v1/workspaces/${encodeURIComponent(projectId)}/dev/analyze`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal,
      }
    );
  },

  createPlan(
    projectId: string,
    payload: { goal: string; target_paths?: string[] },
    signal?: AbortSignal
  ): Promise<DevelopmentPlanResponse> {
    return requestDevJson<DevelopmentPlanResponse>(
      `/api/v1/workspaces/${encodeURIComponent(projectId)}/dev/plan`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal,
      }
    );
  },

  listPlans(projectId: string, signal?: AbortSignal): Promise<PlanListResponse> {
    return requestDevJson<PlanListResponse>(
      `/api/v1/workspaces/${encodeURIComponent(projectId)}/dev/plans`,
      { signal }
    );
  },

  applyPlan(
    projectId: string,
    planId: string,
    payload: { approve: true; selected_change_ids?: string[] },
    signal?: AbortSignal
  ): Promise<DevelopmentPlanResponse> {
    return requestDevJson<DevelopmentPlanResponse>(
      `/api/v1/workspaces/${encodeURIComponent(projectId)}/dev/plans/${encodeURIComponent(planId)}/apply`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal,
      }
    );
  },

  rejectPlan(
    projectId: string,
    planId: string,
    reason?: string | null,
    signal?: AbortSignal
  ): Promise<DevelopmentPlanResponse> {
    return requestDevJson<DevelopmentPlanResponse>(
      `/api/v1/workspaces/${encodeURIComponent(projectId)}/dev/plans/${encodeURIComponent(planId)}/reject`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ reject: true, reason: reason ?? null }),
        signal,
      }
    );
  },

  rollbackPlan(
    projectId: string,
    planId: string,
    confirm: boolean,
    signal?: AbortSignal
  ): Promise<DevelopmentPlanResponse> {
    return requestDevJson<DevelopmentPlanResponse>(
      `/api/v1/workspaces/${encodeURIComponent(projectId)}/dev/plans/${encodeURIComponent(planId)}/rollback`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ confirm }),
        signal,
      }
    );
  },

  validateProject(
    projectId: string,
    signal?: AbortSignal
  ): Promise<ProjectValidationResponse> {
    return requestDevJson<ProjectValidationResponse>(
      `/api/v1/workspaces/${encodeURIComponent(projectId)}/dev/validate`,
      {
        method: 'POST',
        signal,
      }
    );
  },

  diagnoseError(
    projectId: string,
    payload: { error_text: string; affected_path?: string | null; include_ai_hypotheses?: boolean },
    signal?: AbortSignal
  ): Promise<ErrorDiagnosisResponse> {
    return requestDevJson<ErrorDiagnosisResponse>(
      `/api/v1/workspaces/${encodeURIComponent(projectId)}/dev/diagnose`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal,
      }
    );
  },

  explainCode(
    projectId: string,
    payload: {
      path: string;
      selected_code?: string | null;
      start_line?: number | null;
      end_line?: number | null;
      question?: string | null;
    },
    signal?: AbortSignal
  ): Promise<CodeExplainResponse> {
    return requestDevJson<CodeExplainResponse>(
      `/api/v1/workspaces/${encodeURIComponent(projectId)}/dev/explain`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal,
      }
    );
  },
};
