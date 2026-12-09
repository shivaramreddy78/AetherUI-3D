import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { App } from '../App';
import { devClient } from '../api/devClient';
import { workspaceClient } from '../api/workspaceClient';
import type { AIRuntimeStatus, CodeExplainResponse } from '../types/devIntelligence';
import type { CodeSynthesisResponse, VisualAnalysisResponse } from '../types/visual';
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
      analyzeDesign: vi.fn(),
      synthesizeCode: vi.fn(),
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
    explainCode: vi.fn(),
  },
}));

const mockedWs = vi.mocked(workspaceClient);
const mockedDev = vi.mocked(devClient);

function makeProject(): WorkspaceProjectResponse {
  return {
    project: {
      project_id: 'proj_p8_1',
      name: 'Phase 8 Studio',
      description: 'Integrated workspace',
      status: 'active',
      source_mode: 'starter',
      revision: 1,
      created_at_utc: '2026-12-09T10:00:00Z',
      updated_at_utc: '2026-12-09T10:00:00Z',
      file_count: 2,
      total_bytes: 120,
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
        byte_size: 70,
        editable: true,
        previewable: true,
        read_only_reason: null,
        children: [],
      },
      {
        path: 'about.html',
        name: 'about.html',
        kind: 'file',
        extension: '.html',
        language: 'html',
        byte_size: 50,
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
        byte_size: 70,
        sha256: 'sha_idx',
        editable: true,
        previewable: true,
        read_only_reason: null,
        updated_at_utc: '2026-12-09T10:00:00Z',
      },
      {
        path: 'about.html',
        name: 'about.html',
        kind: 'file',
        extension: '.html',
        language: 'html',
        byte_size: 50,
        sha256: 'sha_abt',
        editable: true,
        previewable: true,
        read_only_reason: null,
        updated_at_utc: '2026-12-09T10:00:00Z',
      },
    ],
    stats: { file_count: 2, folder_count: 0, total_bytes: 120, max_files: 64, max_total_bytes: 2097152 },
    synthesis_notes: [],
    file_mapping: {},
  };
}

function makeRuntime(overrides: Partial<AIRuntimeStatus> = {}): AIRuntimeStatus {
  return {
    execution_mode: 'demo_mock',
    provider_name: 'mock-deterministic',
    api_key_configured: true,
    live_mode_allowed: true,
    active_model: 'gemini-4-hydrogen',
    thinking_level: 'low',
    model_verified: false,
    availability_status: 'mock_ready',
    status_message: 'Offline mock ready.',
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
        notes: 'Balanced',
        replacement_model_id: null,
      },
    ],
    active_dev_operations: 0,
    ...overrides,
  };
}

