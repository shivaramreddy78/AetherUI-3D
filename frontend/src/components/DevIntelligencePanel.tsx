import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  Ban,
  CheckCircle2,
  Cpu,
  Eye,
  FileCode2,
  GitCompare,
  PlayCircle,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  XCircle,
} from 'lucide-react';
import { devClient } from '../api/devClient';
import { WorkspaceApiError } from '../api/workspaceClient';
import { VisualDesignPanel } from './VisualDesignPanel';
import type {
  AIRuntimeStatus,
  CodeExplainResponse,
  DevelopmentPlanResponse,
  ErrorDiagnosisResponse,
  OrchestrationTelemetry,
  ProjectAnalysisResponse,
  ProjectValidationResponse,
} from '../types/devIntelligence';

type DevTab = 'analyze' | 'explain' | 'vision' | 'plan' | 'validate' | 'diagnose';

export interface ExplainCodeTrigger {
  path: string;
  selectedCode: string | null;
  startLine: number | null;
  endLine: number | null;
  seq: number;
}

interface PanelFailureState {
  op: string;
  errorCode: string;
  message: string;
  hint: string;
  retryable: boolean;
  retry: () => void;
}

export interface DevIntelligencePanelProps {
  projectId: string | null;
  projectName: string | null;
  activeFilePath?: string | null;
  explainRequest?: ExplainCodeTrigger | null;
  visible?: boolean;
  mobileActive?: boolean;
  onSwitchToPreview: () => void;
  onWorkspaceMutated: () => Promise<void>;
  onOpenFile?: (path: string, lineHint?: number | null) => void;
  onInitWorkspaceFromSynthesis?: (payload: {
    project_name: string;
    description: string;
    synthesis_result: Record<string, unknown>;
  }) => Promise<void>;
  onErrorBanner: (message: string) => void;
  onStatusMessage: (message: string) => void;
}

function fmtErr(err: unknown): string {
  if (err instanceof WorkspaceApiError) {
    return `[${err.errorCode}] ${err.message}`;
  }
  if (err instanceof Error) {
    return err.message;
  }
  return 'AI engineering request failed.';
}

function hintForErrorCode(code: string): { hint: string; retryable: boolean } {
  switch (code) {
    case 'PROVIDER_NOT_CONFIGURED':
      return {
        hint: 'Set GEMINI_API_KEY in backend/.env on the server or switch back to Offline Mock mode.',
        retryable: false,
      };
    case 'PROVIDER_MODEL_UNAVAILABLE':
      return {
        hint: 'Select a supported model such as gemini-4-hydrogen and run Verify Model.',
        retryable: false,
      };
    case 'PROVIDER_RATE_LIMITED':
      return {
        hint: 'Upstream Gemini quota/rate limit reached. Wait a moment, then click Retry.',
        retryable: true,
      };
    case 'PROVIDER_TIMEOUT':
    case 'PROVIDER_UNAVAILABLE':
      return {
        hint: 'Transient upstream delay or outage. Safe to retry or narrow target scope.',
        retryable: true,
      };
    case 'PROVIDER_INVALID_RESPONSE':
      return {
        hint: 'Gemini rejected the request settings or returned invalid structured output. Verify the selected model supports this workflow, then retry.',
        retryable: true,
      };
    case 'AI_REQUEST_IN_FLIGHT':
      return {
        hint: 'Wait for the duplicate active request to complete before retrying.',
        retryable: true,
      };
    default:
      return {
        hint: 'Review input details or server status and retry if appropriate.',
        retryable: true,
      };
  }
}

const OrchestrationBadges: React.FC<{ info?: OrchestrationTelemetry | null; tokensOut?: number | null; retries?: number }> = ({
  info,
  tokensOut,
  retries,
}) => {
  if (!info) return null;
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', alignItems: 'center', fontSize: '11px' }}>
      <span className="ws-badge" title={info.routing_reason}>
        task: {info.task_classification}
      </span>
      <span className="ws-badge">
        context: {info.selected_context_paths.length} file(s) · ~{info.estimated_input_tokens}/{info.token_budget} tok
      </span>
      {typeof tokensOut === 'number' && (
        <span className="ws-badge">output: {tokensOut} tok</span>
      )}
      {typeof retries === 'number' && retries > 0 && (
        <span className="ws-badge ws-badge-warn">retries: {retries}</span>
      )}
      {info.completeness_status !== 'complete' && (
        <span className="ws-badge ws-badge-warn">plan: {info.completeness_status}</span>
      )}
    </div>
  );
};

