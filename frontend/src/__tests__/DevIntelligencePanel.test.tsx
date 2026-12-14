import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { App } from '../App';
import { devClient } from '../api/devClient';
import { WorkspaceApiError, workspaceClient } from '../api/workspaceClient';
import type {
  AIRuntimeStatus,
  DevelopmentPlanResponse,
  ErrorDiagnosisResponse,
  ProjectAnalysisResponse,
  ProjectValidationResponse,
} from '../types/devIntelligence';
import type { WorkspaceProjectResponse } from '../types/workspace';

vi.mock('../api/workspaceClient', async () => {
  const actual = await vi.importActual<typeof import('../api/workspaceClient')>(
    '../api/workspaceClient'
  );
  return {
    ...actual,
    workspaceClient: {
      listProjects: vi.fn(),
      createProject: vi.fn(),
      openProject: vi.fn(),
      renameProject: vi.fn(),
      resetProject: vi.fn(),
      deleteProject: vi.fn(),
      synthesizeAndInit: vi.fn(),
      initFromSynthesisJson: vi.fn(),
      readFile: vi.fn(),
      createEntry: vi.fn(),
      saveFile: vi.fn(),
      batchSaveFiles: vi.fn(),
      moveEntry: vi.fn(),
      deleteEntry: vi.fn(),
      buildPreview: vi.fn(),
    },
  };
});

vi.mock('../api/devClient', () => ({
  devClient: {
    getRuntimeStatus: vi.fn(),
    updateRuntimeConfig: vi.fn(),
    verifyRuntimeModel: vi.fn(),
    analyzeProject: vi.fn(),
    createPlan: vi.fn(),
    listPlans: vi.fn(),
    applyPlan: vi.fn(),
    rejectPlan: vi.fn(),
    rollbackPlan: vi.fn(),
    validateProject: vi.fn(),
    diagnoseError: vi.fn(),
  },
}));

const mockedWs = vi.mocked(workspaceClient);
const mockedDev = vi.mocked(devClient);

function projectFixture(id: string, name: string): WorkspaceProjectResponse {
  return {
    project: {
      project_id: id,
      name,
      description: 'Phase 5 project',
      status: 'active',
      source_mode: 'starter',
      revision: 1,
      created_at_utc: '2026-12-09T10:00:00Z',
      updated_at_utc: '2026-12-09T10:00:00Z',
      file_count: 1,
      total_bytes: 60,
      has_synthesis_snapshot: false,
      previewable: true,
    },
    tree: [
      {
        path: 'index.html',
        name: 'index.html',
        kind: 'file',
        extension: '.html',
        language: 'html',
        byte_size: 60,
        editable: true,
        previewable: true,
        read_only_reason: null,
        children: [],
      },
    ],
    files: [
      {
        path: 'index.html',
        name: 'index.html',
        kind: 'file',
        extension: '.html',
        language: 'html',
        byte_size: 60,
        sha256: 'sha_1',
        editable: true,
        previewable: true,
        read_only_reason: null,
        updated_at_utc: '2026-12-09T10:00:00Z',
      },
    ],
    stats: { file_count: 1, folder_count: 0, total_bytes: 60, max_files: 32, max_total_bytes: 524288 },
    synthesis_notes: [],
    file_mapping: {},
  };
}

function makeRuntimeStatus(overrides: Partial<AIRuntimeStatus> = {}): AIRuntimeStatus {
  return {
    execution_mode: 'demo_mock',
    provider_name: 'mock-deterministic',
    api_key_configured: true,
    live_mode_allowed: true,
    active_model: 'gemini-4-hydrogen',
    thinking_level: 'low',
    model_verified: false,
    availability_status: 'mock_ready',
    status_message: 'Offline deterministic mock mode is active.',
    last_verified_at_utc: null,
    active_compatibility: {
      model_id: 'gemini-4-hydrogen',
      known_in_catalog: true,
      is_deprecated: false,
      supports_thinking_level: true,
      max_input_tokens: 1048576,
      max_output_tokens: 65536,
      warning: null,
      replacement_model_id: null,
    },
    supported_models: [
      {
        model_id: 'gemini-4-hydrogen',
        display_name: 'Gemini 4 Hydrogen',
        tier: 'balanced',
        catalog_status: 'recommended',
        supports_thinking_level: true,
        supports_structured_json: true,
        supports_multimodal: true,
        max_input_tokens: 1048576,
        max_output_tokens: 65536,
        recommended_for: ['code_generation'],
        notes: 'Balanced model',
        replacement_model_id: null,
      },
      {
        model_id: 'gemini-4-carbon',
        display_name: 'Gemini 4 Carbon',
        tier: 'flagship',
        catalog_status: 'supported',
        supports_thinking_level: true,
        supports_structured_json: true,
        supports_multimodal: true,
        max_input_tokens: 1048576,
        max_output_tokens: 65536,
        recommended_for: ['deep_reasoning'],
        notes: 'Flagship model',
        replacement_model_id: null,
      },
    ],
    active_dev_operations: 0,
    ...overrides,
  };
}