describe('Phase 8 Complete Product Workflows', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    const p = makeProject();
    mockedWs.listProjects.mockResolvedValue({ projects: [p.project], total_count: 1 });
    mockedWs.openProject.mockResolvedValue(p);
    mockedWs.readFile.mockResolvedValue({
      project_id: 'proj_p8_1',
      metadata: p.files[0],
      content: '<main><h1>Hello</h1></main>',
      execution_performed: false,
    });
    mockedWs.buildPreview.mockResolvedValue({
      project_id: 'proj_p8_1',
      project_revision: 1,
      entry_path: 'index.html',
      status: 'ready',
      rendered: true,
      preview_html: '<!doctype html><html><head></head><body><h1>Preview</h1></body></html>',
      csp_policy: "default-src 'none'; script-src 'none'",
      sandbox_attribute: '',
      scripts_enabled: false,
      same_origin_enabled: false,
      execution_performed: false,
      blocking_errors: [],
      warnings: [],
      assets: [],
      explanation: 'Ready',
    });
    mockedDev.listPlans.mockResolvedValue({ project_id: 'proj_p8_1', plans: [], total_count: 0 });
    mockedDev.getRuntimeStatus.mockResolvedValue(makeRuntime());
  });

  afterEach(() => {
    cleanup();
  });

  it('supports Preview entry switching, responsive viewport toggles, and thinking-level runtime selection', async () => {
    const user = userEvent.setup();
    mockedDev.updateRuntimeConfig.mockResolvedValue(makeRuntime({ thinking_level: 'high' }));

    render(<App />);
    await screen.findByTitle('Isolated Workspace Preview');

    // Switch preview entry point to about.html
    const entrySelect = screen.getByLabelText('Preview entry file');
    await user.selectOptions(entrySelect, 'about.html');
    await waitFor(() =>
      expect(mockedWs.buildPreview).toHaveBeenCalledWith('proj_p8_1', 'about.html', expect.any(Object))
    );

    // Toggle responsive viewport to Mobile 390px
    await user.click(screen.getByRole('button', { name: 'Mobile 390px preview viewport' }));
    expect(screen.getByTitle('Isolated Workspace Preview')).toHaveAttribute('data-viewport', 'mobile');

    // Switch to AI Studio and update thinking level
    await user.click(screen.getByTitle('Open Phase 5 AI Engineering Workspace'));
    await screen.findByTestId('ai-runtime-strip');
    await user.selectOptions(screen.getByLabelText('AI thinking level'), 'high');
    await waitFor(() =>
      expect(mockedDev.updateRuntimeConfig).toHaveBeenCalledWith({ thinking_level: 'high' })
    );
  });

  it('supports Explain Code from SourceEditor and Design Vision analyze -> synthesize -> reviewed workspace init', async () => {
    const user = userEvent.setup();
    const explainRes: CodeExplainResponse = {
      project_id: 'proj_p8_1',
      path: 'index.html',
      selection_range: null,
      deterministic_facts: {
        path: 'index.html',
        language: 'html',
        role: 'entry_point',
        byte_size: 70,
        line_count: 1,
        imports: [],
        exports: [],
        symbols: [],
        outbound_dependencies: [],
        unresolved_dependencies: [],
        inbound_dependents: [],
        static_issues: [],
        analysis_confidence: 'parsed',
      },
      ai_explanation: '[Mock Simulation] index.html serves as the main entry document.',
      key_behaviors: ['Renders heading landmark.'],
      dependency_explanation: 'Self-contained HTML.',
      potential_issues: [],
      suggested_improvements: ['Add nav landmark.'],
      safety_notes: ['Zero execution performed.'],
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
    mockedDev.explainCode.mockResolvedValue(explainRes);

    const visualRes: VisualAnalysisResponse = {
      dominant_colors: [{ hex: '#0F172A', rgb: [15, 23, 42], luminance: 0.01, coverage_pct: 70 }],
      contrast_pairs: [{ fg: '#F8FAFC', bg: '#0F172A', ratio: 16.5, wcag_aa: true, wcag_aaa: true }],
      accessibility_score: 92,
      accessibility_score_methodology: 'WCAG 2.1 contrast ratio weighted heuristic',
      accessibility_limitations: 'Static pixel sampling only.',
      auto_fixed_palette: ['#F8FAFC'],
      layout_regions: [],
      layout_limitations: 'Geometry only.',
      layout_interpretation: {
        composition_summary: 'Clean dark card layout.',
        visual_hierarchy: 'Clear',
        layout_organization: 'Grid',
        major_regions_summary: ['Header', 'Main'],
        typography_characteristics: 'Sans-serif',
        color_relationships: 'High contrast',
        spacing_and_alignment: 'Consistent',
        visual_density: 'balanced',
        design_consistency: 'High',
        usability_considerations: [],
        responsive_considerations: [],
        uncertain_interpretations: [],
        provenance: 'mock_simulated',
      },
      component_observations: [],
      visual_observations: [],
      recommendations: [
        {
          title: 'Enhance focus ring visibility',
          category: 'accessibility',
          problem: 'Focus ring contrast is subtle.',
          explanation: 'Keyboard users need clear focus.',
          suggested_improvement: 'Use 2px #38BDF8 outline.',
          priority: 'high',
          confidence: 0.9,
          supporting_evidence: ['wcag_aa'],
          evidence_references: [],
          relevant_region_id: null,
          is_subjective_preference: false,
          provenance: 'mock_simulated',
        },
      ],
      uncertain_findings: [],
      analysis_metadata: {
        image_format: 'PNG',
        original_width: 800,
        original_height: 600,
        processed_width: 800,
        processed_height: 600,
        sampled_pixel_count: 480000,
        total_processing_time_ms: 15,
        deterministic_time_ms: 10,
        ai_time_ms: 5,
        external_transmission_occurred: false,
      },
      provider_metadata: {
        execution_mode: 'demo_mock',
        provider_name: 'mock',
        model_used: 'mock-offline',
        model_verified: false,
        prompt_version: '3.2.0',
        ai_called: false,
      },
      provenance_map: { dominant_colors: 'mock_simulated' },
    };

    const synthRes: CodeSynthesisResponse = {
      request_options: {},
      analysis_summary: {
        dominant_colors: visualRes.dominant_colors,
        contrast_pairs: visualRes.contrast_pairs,
        accessibility_score: 92,
        auto_fixed_palette: ['#F8FAFC'],
        layout_regions: [],
        recommendations: visualRes.recommendations,
        uncertain_findings: [],
        visual_ai_called: false,
        visual_model_used: 'mock-offline',
      },
      design_spec_ir: {
        ir_version: '3.3.0',
        image_format: 'PNG',
        canvas_width: 800,
        canvas_height: 600,
        color_tokens: [],
        accepted_recommendations: [],
        provenance: 'mock_simulated',
      },
      files: [
        {
          path: 'index.html',
          file_type: 'html',
          source_code: '<main><h1>Synthesized</h1></main>',
          byte_size: 32,
          provenance: 'mock_simulated',
          ir_node_ids: ['ir_root'],
          assumption_ids: [],
          validation_status: 'passed',
          findings: [],
        },
      ],
      validation: {
        passed: true,
        checks_executed: ['html_security'],
        blocking_errors: [],
        warnings: [],
        disallowed_imports: [],
        unsafe_patterns: [],
        external_urls: [],
        secret_findings: [],
        accessibility_findings: [],
        responsive_heuristics: [],
        total_files: 1,
        total_bytes: 32,
        tsc_verified: false,
        runtime_executed: false,
        execution_performed: false,
      },
      quality: {
        deterministic_checks_passed: 3,
        deterministic_checks_total: 3,
        ir_token_adherence_pct: 100,
        evidence_traceability_coverage_pct: 100,
        deterministic_checks: [],
        heuristic_indicators: [],
        unverified_claims: [],
        limitations: [],
      },
      traceability: [
        {
          file_path: 'index.html',
          ir_node_ids: ['ir_root'],
          evidence_references: [],
          assumption_ids: [],
          unverified_references: [],
          provenance: 'mock_simulated',
        },
      ],
      assumptions: [],
      limitations: [],
      provider_metadata: {
        execution_mode: 'demo_mock',
        provider_name: 'mock',
        model_used: 'mock-offline',
        model_verified: false,
        prompt_version: '3.3.0',
        ai_called: false,
        deterministic_time_ms: 10,
        visual_ai_time_ms: 5,
        synthesis_time_ms: 5,
        total_processing_time_ms: 20,
        external_transmission_occurred: false,
        persisted: false,
      },
      provenance_map: {},
    };

    mockedWs.analyzeDesign.mockResolvedValue(visualRes);
    mockedWs.synthesizeCode.mockResolvedValue(synthRes);
    mockedWs.initFromSynthesisJson.mockResolvedValue(makeProject());

    render(<App />);
    await screen.findByLabelText('Source editor for index.html');

    // Trigger Explain Code directly from SourceEditor
    await user.click(screen.getByRole('button', { name: 'Explain Code' }));
    await waitFor(() => expect(mockedDev.explainCode).toHaveBeenCalledTimes(1));
    expect(await screen.findByTestId('code-explanation-results')).toHaveTextContent(
      'index.html serves as the main entry document.'
    );

    // Switch to Design Vision tab -> Upload -> Analyze -> Synthesize -> Initialize Reviewed Workspace
    await user.click(screen.getByRole('tab', { name: 'Design Vision' }));
    const file = new File([new Uint8Array([137, 80, 78, 71])], 'design.png', { type: 'image/png' });
    await user.upload(screen.getByLabelText('Design screenshot upload'), file);
    await user.click(screen.getByRole('button', { name: 'Analyze Design' }));

    expect(await screen.findByTestId('visual-wcag-score')).toHaveTextContent('WCAG Score: 92/100');
    expect(screen.getByText('Enhance focus ring visibility')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Generate Reviewable Code' }));
    expect(await screen.findByTestId('reviewable-synthesis-bundle')).toHaveTextContent(
      'Static Validation: Passed'
    );

    await user.click(screen.getByRole('button', { name: 'Initialize Reviewed Workspace' }));
    await waitFor(() => expect(mockedWs.initFromSynthesisJson).toHaveBeenCalledTimes(1));
  });
});