export const DevIntelligencePanel: React.FC<DevIntelligencePanelProps> = ({
  projectId,
  projectName,
  activeFilePath = null,
  explainRequest = null,
  visible = true,
  mobileActive = false,
  onSwitchToPreview,
  onWorkspaceMutated,
  onOpenFile,
  onInitWorkspaceFromSynthesis,
  onErrorBanner,
  onStatusMessage,
}) => {
  const [activeTab, setActiveTab] = useState<DevTab>('analyze');
  const [busyOp, setBusyOp] = useState<string | null>(null);
  const [runtimeStatus, setRuntimeStatus] = useState<AIRuntimeStatus | null>(null);
  const [runtimeBusy, setRuntimeBusy] = useState(false);
  const [runtimeStatusError, setRuntimeStatusError] = useState<string | null>(null);
  const [panelError, setPanelError] = useState<PanelFailureState | null>(null);

  const [focusInput, setFocusInput] = useState('');
  const [analysis, setAnalysis] = useState<ProjectAnalysisResponse | null>(null);

  const [explainPathInput, setExplainPathInput] = useState('');
  const [explainQuestionInput, setExplainQuestionInput] = useState('');
  const [pendingSelection, setPendingSelection] = useState<{
    selectedCode: string | null;
    startLine: number | null;
    endLine: number | null;
  } | null>(null);
  const [explanation, setExplanation] = useState<CodeExplainResponse | null>(null);

  const [goalInput, setGoalInput] = useState('');
  const [targetPathsInput, setTargetPathsInput] = useState('');
  const [plans, setPlans] = useState<DevelopmentPlanResponse[]>([]);
  const [activePlan, setActivePlan] = useState<DevelopmentPlanResponse | null>(null);
  const [selectedChangeIds, setSelectedChangeIds] = useState<Set<string>>(new Set());
  const [confirmRollbackPlanId, setConfirmRollbackPlanId] = useState<string | null>(null);

  const [validation, setValidation] = useState<ProjectValidationResponse | null>(null);

  const [errorTextInput, setErrorTextInput] = useState('');
  const [affectedPathInput, setAffectedPathInput] = useState('');
  const [diagnosis, setDiagnosis] = useState<ErrorDiagnosisResponse | null>(null);

  const epochRef = useRef(0);
  const seqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const lastExplainSeqRef = useRef<number>(0);

  // Load safe server AI runtime capabilities (no API keys ever fetched or stored)
  useEffect(() => {
    const controller = new AbortController();
    if (typeof devClient.getRuntimeStatus === 'function') {
      void devClient
        .getRuntimeStatus(controller.signal)
        .then((res) => {
          setRuntimeStatus(res);
          setRuntimeStatusError(null);
        })
        .catch((err: unknown) => {
          if (!controller.signal.aborted) {
            setRuntimeStatusError(fmtErr(err));
          }
        });
    }
    return () => {
      controller.abort();
    };
  }, []);

  // Invalidate any in-flight requests and clear stale project data on project switch or unmount.
  useEffect(() => {
    epochRef.current += 1;
    seqRef.current += 1;
    abortRef.current?.abort();
    abortRef.current = null;
    setBusyOp(null);
    setPanelError(null);
    setAnalysis(null);
    setExplanation(null);
    setPendingSelection(null);
    setExplainPathInput('');
    setPlans([]);
    setActivePlan(null);
    setSelectedChangeIds(new Set());
    setConfirmRollbackPlanId(null);
    setValidation(null);
    setDiagnosis(null);
    setTargetPathsInput('');

    if (!projectId) return;
    const epoch = epochRef.current;
    const controller = new AbortController();
    abortRef.current = controller;

    void devClient
      .listPlans(projectId, controller.signal)
      .then((res) => {
        if (epoch !== epochRef.current) return;
        setPlans(res.plans);
        if (res.plans.length > 0) {
          setActivePlan(res.plans[0]);
          setSelectedChangeIds(new Set(res.plans[0].changes.map((c) => c.change_id)));
        }
      })
      .catch(() => {
        // Ignore abort / initial empty plans failure cleanly
      });

    return () => {
      controller.abort();
    };
  }, [projectId]);

  const startCall = useCallback((op: string) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const epoch = epochRef.current;
    const seq = ++seqRef.current;
    setPanelError(null);
    setBusyOp(op);
    return { controller, isCurrent: () => epoch === epochRef.current && seq === seqRef.current };
  }, []);

  const handleCancelActive = useCallback(() => {
    if (!busyOp) return;
    seqRef.current += 1;
    abortRef.current?.abort();
    abortRef.current = null;
    const cancelledOp = busyOp;
    setBusyOp(null);
    onStatusMessage(`Cancelled ${cancelledOp} request.`);
  }, [busyOp, onStatusMessage]);

  const recordFailure = useCallback(
    (op: string, err: unknown, retry: () => void) => {
      const msg = fmtErr(err);
      const code = err instanceof WorkspaceApiError ? err.errorCode : 'AI_REQUEST_ERROR';
      const detail = err instanceof WorkspaceApiError ? err.message : msg;
      const { hint, retryable } = hintForErrorCode(code);
      setPanelError({
        op,
        errorCode: code,
        message: detail,
        hint,
        retryable,
        retry,
      });
    },
    []
  );

  const handleRuntimeUpdate = async (patch: {
    execution_mode?: 'demo_mock' | 'live_ai';
    model_id?: string;
    thinking_level?: 'low' | 'medium' | 'high';
  }) => {
    if (runtimeBusy || typeof devClient.updateRuntimeConfig !== 'function') return;
    setRuntimeBusy(true);
    setPanelError(null);
    try {
      const updated = await devClient.updateRuntimeConfig(patch);
      setRuntimeStatus(updated);
      onStatusMessage(
        `AI engine set to ${updated.execution_mode} (${updated.active_model})`
      );
    } catch (err) {
      recordFailure('runtime', err, () => {
        void handleRuntimeUpdate(patch);
      });
    } finally {
      setRuntimeBusy(false);
    }
  };

  const handleVerifyModel = async () => {
    if (runtimeBusy || typeof devClient.verifyRuntimeModel !== 'function') return;
    setRuntimeBusy(true);
    setPanelError(null);
    try {
      const verified = await devClient.verifyRuntimeModel();
      setRuntimeStatus(verified);
      onStatusMessage(verified.status_message);
    } catch (err) {
      recordFailure('verify', err, () => {
        void handleVerifyModel();
      });
    } finally {
      setRuntimeBusy(false);
    }
  };

  const handleAnalyze = async () => {
    if (!projectId || busyOp) return;
    const { controller, isCurrent } = startCall('analyze');
    try {
      const res = await devClient.analyzeProject(
        projectId,
        { focus: focusInput.trim() || null, include_ai_summary: true },
        controller.signal
      );
      if (!isCurrent()) return;
      setAnalysis(res);
      onStatusMessage(`Analyzed ${projectName ?? projectId} (${res.file_insights.length} files)`);
    } catch (err) {
      if (!isCurrent() || (err instanceof DOMException && err.name === 'AbortError')) return;
      recordFailure('analyze', err, () => {
        void handleAnalyze();
      });
    } finally {
      if (isCurrent()) setBusyOp(null);
    }
  };

  const handleCreatePlan = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!projectId || busyOp) return;
    const goal = goalInput.trim();
    if (goal.length < 3) {
      onErrorBanner('Enter at least 3 characters describing the development goal.');
      return;
    }
    const parsedTargets = targetPathsInput
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    const planPayload = parsedTargets.length > 0 ? { goal, target_paths: parsedTargets } : { goal };
    const { controller, isCurrent } = startCall('plan');
    try {
      const plan = await devClient.createPlan(projectId, planPayload, controller.signal);
      if (!isCurrent()) return;
      setActivePlan(plan);
      setPlans((prev) => [plan, ...prev.filter((p) => p.plan_id !== plan.plan_id)]);
      setSelectedChangeIds(new Set(plan.changes.map((c) => c.change_id)));
      onStatusMessage(`Generated plan ${plan.plan_id} (${plan.plan_status})`);
    } catch (err) {
      if (!isCurrent() || (err instanceof DOMException && err.name === 'AbortError')) return;
      recordFailure('plan', err, () => {
        void handleCreatePlan();
      });
    } finally {
      if (isCurrent()) setBusyOp(null);
    }
  };

  const handleApplyPlan = async () => {
    if (!projectId || !activePlan || !activePlan.can_apply || busyOp) return;
    const ids = Array.from(selectedChangeIds);
    if (ids.length === 0) {
      onErrorBanner('Select at least one proposed file change to apply.');
      return;
    }
    const { controller, isCurrent } = startCall('apply');
    try {
      const updated = await devClient.applyPlan(
        projectId,
        activePlan.plan_id,
        { approve: true, selected_change_ids: ids },
        controller.signal
      );
      if (!isCurrent()) return;
      setActivePlan(updated);
      setPlans((prev) => prev.map((p) => (p.plan_id === updated.plan_id ? updated : p)));
      await onWorkspaceMutated();
      onStatusMessage(`Applied ${updated.applied_change_ids.length} change(s) from ${updated.plan_id}`);
    } catch (err) {
      if (!isCurrent() || (err instanceof DOMException && err.name === 'AbortError')) return;
      recordFailure('apply', err, () => {
        void handleApplyPlan();
      });
    } finally {
      if (isCurrent()) setBusyOp(null);
    }
  };

  const handleRejectPlan = async () => {
    if (
      !projectId ||
      !activePlan ||
      busyOp ||
      typeof devClient.rejectPlan !== 'function' ||
      (activePlan.plan_status !== 'pending_review' && activePlan.plan_status !== 'validation_failed')
    ) {
      return;
    }
    const { controller, isCurrent } = startCall('reject');
    try {
      const rejected = await devClient.rejectPlan(
        projectId,
        activePlan.plan_id,
        'Declined by user during change review.',
        controller.signal
      );
      if (!isCurrent()) return;
      setActivePlan(rejected);
      setPlans((prev) => prev.map((p) => (p.plan_id === rejected.plan_id ? rejected : p)));
      onStatusMessage(`Rejected plan ${rejected.plan_id}`);
    } catch (err) {
      if (!isCurrent() || (err instanceof DOMException && err.name === 'AbortError')) return;
      recordFailure('reject', err, () => {
        void handleRejectPlan();
      });
    } finally {
      if (isCurrent()) setBusyOp(null);
    }
  };

  const handleConfirmRollback = async () => {
    if (!projectId || !confirmRollbackPlanId || busyOp) return;
    const targetPlanId = confirmRollbackPlanId;
    setConfirmRollbackPlanId(null);
    const { controller, isCurrent } = startCall('rollback');
    try {
      const rolled = await devClient.rollbackPlan(projectId, targetPlanId, true, controller.signal);
      if (!isCurrent()) return;
      if (activePlan?.plan_id === rolled.plan_id) {
        setActivePlan(rolled);
      }
      setPlans((prev) => prev.map((p) => (p.plan_id === rolled.plan_id ? rolled : p)));
      await onWorkspaceMutated();
      onStatusMessage(`Rolled back plan ${rolled.plan_id}`);
    } catch (err) {
      if (!isCurrent() || (err instanceof DOMException && err.name === 'AbortError')) return;
      recordFailure('rollback', err, () => {
        setConfirmRollbackPlanId(targetPlanId);
      });
    } finally {
      if (isCurrent()) setBusyOp(null);
    }
  };

  const handleValidate = async () => {
    if (!projectId || busyOp) return;
    const { controller, isCurrent } = startCall('validate');
    try {
      const res = await devClient.validateProject(projectId, controller.signal);
      if (!isCurrent()) return;
      setValidation(res);
      onStatusMessage(`Static validation: ${res.overall_status} (${res.error_count} errors)`);
    } catch (err) {
      if (!isCurrent() || (err instanceof DOMException && err.name === 'AbortError')) return;
      recordFailure('validate', err, () => {
        void handleValidate();
      });
    } finally {
      if (isCurrent()) setBusyOp(null);
    }
  };

  const handleDiagnose = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!projectId || busyOp) return;
    const errTxt = errorTextInput.trim();
    if (!errTxt) {
      onErrorBanner('Paste an error or diagnostic message to analyze.');
      return;
    }
    const { controller, isCurrent } = startCall('diagnose');
    try {
      const res = await devClient.diagnoseError(
        projectId,
        {
          error_text: errTxt,
          affected_path: affectedPathInput.trim() || null,
          include_ai_hypotheses: true,
        },
        controller.signal
      );
      if (!isCurrent()) return;
      setDiagnosis(res);
      onStatusMessage(
        `Diagnosed ${res.confirmed_errors.length} confirmed error(s), ${res.ai_hypotheses.length} hypothesis(es)`
      );
    } catch (err) {
      if (!isCurrent() || (err instanceof DOMException && err.name === 'AbortError')) return;
      recordFailure('diagnose', err, () => {
        void handleDiagnose();
      });
    } finally {
      if (isCurrent()) setBusyOp(null);
    }
  };

  const runExplainCode = useCallback(
    async (opts?: {
      path?: string;
      selectedCode?: string | null;
      startLine?: number | null;
      endLine?: number | null;
      question?: string | null;
    }) => {
      const targetPath = (opts?.path ?? explainPathInput ?? activeFilePath ?? '').trim();
      if (!projectId || busyOp || typeof devClient.explainCode !== 'function') return;
      if (!targetPath) {
        onErrorBanner('Enter or select a workspace file path to explain.');
        return;
      }
      const selectedCode = opts?.selectedCode !== undefined ? opts.selectedCode : (pendingSelection?.selectedCode ?? null);
      const startLine = opts?.startLine !== undefined ? opts.startLine : (pendingSelection?.startLine ?? null);
      const endLine = opts?.endLine !== undefined ? opts.endLine : (pendingSelection?.endLine ?? null);
      const qText = (opts?.question ?? explainQuestionInput).trim() || null;

      const { controller, isCurrent } = startCall('explain');
      try {
        const res = await devClient.explainCode(
          projectId,
          {
            path: targetPath,
            selected_code: selectedCode,
            start_line: startLine,
            end_line: endLine,
            question: qText,
          },
          controller.signal
        );
        if (!isCurrent()) return;
        setExplanation(res);
        onStatusMessage(`Explained ${res.path}${res.selection_range ? ` (${res.selection_range})` : ''}`);
      } catch (err) {
        if (!isCurrent() || (err instanceof DOMException && err.name === 'AbortError')) return;
        recordFailure('explain', err, () => {
          void runExplainCode(opts);
        });
      } finally {
        if (isCurrent()) setBusyOp(null);
      }
    },
    [
      activeFilePath,
      busyOp,
      explainPathInput,
      explainQuestionInput,
      onErrorBanner,
      onStatusMessage,
      pendingSelection,
      projectId,
      recordFailure,
      startCall,
    ]
  );

  useEffect(() => {
    if (!explainRequest || explainRequest.seq === lastExplainSeqRef.current) return;
    lastExplainSeqRef.current = explainRequest.seq;
    setActiveTab('explain');
    setExplainPathInput(explainRequest.path);
    setPendingSelection({
      selectedCode: explainRequest.selectedCode,
      startLine: explainRequest.startLine,
      endLine: explainRequest.endLine,
    });
    if (projectId && !busyOp) {
      void runExplainCode({
        path: explainRequest.path,
        selectedCode: explainRequest.selectedCode,
        startLine: explainRequest.startLine,
        endLine: explainRequest.endLine,
      });
    }
  }, [explainRequest, projectId, busyOp, runExplainCode]);

  const jumpToPlanWith = useCallback((goal: string, paths: string[] = []) => {
    setGoalInput(goal);
    setTargetPathsInput(paths.filter(Boolean).join(', '));
    setActiveTab('plan');
  }, []);

  const jumpToDiagnoseWith = useCallback((errText: string, path?: string | null) => {
    setErrorTextInput(errText);
    setAffectedPathInput(path ?? '');
    setActiveTab('diagnose');
  }, []);

  const modelChoices = runtimeStatus?.supported_models ?? [];
  const hasActiveInCatalog = modelChoices.some((m) => m.model_id === runtimeStatus?.active_model);
  const runtimeLabel = busyOp
    ? 'Request In Progress'
    : runtimeStatus?.availability_status === 'live_available'
      ? 'Connected — Live Gemini'
      : runtimeStatus?.availability_status === 'live_missing_credentials'
        ? 'Not Configured'
        : runtimeStatus?.availability_status === 'live_unavailable'
          ? 'Connection Failed'
          : runtimeStatus?.availability_status === 'mock_ready'
            ? 'Demo Mode'
            : runtimeStatus
              ? 'Ready to Verify'
              : runtimeStatusError
                ? 'Connection Failed'
                : 'Checking AI connection';
  const runtimeLabelClass =
    runtimeLabel === 'Connected — Live Gemini'
      ? 'ws-badge ws-badge-ok'
      : runtimeLabel === 'Connection Failed'
        ? 'ws-badge ws-badge-err'
        : runtimeLabel === 'Not Configured'
          ? 'ws-badge ws-badge-warn'
          : 'ws-badge';

  return (
    <section
      hidden={!visible}
      className={
        !visible
          ? 'ws-pane is-hidden'
          : mobileActive
            ? 'ws-pane is-mobile-active'
            : 'ws-pane'
      }
      aria-label="AI Engineering Panel"
    >
      <div className="ws-pane-header">
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <Cpu size={14} aria-hidden="true" />
          <span>AI Engineering</span>
          {busyOp && (
            <>
              <span className="ws-badge ws-badge-warn">running: {busyOp}</span>
              <button
                type="button"
                className="ws-btn"
                aria-label="Cancel AI Request"
                style={{ padding: '2px 7px', fontSize: '11px' }}
                onClick={handleCancelActive}
              >
                <Ban size={11} aria-hidden="true" />
                Cancel
              </button>
            </>
          )}
        </div>
        <button
          type="button"
          className="ws-btn"
          onClick={onSwitchToPreview}
          title="Switch back to Isolated Static Preview"
        >
          <Eye size={12} aria-hidden="true" />
          Preview
        </button>
      </div>

      {runtimeStatus && (
        <div
          data-testid="ai-runtime-strip"
          className="ws-runtime-strip"
          style={{
            padding: '8px 12px',
            borderBottom: '1px solid var(--border-subtle)',
            background: 'var(--bg-surface)',
            display: 'flex',
            flexDirection: 'column',
            gap: '6px',
            fontSize: '11px',
          }}
        >
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', alignItems: 'center', justifyContent: 'space-between' }}>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', alignItems: 'center' }}>
              <span data-testid="ai-runtime-mode-badge" className={runtimeLabelClass} role="status">
                {runtimeLabel}
              </span>
              <span className={runtimeStatus.api_key_configured ? 'ws-badge ws-badge-ok' : 'ws-badge'}>
                {runtimeStatus.api_key_configured ? 'Env Key: Ready' : 'Env Key: Missing'}
              </span>
            </div>

            <div style={{ display: 'flex', gap: '6px', alignItems: 'center', flexWrap: 'wrap' }}>
              <select
                aria-label="Active Gemini model"
                className="ws-select"
                style={{ padding: '3px 6px', fontSize: '11px' }}
                disabled={runtimeBusy || Boolean(busyOp)}
                value={runtimeStatus.active_model}
                onChange={(e) => {
                  void handleRuntimeUpdate({ model_id: e.target.value });
                }}
              >
                {!hasActiveInCatalog && (
                  <option value={runtimeStatus.active_model}>{runtimeStatus.active_model} (custom)</option>
                )}
                {modelChoices.map((m) => (
                  <option key={m.model_id} value={m.model_id}>
                    {m.display_name} ({m.model_id})
                  </option>
                ))}
              </select>

              <select
                aria-label="AI thinking level"
                className="ws-select"
                style={{ padding: '3px 6px', fontSize: '11px' }}
                disabled={runtimeBusy || Boolean(busyOp)}
                value={runtimeStatus.thinking_level}
                title={
                  runtimeStatus.thinking_level_overridden
                    ? 'Explicit runtime thinking-level override active'
                    : 'Configured AI thinking depth'
                }
                onChange={(e) => {
                  void handleRuntimeUpdate({
                    thinking_level: e.target.value as 'low' | 'medium' | 'high',
                  });
                }}
              >
                <option value="low">Thinking: Low</option>
                <option value="medium">Thinking: Medium</option>
                <option value="high">Thinking: High</option>
              </select>

              <button
                type="button"
                className="ws-btn"
                style={{ padding: '3px 8px', fontSize: '11px' }}
                disabled={
                  runtimeBusy ||
                  Boolean(busyOp) ||
                  (runtimeStatus.execution_mode === 'demo_mock' && !runtimeStatus.live_mode_allowed)
                }
                title={
                  runtimeStatus.execution_mode === 'demo_mock' && !runtimeStatus.live_mode_allowed
                    ? 'Configure GEMINI_API_KEY in server environment (.env) to enable live Gemini mode'
                    : 'Toggle between Offline Mock and Live Gemini mode'
                }
                onClick={() => {
                  void handleRuntimeUpdate({
                    execution_mode: runtimeStatus.execution_mode === 'demo_mock' ? 'live_ai' : 'demo_mock',
                  });
                }}
              >
                {runtimeStatus.execution_mode === 'demo_mock' ? 'Use Live AI' : 'Use Mock'}
              </button>

              {runtimeStatus.execution_mode === 'live_ai' && runtimeStatus.api_key_configured && (
                <button
                  type="button"
                  className="ws-btn"
                  style={{ padding: '3px 8px', fontSize: '11px' }}
                  disabled={runtimeBusy || Boolean(busyOp)}
                  onClick={() => {
                    void handleVerifyModel();
                  }}
                >
                  Verify Model
                </button>
              )}
            </div>
          </div>

          {runtimeStatus.active_compatibility.warning && (
            <div style={{ color: 'var(--warn, #fbbf24)' }}>
              {runtimeStatus.active_compatibility.warning}
            </div>
          )}
          {!runtimeStatus && (
            <div className="ws-runtime-fallback" role={runtimeStatusError ? 'alert' : 'status'}>
              {runtimeStatusError
                ? `AI connection status unavailable: ${runtimeStatusError}`
                : runtimeLabel}
            </div>
          )}
        </div>
      )}

      <div className="ws-tabs-bar" role="tablist" aria-label="AI Engineering Workflows">
        {(
          [
            ['analyze', 'Understand'],
            ['explain', 'Explain Code'],
          ] as Array<[DevTab, string]>
        ).map(([tabKey, label]) => (
          <button
            key={tabKey}
            type="button"
            role="tab"
            className="ws-tab"
            aria-selected={activeTab === tabKey}
            onClick={() => setActiveTab(tabKey)}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="ws-pane-body" style={{ padding: '12px', display: 'flex', flexDirection: 'column', gap: '12px' }}>
        {panelError && (
          <div
            data-testid="dev-inline-error"
            role="alert"
            style={{
              padding: '8px 10px',
              borderRadius: '6px',
              border: '1px solid rgba(248, 113, 113, 0.5)',
              background: 'rgba(248, 113, 113, 0.1)',
              fontSize: '12px',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: '8px',
            }}
          >
            <div>
              <strong>[{panelError.errorCode}]</strong> {panelError.message}
              <div style={{ color: 'var(--text-secondary)', fontSize: '11px', marginTop: '2px' }}>
                {panelError.hint}
              </div>
            </div>
            <div style={{ display: 'flex', gap: '6px', flexShrink: 0 }}>
              {panelError.retryable && (
                <button
                  type="button"
                  className="ws-btn ws-btn-primary"
                  style={{ padding: '3px 8px', fontSize: '11px' }}
                  disabled={Boolean(busyOp)}
                  onClick={() => {
                    const fn = panelError.retry;
                    setPanelError(null);
                    fn();
                  }}
                >
                  <RefreshCw size={11} aria-hidden="true" />
                  {busyOp ? 'Retrying…' : 'Retry'}
                </button>
              )}
              <button
                type="button"
                className="ws-btn"
                style={{ padding: '4px 10px', fontSize: '11px', marginLeft: '8px' }}
                onClick={() => setPanelError(null)}
                disabled={Boolean(busyOp)}
              >
                Dismiss
              </button>
            </div>
          </div>
        )}

        {!projectId && activeTab !== 'vision' ? (
          <div className="ws-empty-state">
            <span>Select or create a workspace project to use AI Engineering workflows (or open Design Vision to analyze a UI screenshot).</span>
          </div>
        ) : activeTab === 'vision' ? (
          <VisualDesignPanel
            projectId={projectId}
            projectName={projectName}
            onInitWorkspaceFromSynthesis={
              onInitWorkspaceFromSynthesis ?? (async () => {})
            }
            onSendFindingsToPlan={(goal) => jumpToPlanWith(goal)}
            onErrorBanner={onErrorBanner}
            onStatusMessage={onStatusMessage}
          />
        ) : activeTab === 'explain' ? (
          <>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void runExplainCode();
              }}
              style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}
            >
              <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                <input
                  type="text"
                  className="ws-input"
                  style={{ flex: 1, minWidth: '150px' }}
                  aria-label="File path to explain"
                  placeholder="Workspace relative path (e.g. index.html or src/App.tsx)..."
                  value={explainPathInput || activeFilePath || ''}
                  onChange={(e) => {
                    setExplainPathInput(e.target.value);
                    setPendingSelection(null);
                  }}
                />
                {activeFilePath && (
                  <button
                    type="button"
                    className="ws-btn"
                    onClick={() => {
                      setExplainPathInput(activeFilePath);
                      setPendingSelection(null);
                    }}
                  >
                    Use Active Tab
                  </button>
                )}
              </div>
              {pendingSelection?.selectedCode && (
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '11px' }}>
                  <span className="ws-badge ws-badge-ok">
                    Selection attached ({pendingSelection.startLine ? `L${pendingSelection.startLine}-L${pendingSelection.endLine}` : `${pendingSelection.selectedCode.length} chars`})
                  </span>
                  <button
                    type="button"
                    className="ws-btn"
                    style={{ padding: '2px 6px', fontSize: '11px' }}
                    onClick={() => setPendingSelection(null)}
                  >
                    Clear Selection
                  </button>
                </div>
              )}
              <div style={{ display: 'flex', gap: '8px' }}>
                <input
                  type="text"
                  className="ws-input"
                  style={{ flex: 1, minWidth: 0 }}
                  aria-label="Question about file or selection"
                  placeholder="Optional question (e.g. How does CSS cascade here?)..."
                  value={explainQuestionInput}
                  onChange={(e) => setExplainQuestionInput(e.target.value)}
                />
                <button
                  type="submit"
                  className="ws-btn ws-btn-primary"
                  disabled={Boolean(busyOp)}
                >
                  <FileCode2 size={12} aria-hidden="true" />
                  Explain File
                </button>
              </div>
            </form>

            {explanation && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', fontSize: '12px' }} data-testid="code-explanation-results">
                <OrchestrationBadges
                  info={explanation.orchestration_info}
                  tokensOut={explanation.provider_metadata.output_tokens_actual}
                  retries={explanation.provider_metadata.retry_count}
                />

                <div style={{ padding: '10px', background: 'var(--bg-surface)', borderRadius: '6px', border: '1px solid var(--border-subtle)' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '6px' }}>
                    <strong>
                      Static File &amp; Dependency Facts ({explanation.deterministic_facts.role} · {explanation.deterministic_facts.analysis_confidence})
                    </strong>
                    {onOpenFile && (
                      <button
                        type="button"
                        className="ws-btn"
                        style={{ padding: '2px 7px', fontSize: '11px' }}
                        onClick={() => onOpenFile(explanation.path)}
                      >
                        Open {explanation.path}
                      </button>
                    )}
                  </div>
                  <div style={{ marginTop: '6px', color: 'var(--text-secondary)', fontSize: '11px' }}>
                    Lines: {explanation.deterministic_facts.line_count} · Imports:{' '}
                    {explanation.deterministic_facts.imports.join(', ') || 'none'} · Exports:{' '}
                    {explanation.deterministic_facts.exports.join(', ') || 'none'}
                  </div>
                  <div style={{ marginTop: '4px', color: 'var(--text-secondary)', fontSize: '11px' }}>
                    Outbound: {explanation.deterministic_facts.outbound_dependencies.join(', ') || 'none'} · Inbound:{' '}
                    {explanation.deterministic_facts.inbound_dependents.join(', ') || 'none'}
                    {explanation.deterministic_facts.unresolved_dependencies.length > 0 && (
                      <span className="ws-badge ws-badge-err" style={{ marginLeft: '6px' }}>
                        Unresolved: {explanation.deterministic_facts.unresolved_dependencies.join(', ')}
                      </span>
                    )}
                  </div>
                </div>

                <div style={{ padding: '10px', background: 'var(--bg-surface)', borderRadius: '6px', border: '1px solid var(--border-subtle)' }}>
                  <strong>
                    AI Explanation ({explanation.provider_metadata.execution_mode} · {explanation.provider_metadata.model_used}):
                  </strong>
                  <p style={{ margin: '6px 0 0', color: 'var(--text-secondary)', lineHeight: 1.45 }}>
                    {explanation.ai_explanation}
                  </p>
                  <p style={{ margin: '6px 0 0', color: 'var(--text-secondary)', fontSize: '11px' }}>
                    <strong>Dependencies:</strong> {explanation.dependency_explanation}
                  </p>
                </div>

                {explanation.sections && explanation.sections.length > 0 && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', marginTop: '6px' }} aria-label="Structured code explanation sections">
                    {explanation.sections.map((sec, idx) => (
                      <details
                        key={`${sec.title}-${idx}`}
                        open
                        style={{
                          padding: '10px 12px',
                          background: 'var(--bg-surface)',
                          borderRadius: '8px',
                          border: '1px solid var(--border-subtle)',
                        }}
                      >
                        <summary style={{ cursor: 'pointer', fontWeight: 600, fontSize: '12px', color: 'var(--text-primary)', lineHeight: 1.4 }}>
                          {sec.title}
                        </summary>
                        <p style={{ margin: '8px 0 0', color: 'var(--text-secondary)', lineHeight: 1.55, fontSize: '12px', whiteSpace: 'pre-wrap' }}>
                          {sec.content}
                        </p>
                      </details>
                    ))}
                  </div>
                )}

                {explanation.suggested_improvements.length > 0 && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', marginTop: '4px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
                      <strong style={{ fontSize: '12px' }}>Suggested Improvements</strong>
                      <button
                        type="button"
                        className="ws-btn"
                        style={{ padding: '4px 10px', fontSize: '11px' }}
                        onClick={() =>
                          jumpToPlanWith(
                            `Improve '${explanation.path}': ${explanation.suggested_improvements.slice(0, 2).join(' ')}`,
                            [explanation.path]
                          )
                        }
                      >
                        Create Improvement Plan
                      </button>
                    </div>
                    <ul style={{ margin: 0, paddingLeft: '18px', color: 'var(--text-secondary)' }}>
                      {explanation.suggested_improvements.map((imp, idx) => (
                        <li key={idx}>{imp}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </>
        ) : activeTab === 'analyze' ? (
          <>
            <div style={{ display: 'flex', gap: '8px' }}>
              <input
                type="text"
                className="ws-input"
                style={{ flex: 1, minWidth: 0 }}
                placeholder="Optional focus (e.g. dependencies, layout)..."
                aria-label="Analysis focus"
                value={focusInput}
                onChange={(e) => setFocusInput(e.target.value)}
              />
              <button
                type="button"
                className="ws-btn ws-btn-primary"
                disabled={Boolean(busyOp)}
                onClick={() => {
                  void handleAnalyze();
                }}
              >
                <Sparkles size={12} aria-hidden="true" />
                Analyze Project
              </button>
            </div>

            {!analysis && !busyOp && (
              <div className="ws-ai-empty-state">
                <span className="ws-ai-empty-icon" aria-hidden="true">
                  <Sparkles size={17} />
                </span>
                <div>
                  <strong>Get to know this project</strong>
                  <p>
                    Analyze its structure, entry points, dependencies, and risks. Choose an optional focus
                    above to guide the summary.
                  </p>
                </div>
                <span className="ws-ai-empty-note">Static analysis · no project code is executed</span>
              </div>
            )}

            {analysis && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', fontSize: '12px' }}>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
                  <span className="ws-badge ws-badge-ok">{analysis.architecture_style}</span>
                  {analysis.detected_stack.map((s) => (
                    <span key={s} className="ws-badge">
                      {s}
                    </span>
                  ))}
                  {analysis.excluded_sensitive_paths.length > 0 && (
                    <span className="ws-badge ws-badge-warn">
                      {analysis.excluded_sensitive_paths.length} secret path(s) excluded
                    </span>
                  )}
                </div>

                <OrchestrationBadges
                  info={analysis.orchestration_info}
                  tokensOut={analysis.provider_metadata.output_tokens_actual}
                  retries={analysis.provider_metadata.retry_count}
                />

                {analysis.ai_summary && (
                  <div style={{ padding: '10px', background: 'var(--bg-surface)', borderRadius: '6px', border: '1px solid var(--border-subtle)' }}>
                    <strong>
                      Summary ({analysis.provider_metadata.execution_mode} · {analysis.provider_metadata.model_used}):
                    </strong>
                    <p style={{ margin: '6px 0 0', color: 'var(--text-secondary)', lineHeight: 1.45 }}>
                      {analysis.ai_summary}
                    </p>
                  </div>
                )}

                <div>
                  <strong>Entry Points &amp; Graph:</strong>{' '}
                  {analysis.entry_points.join(', ') || 'None detected'} · {analysis.dependency_edges.length} edge(s)
                  {analysis.circular_dependencies.length > 0 && (
                    <span className="ws-badge ws-badge-err" style={{ marginLeft: '6px' }}>
                      {analysis.circular_dependencies.length} cycle(s)
                    </span>
                  )}
                  {analysis.missing_dependencies.length > 0 && (
                    <span className="ws-badge ws-badge-err" style={{ marginLeft: '6px' }}>
                      missing: {analysis.missing_dependencies.join(', ')}
                    </span>
                  )}
                </div>

                {analysis.ai_recommendations.length > 0 && (
                  <div>
                    <strong>AI Recommendations:</strong>
                    <ul style={{ margin: '4px 0 0', paddingLeft: '18px', color: 'var(--text-secondary)' }}>
                      {analysis.ai_recommendations.map((rec, i) => (
                        <li key={i} style={{ marginBottom: '3px' }}>
                          {rec}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {analysis.file_insights.length > 0 && (
                  <div>
                    <strong>Analyzed Files &amp; Symbols ({analysis.file_insights.length}):</strong>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', marginTop: '4px', maxHeight: '180px', overflowY: 'auto' }}>
                      {analysis.file_insights.slice(0, 12).map((ins) => (
                        <div
                          key={ins.path}
                          style={{
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            gap: '6px',
                            padding: '5px 8px',
                            borderRadius: '4px',
                            background: 'var(--bg-surface)',
                            border: '1px solid var(--border-subtle)',
                          }}
                        >
                          <div style={{ minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                            <button
                              type="button"
                              className="ws-btn ws-btn-ghost"
                              style={{ padding: 0, fontWeight: 600 }}
                              onClick={() => onOpenFile?.(ins.path)}
                            >
                              {ins.path}
                            </button>{' '}
                            <span style={{ color: 'var(--text-muted)', fontSize: '11px' }}>
                              ({ins.role} · {ins.analysis_confidence} · {ins.symbols.length} sym · {ins.imports.length} imp)
                            </span>
                          </div>
                          <div style={{ display: 'flex', gap: '4px', flexShrink: 0 }}>
                            <button
                              type="button"
                              className="ws-btn"
                              style={{ padding: '2px 6px', fontSize: '11px' }}
                              onClick={() => {
                                setActiveTab('explain');
                                setExplainPathInput(ins.path);
                                setPendingSelection(null);
                                void runExplainCode({ path: ins.path, selectedCode: null, startLine: null, endLine: null });
                              }}
                            >
                              Explain
                            </button>
                            {ins.issues.length > 0 && (
                              <button
                                type="button"
                                className="ws-btn"
                                style={{ padding: '2px 6px', fontSize: '11px' }}
                                onClick={() =>
                                  jumpToPlanWith(`Resolve issues in ${ins.path}: ${ins.issues[0]}`, [ins.path])
                                }
                              >
                                Fix
                              </button>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {analysis.diagnostics.length > 0 && (
                  <ul style={{ margin: 0, paddingLeft: '18px', color: 'var(--text-secondary)' }}>
                    {analysis.diagnostics.map((d) => (
                      <li key={d.diagnostic_id} style={{ marginBottom: '4px' }}>
                        <code>[{d.source}:{d.confidence}]</code>{' '}
                        {d.path ? (
                          <button
                            type="button"
                            className="ws-btn ws-btn-ghost"
                            style={{ padding: '0 2px', fontWeight: 600 }}
                            onClick={() => onOpenFile?.(d.path as string, d.line_hint)}
                          >
                            {d.path}:
                          </button>
                        ) : null}{' '}
                        {d.message}{' '}
                        {d.severity !== 'info' && (
                          <button
                            type="button"
                            className="ws-btn ws-btn-ghost"
                            style={{ padding: '0 4px', fontSize: '11px' }}
                            onClick={() =>
                              jumpToPlanWith(
                                `Fix diagnostic: ${d.message}`,
                                d.path ? [d.path] : []
                              )
                            }
                          >
                            [Fix with Plan]
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </>
        ) : activeTab === 'plan' ? (
          <>
            <form
              onSubmit={(e) => {
                void handleCreatePlan(e);
              }}
              style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}
            >
              <textarea
                className="ws-textarea-sm"
                rows={3}
                aria-label="Development goal"
                placeholder="Describe desired workspace changes (e.g. Add accessible pricing summary card)..."
                value={goalInput}
                onChange={(e) => setGoalInput(e.target.value)}
              />
              <div style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
                <input
                  type="text"
                  className="ws-input"
                  style={{ flex: 1, minWidth: 0, fontSize: '11px' }}
                  aria-label="Optional target file paths"
                  placeholder="Optional target paths (comma-separated, e.g. index.html, styles.css)..."
                  value={targetPathsInput}
                  onChange={(e) => setTargetPathsInput(e.target.value)}
                />
                {activeFilePath && (
                  <button
                    type="button"
                    className="ws-btn"
                    style={{ padding: '3px 7px', fontSize: '11px' }}
                    onClick={() => setTargetPathsInput(activeFilePath)}
                  >
                    + Active File
                  </button>
                )}
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                  Changes require explicit review & approval before touching disk.
                </span>
                <button
                  type="submit"
                  className="ws-btn ws-btn-primary"
                  disabled={Boolean(busyOp)}
                >
                  <GitCompare size={12} aria-hidden="true" />
                  Generate Plan
                </button>
              </div>
            </form>

            {activePlan && (
              <div
                style={{
                  padding: '10px',
                  background: 'var(--bg-surface)',
                  borderRadius: '6px',
                  border: '1px solid var(--border-subtle)',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '10px',
                  fontSize: '12px',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                  <div>
                    <strong>{activePlan.plan_id}</strong>{' '}
                    <span
                      className={
                        activePlan.plan_status === 'applied'
                          ? 'ws-badge ws-badge-ok'
                          : activePlan.plan_status === 'validation_failed' || activePlan.plan_status === 'rejected'
                            ? 'ws-badge ws-badge-err'
                            : 'ws-badge ws-badge-warn'
                      }
                      data-testid="plan-status-badge"
                    >
                      {activePlan.plan_status}
                    </span>
                  </div>
                  <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                    {activePlan.can_apply && (
                      <button
                        type="button"
                        className="ws-btn ws-btn-primary"
                        disabled={Boolean(busyOp)}
                        onClick={() => {
                          void handleApplyPlan();
                        }}
                      >
                        <CheckCircle2 size={12} aria-hidden="true" />
                        Approve & Apply
                      </button>
                    )}
                    {(activePlan.plan_status === 'pending_review' || activePlan.plan_status === 'validation_failed') && (
                      <button
                        type="button"
                        className="ws-btn ws-btn-danger"
                        disabled={Boolean(busyOp)}
                        onClick={() => {
                          void handleRejectPlan();
                        }}
                      >
                        <XCircle size={12} aria-hidden="true" />
                        Reject Plan
                      </button>
                    )}
                    {activePlan.can_rollback && (
                      <button
                        type="button"
                        className="ws-btn ws-btn-danger"
                        disabled={Boolean(busyOp)}
                        onClick={() => setConfirmRollbackPlanId(activePlan.plan_id)}
                      >
                        <RotateCcw size={12} aria-hidden="true" />
                        Rollback Plan
                      </button>
                    )}
                  </div>
                </div>

                <OrchestrationBadges
                  info={activePlan.orchestration_info}
                  tokensOut={activePlan.provider_metadata.output_tokens_actual}
                  retries={activePlan.provider_metadata.retry_count}
                />

                <div style={{ color: 'var(--text-secondary)' }}>{activePlan.summary}</div>

                {activePlan.steps.length > 0 && (
                  <div>
                    <strong>Implementation Steps ({activePlan.steps.length}):</strong>
                    <ol style={{ margin: '4px 0 0', paddingLeft: '18px', color: 'var(--text-secondary)', fontSize: '11px' }}>
                      {activePlan.steps.map((st) => (
                        <li key={st.step_id} style={{ marginBottom: '3px' }}>
                          <strong>{st.title}:</strong> {st.description}
                        </li>
                      ))}
                    </ol>
                  </div>
                )}

                {activePlan.risks.length > 0 && (
                  <div style={{ fontSize: '11px', color: 'var(--warning)' }}>
                    <strong>Risks / Review Notes:</strong> {activePlan.risks.join(' · ')}
                  </div>
                )}

                {activePlan.rejection_reason && (
                  <div style={{ color: 'var(--danger)', fontSize: '11px' }}>
                    <strong>Rejection reason:</strong> {activePlan.rejection_reason}
                  </div>
                )}

                {activePlan.orchestration_info?.clarification_warnings &&
                  activePlan.orchestration_info.clarification_warnings.length > 0 && (
                    <div style={{ color: 'var(--warn, #fbbf24)', fontSize: '11px' }}>
                      {activePlan.orchestration_info.clarification_warnings.map((w, i) => (
                        <div key={i}>• {w}</div>
                      ))}
                    </div>
                  )}

                {activePlan.changes.map((chg) => {
                  const checked = selectedChangeIds.has(chg.change_id);
                  return (
                    <div
                      key={chg.change_id}
                      style={{
                        border: '1px solid var(--border-subtle)',
                        borderRadius: '6px',
                        padding: '8px',
                        background: 'var(--bg-canvas)',
                      }}
                    >
                      <label style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', cursor: 'pointer' }}>
                        <span style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                          <input
                            type="checkbox"
                            checked={checked}
                            disabled={!activePlan.can_apply}
                            onChange={(ev) => {
                              setSelectedChangeIds((prev) => {
                                const next = new Set(prev);
                                if (ev.target.checked) next.add(chg.change_id);
                                else next.delete(chg.change_id);
                                return next;
                              });
                            }}
                          />
                          <code>{chg.action.toUpperCase()}</code>
                          <strong>{chg.path}</strong>
                        </span>
                        <span className={chg.validation_passed ? 'ws-badge ws-badge-ok' : 'ws-badge ws-badge-err'}>
                          +{chg.added_lines}/-{chg.removed_lines} · {chg.validation_passed ? 'valid' : 'invalid'}
                        </span>
                      </label>
                      <pre
                        style={{
                          margin: '6px 0 0',
                          padding: '6px',
                          background: 'var(--bg-input)',
                          borderRadius: '4px',
                          overflowX: 'auto',
                          maxHeight: '140px',
                          fontSize: '11px',
                          color: 'var(--text-secondary)',
                        }}
                      >
                        {chg.diff_preview}
                      </pre>
                    </div>
                  );
                })}
              </div>
            )}

            {plans.length > 1 && (
              <div style={{ fontSize: '11px', color: 'var(--text-secondary)' }}>
                <strong>Recent Plans:</strong>{' '}
                {plans.slice(0, 5).map((p) => (
                  <button
                    key={p.plan_id}
                    type="button"
                    className="ws-btn"
                    style={{ marginLeft: '6px', padding: '2px 8px' }}
                    onClick={() => {
                      setActivePlan(p);
                      setSelectedChangeIds(new Set(p.changes.map((c) => c.change_id)));
                    }}
                  >
                    {p.plan_id} ({p.plan_status})
                  </button>
                ))}
              </div>
            )}

            {confirmRollbackPlanId && (
              <div
                role="dialog"
                aria-modal="true"
                aria-label="Confirm Plan Rollback"
                style={{
                  padding: '10px',
                  borderRadius: '6px',
                  border: '1px solid rgba(248, 113, 113, 0.6)',
                  background: 'rgba(248, 113, 113, 0.1)',
                  fontSize: '12px',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: '8px',
                }}
              >
                <span>Confirm rollback of {confirmRollbackPlanId}? Fails safely if newer edits exist.</span>
                <div style={{ display: 'flex', gap: '6px' }}>
                  <button type="button" className="ws-btn" onClick={() => setConfirmRollbackPlanId(null)}>
                    Cancel
                  </button>
                  <button
                    type="button"
                    className="ws-btn ws-btn-danger"
                    onClick={() => {
                      void handleConfirmRollback();
                    }}
                  >
                    Confirm Rollback
                  </button>
                </div>
              </div>
            )}
          </>
        ) : activeTab === 'validate' ? (
          <>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span className="ws-badge">
                <ShieldCheck size={12} aria-hidden="true" style={{ marginRight: '4px' }} />
                Zero-Execution Static Checks
              </span>
              <button
                type="button"
                className="ws-btn ws-btn-primary"
                disabled={Boolean(busyOp)}
                onClick={() => {
                  void handleValidate();
                }}
              >
                <PlayCircle size={12} aria-hidden="true" />
                Run Validation
              </button>
            </div>

            {validation && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', fontSize: '12px' }}>
                <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                  <span
                    className={
                      validation.overall_status === 'passed'
                        ? 'ws-badge ws-badge-ok'
                        : validation.overall_status === 'failed'
                          ? 'ws-badge ws-badge-err'
                          : 'ws-badge ws-badge-warn'
                    }
                    data-testid="validation-status-badge"
                  >
                    {validation.overall_status}
                  </span>
                  <span className="ws-badge">execution_performed: false</span>
                </div>
                <div style={{ color: 'var(--text-secondary)' }}>{validation.execution_boundary_note}</div>
                {validation.discovered_commands.length > 0 && (
                  <div style={{ color: 'var(--text-secondary)' }}>
                    <strong>Discovered commands (not auto-executed):</strong>{' '}
                    <code>{validation.discovered_commands.join(' ; ')}</code>
                  </div>
                )}
                <ul style={{ margin: 0, paddingLeft: '18px', color: 'var(--text-secondary)' }}>
                  {validation.checks.map((chk) => (
                    <li key={chk.check_id} style={{ marginBottom: '4px' }}>
                      <code>[{chk.status}]</code> <strong>{chk.name}:</strong>{' '}
                      {chk.path && (
                        <button
                          type="button"
                          className="ws-btn ws-btn-ghost"
                          style={{ padding: '0 2px', fontWeight: 600 }}
                          onClick={() => onOpenFile?.(chk.path as string)}
                        >
                          {chk.path}
                        </button>
                      )}{' '}
                      {chk.details}
                      {(chk.status === 'failed' || chk.status === 'warning') && (
                        <>
                          {' '}
                          <button
                            type="button"
                            className="ws-btn ws-btn-ghost"
                            style={{ padding: '0 4px', fontSize: '11px' }}
                            onClick={() => jumpToDiagnoseWith(chk.details, chk.path)}
                          >
                            [Diagnose]
                          </button>
                          <button
                            type="button"
                            className="ws-btn ws-btn-ghost"
                            style={{ padding: '0 4px', fontSize: '11px' }}
                            onClick={() =>
                              jumpToPlanWith(
                                `Resolve validation ${chk.status}: ${chk.details}`,
                                chk.path ? [chk.path] : []
                              )
                            }
                          >
                            [Fix Plan]
                          </button>
                        </>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </>
        ) : (
          <>
            <form
              onSubmit={(e) => {
                void handleDiagnose(e);
              }}
              style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}
            >
              <input
                type="text"
                className="ws-input"
                aria-label="Optional affected file path"
                placeholder="Optional affected path (e.g. index.html or src/App.tsx)..."
                value={affectedPathInput}
                onChange={(e) => setAffectedPathInput(e.target.value)}
              />
              <textarea
                className="ws-textarea-sm"
                rows={3}
                aria-label="Error message or diagnostic log"
                placeholder="Paste validation, syntax, or build error text..."
                value={errorTextInput}
                onChange={(e) => setErrorTextInput(e.target.value)}
              />
              <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                <button
                  type="submit"
                  className="ws-btn ws-btn-primary"
                  disabled={Boolean(busyOp)}
                >
                  <AlertCircle size={12} aria-hidden="true" />
                  Diagnose Error
                </button>
              </div>
            </form>

            {diagnosis && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', fontSize: '12px' }}>
                <OrchestrationBadges
                  info={diagnosis.orchestration_info}
                  tokensOut={diagnosis.provider_metadata.output_tokens_actual}
                  retries={diagnosis.provider_metadata.retry_count}
                />

                <div>
                  <strong>Confirmed Static Errors ({diagnosis.confirmed_errors.length}):</strong>
                  {diagnosis.confirmed_errors.length === 0 ? (
                    <div style={{ color: 'var(--text-muted)', marginTop: '4px' }}>No confirmed static errors matched this target.</div>
                  ) : (
                    <ul style={{ margin: '4px 0 0', paddingLeft: '18px', color: 'var(--danger)' }}>
                      {diagnosis.confirmed_errors.map((ce, i) => (
                        <li key={i} style={{ marginBottom: '4px' }}>
                          <strong>{ce.title}:</strong> {ce.explanation}
                          {ce.affected_path && (
                            <button
                              type="button"
                              className="ws-btn ws-btn-ghost"
                              style={{ padding: '0 4px', fontSize: '11px' }}
                              onClick={() => onOpenFile?.(ce.affected_path as string, ce.line_hint)}
                            >
                              [{ce.affected_path}{ce.line_hint ? `:${ce.line_hint}` : ''}]
                            </button>
                          )}
                          {ce.recommended_actions.length > 0 && (
                            <div style={{ color: 'var(--text-secondary)', fontSize: '11px' }}>
                              Next: {ce.recommended_actions.join(' ')}
                            </div>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <strong>AI Hypotheses ({diagnosis.ai_hypotheses.length}):</strong>
                    <button
                      type="button"
                      className="ws-btn"
                      style={{ padding: '2px 8px', fontSize: '11px' }}
                      onClick={() => {
                        const target =
                          diagnosis.confirmed_errors[0]?.affected_path ??
                          diagnosis.ai_hypotheses[0]?.affected_path ??
                          affectedPathInput.trim();
                        const summary =
                          diagnosis.confirmed_errors[0]?.explanation ??
                          diagnosis.ai_hypotheses[0]?.recommended_actions[0] ??
                          diagnosis.redacted_error_summary;
                        jumpToPlanWith(`Fix diagnosed issue: ${summary}`, target ? [target] : []);
                      }}
                    >
                      Generate Fix Plan
                    </button>
                  </div>
                  <ul style={{ margin: '4px 0 0', paddingLeft: '18px', color: 'var(--text-secondary)' }}>
                    {diagnosis.ai_hypotheses.map((hyp, i) => (
                      <li key={i} style={{ marginBottom: '4px' }}>
                        <span className="ws-badge ws-badge-warn" style={{ marginRight: '6px' }}>
                          {hyp.classification} · {hyp.confidence}
                        </span>
                        <strong>{hyp.title}:</strong> {hyp.explanation}
                        {hyp.recommended_actions.length > 0 && (
                          <div style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                            Action: {hyp.recommended_actions.join(' ')}
                          </div>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>

                {diagnosis.safety_notes.length > 0 && (
                  <div style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                    {diagnosis.safety_notes.join(' · ')}
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
};