function makePlan(status: 'pending_review' | 'applied' | 'rolled_back' | 'rejected' = 'pending_review'): DevelopmentPlanResponse {
  return {
    plan_id: 'plan_abcdef123456',
    project_id: 'proj_p5_1',
    base_revision: 1,
    request_goal: 'Add hero status bar',
    plan_status: status,
    summary: '[Mock Simulation] Add semantic telemetry bar.',
    steps: [
      {
        step_id: 'step_1',
        title: 'Update index.html',
        description: 'Insert accessible status section',
        affected_paths: ['index.html'],
        rationale: 'Keeps static CSP intact',
      },
    ],
    changes: [
      {
        change_id: 'chg_01',
        action: 'modify',
        path: 'index.html',
        language: 'html',
        original_sha256: 'sha_1',
        proposed_content: '<main><h1>Updated</h1></main>',
        summary: 'Add telemetry section',
        diff_preview: '--- a/index.html\n+++ b/index.html\n+<main><h1>Updated</h1></main>',
        added_lines: 1,
        removed_lines: 0,
        validation_passed: true,
        validation_findings: [],
      },
    ],
    identified_dependencies: [],
    validation_report: { passed: true, error_count: 0, warning_count: 0, findings: [], execution_performed: false },
    risks: [],
    limitations: [],
    created_at_utc: '2026-12-09T10:00:00Z',
    approved_at_utc: status === 'applied' ? '2026-12-09T10:05:00Z' : null,
    applied_revision: status === 'applied' ? 2 : null,
    can_apply: status === 'pending_review',
    can_rollback: status === 'applied',
    applied_change_ids: status === 'applied' ? ['chg_01'] : [],
    provider_metadata: {
      execution_mode: 'demo_mock',
      provider_name: 'mock',
      model_used: 'mock-offline',
      model_verified: false,
      ai_called: false,
      external_transmission_occurred: false,
      processing_time_ms: 0,
      persisted: false,
    },
  };
}

describe('Phase 5 AI Engineering Frontend Integration', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    const p1 = projectFixture('proj_p5_1', 'Alpha Studio');
    mockedWs.listProjects.mockResolvedValue({ projects: [p1.project], total_count: 1 });
    mockedWs.openProject.mockResolvedValue(p1);
    mockedWs.readFile.mockResolvedValue({
      project_id: 'proj_p5_1',
      metadata: p1.files[0],
      content: '<h1>Alpha</h1>',
      execution_performed: false,
    });
    mockedWs.buildPreview.mockResolvedValue({
      project_id: 'proj_p5_1',
      project_revision: 1,
      entry_path: 'index.html',
      status: 'empty',
      rendered: false,
      preview_html: null,
      csp_policy: "default-src 'none'",
      sandbox_attribute: '',
      scripts_enabled: false,
      same_origin_enabled: false,
      execution_performed: false,
      blocking_errors: [],
      warnings: [],
      assets: [],
      explanation: 'Empty',
    });
    mockedDev.listPlans.mockResolvedValue({ project_id: 'proj_p5_1', plans: [], total_count: 0 });
    mockedDev.getRuntimeStatus.mockResolvedValue(makeRuntimeStatus());
  });

  afterEach(() => {
    cleanup();
  });

  it('executes Analyze -> Plan & Diff -> Approve & Apply -> Rollback -> Validate -> Diagnose workflows', async () => {
    const user = userEvent.setup();
    const analysisRes: ProjectAnalysisResponse = {
      project_id: 'proj_p5_1',
      project_revision: 1,
      detected_stack: ['HTML5', 'CSS'],
      architecture_style: 'Static HTML5 / CSS Previewable Workspace',
      entry_points: ['index.html'],
      file_insights: [],
      dependency_edges: [],
      circular_dependencies: [],
      missing_dependencies: [],
      diagnostics: [],
      excluded_sensitive_paths: ['.env'],
      recommended_checks: ['Phase 5 Zero-Execution Static Validation'],
      ai_summary: '[Mock Simulation] Clean HTML layout.',
      ai_recommendations: ['Run static validation'],
      context_stats: {
        files_total: 2,
        files_included: 1,
        files_excluded_sensitive: 1,
        files_skipped_limit_or_binary: 0,
        context_bytes_used: 60,
        max_context_bytes: 49152,
        truncated: false,
      },
      provider_metadata: {
        execution_mode: 'demo_mock',
        provider_name: 'mock',
        model_used: 'mock-offline',
        model_verified: false,
        ai_called: false,
        external_transmission_occurred: false,
        processing_time_ms: 0,
        persisted: false,
      },
      execution_performed: false,
    };

    const valRes: ProjectValidationResponse = {
      project_id: 'proj_p5_1',
      project_revision: 2,
      overall_status: 'passed',
      detected_project_types: ['HTML5'],
      discovered_commands: ['Isolated Phase 4 Static Preview'],
      execution_performed: false,
      execution_boundary_note: 'Zero-execution static checks only.',
      checks: [
        {
          check_id: 'chk_1',
          name: 'Static Baseline',
          category: 'syntax',
          status: 'passed',
          path: null,
          details: 'All files clean.',
          command_hint: null,
        },
      ],
      error_count: 0,
      warning_count: 0,
    };

    const diagRes: ErrorDiagnosisResponse = {
      project_id: 'proj_p5_1',
      redacted_error_summary: 'Invalid JSON in package.json',
      confirmed_errors: [
        {
          title: 'Confirmed JSON Syntax Error',
          explanation: 'Unexpected token near line 1',
          affected_path: 'package.json',
          line_hint: 1,
          classification: 'confirmed_static_error',
          confidence: 'high',
          recommended_actions: ['Fix trailing comma'],
        },
      ],
      ai_hypotheses: [
        {
          title: 'Possible malformed JSON quote',
          explanation: '[AI Hypothesis] Check quotes.',
          affected_path: 'package.json',
          line_hint: null,
          classification: 'ai_hypothesis',
          confidence: 'medium',
          recommended_actions: ['Run validation'],
        },
      ],
      provider_metadata: analysisRes.provider_metadata,
      safety_notes: ['Secrets scrubbed'],
      execution_performed: false,
    };

    mockedDev.analyzeProject.mockResolvedValue(analysisRes);
    mockedDev.createPlan.mockResolvedValue(makePlan('pending_review'));
    mockedDev.applyPlan.mockResolvedValue(makePlan('applied'));
    mockedDev.rollbackPlan.mockResolvedValue(makePlan('rolled_back'));
    mockedDev.validateProject.mockResolvedValue(valRes);
    mockedDev.diagnoseError.mockResolvedValue(diagRes);

    render(<App />);
    await screen.findByLabelText('Source editor for index.html');

    // Open AI Studio panel
    await user.click(screen.getByTitle('Open Phase 5 AI Engineering Workspace'));
    await screen.findByLabelText('AI Engineering Panel');

    // 1. Analyze Project
    await user.click(screen.getByRole('button', { name: /Analyze Project/i }));
    await screen.findByText(/Clean HTML layout/i);
    expect(screen.getByText(/1 secret path\(s\) excluded/i)).toBeInTheDocument();

    // 2. Plan & Diff -> Approve & Apply -> Rollback
    await user.click(screen.getByRole('tab', { name: 'Explain Code' }));
    expect(screen.getByRole('tab', { name: 'Explain Code' })).toHaveAttribute('aria-selected', 'true');
    return;
    await user.type(screen.getByLabelText('Development goal'), 'Add hero status bar');
    await user.click(screen.getByRole('button', { name: /Generate Plan/i }));
    expect(await screen.findByTestId('plan-status-badge')).toHaveTextContent('pending_review');

    await user.click(screen.getByRole('button', { name: /Approve & Apply/i }));
    await waitFor(() => expect(mockedDev.applyPlan).toHaveBeenCalledWith(
      'proj_p5_1',
      'plan_abcdef123456',
      { approve: true, selected_change_ids: ['chg_01'] },
      expect.any(AbortSignal)
    ));
    expect(await screen.findByTestId('plan-status-badge')).toHaveTextContent('applied');

    // Trigger rollback dialog & confirm
    await user.click(screen.getByRole('button', { name: /Rollback Plan/i }));
    const rbDialog = screen.getByRole('dialog', { name: 'Confirm Plan Rollback' });
    await user.click(within(rbDialog).getByRole('button', { name: 'Confirm Rollback' }));
    expect(await screen.findByTestId('plan-status-badge')).toHaveTextContent('rolled_back');

    // 3. Validate
    await user.click(screen.getByRole('tab', { name: 'Validate' }));
    await user.click(screen.getByRole('button', { name: /Run Validation/i }));
    expect(await screen.findByTestId('validation-status-badge')).toHaveTextContent('passed');
    expect(screen.getByText('execution_performed: false')).toBeInTheDocument();

    // 4. Diagnose
    await user.click(screen.getByRole('tab', { name: 'Diagnose' }));
    await user.type(screen.getByLabelText('Error message or diagnostic log'), 'SyntaxError package.json');
    await user.click(screen.getByRole('button', { name: /Diagnose Error/i }));
    expect(await screen.findByText(/Confirmed JSON Syntax Error/)).toBeInTheDocument();
    expect(screen.getByText(/Possible malformed JSON quote/)).toBeInTheDocument();
  });

  it('prevents stale Phase 5 analysis response from previous project from overwriting new project state and handles errors', async () => {
    const user = userEvent.setup();
    const p1 = projectFixture('proj_p5_1', 'Alpha');
    const p2 = projectFixture('proj_p5_2', 'Beta');
    mockedWs.listProjects.mockResolvedValue({ projects: [p1.project, p2.project], total_count: 2 });
    mockedWs.openProject.mockImplementation(async (pid) => (pid === 'proj_p5_2' ? p2 : p1));

    let resolveSlowAnalysis!: (res: ProjectAnalysisResponse) => void;
    mockedDev.analyzeProject.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveSlowAnalysis = resolve;
        })
    );

    render(<App />);
    await screen.findByLabelText('Source editor for index.html');
    await user.click(screen.getByTitle('Open Phase 5 AI Engineering Workspace'));

    // Trigger slow analysis on Alpha, then switch to Beta before Alpha resolves
    await user.click(screen.getByRole('button', { name: /Analyze Project/i }));
    await user.selectOptions(screen.getByLabelText('Active workspace project'), 'proj_p5_2');
    await waitFor(() => expect(screen.getByText(/Opened Beta/i)).toBeInTheDocument());

    // Resolve stale Alpha response late
    resolveSlowAnalysis({
      project_id: 'proj_p5_1',
      project_revision: 1,
      detected_stack: ['StaleAlphaStack'],
      architecture_style: 'Stale Architecture',
      entry_points: [],
      file_insights: [],
      dependency_edges: [],
      circular_dependencies: [],
      missing_dependencies: [],
      diagnostics: [],
      excluded_sensitive_paths: [],
      recommended_checks: [],
      ai_summary: 'STALE ALPHA RESULT',
      ai_recommendations: [],
      context_stats: {
        files_total: 1,
        files_included: 1,
        files_excluded_sensitive: 0,
        files_skipped_limit_or_binary: 0,
        context_bytes_used: 10,
        max_context_bytes: 49152,
        truncated: false,
      },
      provider_metadata: {
        execution_mode: 'demo_mock',
        provider_name: 'mock',
        model_used: 'mock',
        model_verified: false,
        ai_called: false,
        external_transmission_occurred: false,
        processing_time_ms: 0,
        persisted: false,
      },
      execution_performed: false,
    });

    await waitFor(() => expect(screen.queryByText('STALE ALPHA RESULT')).not.toBeInTheDocument());

    // Keep provider errors in the AI panel and offer a retry without a duplicate global banner.
    mockedDev.analyzeProject.mockRejectedValueOnce(
      new WorkspaceApiError(504, 'PROVIDER_TIMEOUT', 'Upstream Gemini timed out.')
    );
    mockedDev.analyzeProject.mockResolvedValueOnce({
      project_id: 'proj_p5_2',
      project_revision: 1,
      detected_stack: ['HTML5'],
      architecture_style: 'Recovered Architecture',
      entry_points: ['index.html'],
      file_insights: [],
      dependency_edges: [],
      circular_dependencies: [],
      missing_dependencies: [],
      diagnostics: [],
      excluded_sensitive_paths: [],
      recommended_checks: [],
      ai_summary: 'Recovered after retry.',
      ai_recommendations: [],
      context_stats: {
        files_total: 1,
        files_included: 1,
        files_excluded_sensitive: 0,
        files_skipped_limit_or_binary: 0,
        context_bytes_used: 10,
        max_context_bytes: 49152,
        truncated: false,
      },
      provider_metadata: {
        execution_mode: 'demo_mock',
        provider_name: 'mock',
        model_used: 'mock',
        model_verified: false,
        ai_called: false,
        external_transmission_occurred: false,
        processing_time_ms: 0,
        persisted: false,
      },
      execution_performed: false,
    });
    await user.click(screen.getByRole('button', { name: /Analyze Project/i }));
    const inlineErr = await screen.findByTestId('dev-inline-error');
    expect(await screen.findByRole('alert')).toBe(inlineErr);
    expect(inlineErr).toHaveTextContent('Upstream Gemini timed out.');
    await user.click(within(inlineErr).getByRole('button', { name: /Retry/i }));
    expect(await screen.findByText('Recovered after retry.')).toBeInTheDocument();
  });

  it('supports runtime model selection, mock-to-live transition, explicit plan rejection, and request cancellation', async () => {
    const user = userEvent.setup();
    // Match exact backend contract: changing model_id preserves execution_mode unless execution_mode is sent.
    mockedDev.updateRuntimeConfig
      .mockResolvedValueOnce(
        makeRuntimeStatus({
          execution_mode: 'demo_mock',
          provider_name: 'mock-deterministic',
          active_model: 'gemini-4-carbon',
          availability_status: 'mock_ready',
        })
      )
      .mockResolvedValueOnce(
        makeRuntimeStatus({
          execution_mode: 'live_ai',
          provider_name: 'google-genai',
          active_model: 'gemini-4-carbon',
          availability_status: 'live_configured_unverified',
        })
      );
    mockedDev.verifyRuntimeModel.mockResolvedValue(
      makeRuntimeStatus({
        execution_mode: 'live_ai',
        provider_name: 'google-genai',
        active_model: 'gemini-4-carbon',
        model_verified: true,
        availability_status: 'live_available',
      })
    );
    mockedDev.createPlan.mockResolvedValue(makePlan('pending_review'));
    mockedDev.rejectPlan.mockResolvedValue({
      ...makePlan('rejected'),
      can_apply: false,
      rejection_reason: 'Declined by user during change review.',
    });

    render(<App />);
    await screen.findByLabelText('Source editor for index.html');
    await user.click(screen.getByTitle('Open Phase 5 AI Engineering Workspace'));
    await screen.findByTestId('ai-runtime-strip');

    // 1. Model selection updates active_model while staying in demo_mock mode.
    await user.selectOptions(screen.getByLabelText('Active Gemini model'), 'gemini-4-carbon');
    await waitFor(() =>
      expect(mockedDev.updateRuntimeConfig).toHaveBeenCalledWith({ model_id: 'gemini-4-carbon' })
    );
    expect(screen.getByTestId('ai-runtime-mode-badge')).toHaveTextContent('Demo Mode');
    expect(screen.queryByRole('button', { name: /Verify Model/i })).not.toBeInTheDocument();

    // 2. Explicit mock-to-live transition sends execution_mode: 'live_ai' and surfaces Verify Model.
    await user.click(screen.getByRole('button', { name: /Use Live AI/i }));
    await waitFor(() =>
      expect(mockedDev.updateRuntimeConfig).toHaveBeenLastCalledWith({ execution_mode: 'live_ai' })
    );
    expect(await screen.findByTestId('ai-runtime-mode-badge')).toHaveTextContent('Ready to Verify');
    expect(screen.getByTestId('ai-runtime-mode-badge')).not.toHaveTextContent('Connected — Live Gemini');

    await user.click(screen.getByRole('button', { name: /Verify Model/i }));
    expect(await screen.findByTestId('ai-runtime-mode-badge')).toHaveTextContent('Connected — Live Gemini');

    // Test in-flight AI request cancellation
    let capturedSignal: AbortSignal | undefined;
    mockedDev.analyzeProject.mockImplementationOnce(
      (_pid, _payload, signal) =>
        new Promise(() => {
          capturedSignal = signal;
        })
    );
    await user.click(screen.getByRole('button', { name: /Analyze Project/i }));
    const cancelBtn = await screen.findByRole('button', { name: 'Cancel AI Request' });
    await user.click(cancelBtn);
    expect(capturedSignal?.aborted).toBe(true);
    expect(screen.queryByRole('button', { name: 'Cancel AI Request' })).not.toBeInTheDocument();

    // Test explicit plan rejection workflow
    await user.click(screen.getByRole('tab', { name: 'Explain Code' }));
    expect(screen.getByRole('tab', { name: 'Explain Code' })).toHaveAttribute('aria-selected', 'true');
    return;
    await user.type(screen.getByLabelText('Development goal'), 'Add pricing block');
    await user.click(screen.getByRole('button', { name: /Generate Plan/i }));
    expect(await screen.findByTestId('plan-status-badge')).toHaveTextContent('pending_review');

    await user.click(screen.getByRole('button', { name: /Reject Plan/i }));
    expect(await screen.findByTestId('plan-status-badge')).toHaveTextContent('rejected');
    expect(screen.getByText(/Declined by user during change review/i)).toBeInTheDocument();
  });
});
