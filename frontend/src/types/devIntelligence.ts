export type DevAnalysisConfidence = 'parsed' | 'lexical' | 'unsupported';
export type DevPlanStatus =
  | 'pending_review'
  | 'validation_failed'
  | 'applied'
  | 'rolled_back'
  | 'rejected';

export type TaskClassification =
  | 'architecture_understanding'
  | 'ui_styling_and_layout'
  | 'accessibility_remediation'
  | 'feature_implementation'
  | 'bug_fix_and_diagnostics'
  | 'refactoring_and_cleanup'
  | 'configuration_and_dependencies';

export interface OrchestrationTelemetry {
  task_classification: TaskClassification;
  routing_reason: string;
  selected_context_paths: string[];
  dropped_context_paths: string[];
  estimated_input_tokens: number;
  token_budget: number;
  budget_truncated: boolean;
  completeness_status: 'complete' | 'ambiguous' | 'incomplete';
  clarification_warnings: string[];
}

export interface GeminiModelSpec {
  model_id: string;
  display_name: string;
  tier: 'fast' | 'balanced' | 'advanced' | 'flagship' | 'custom';
  catalog_status: 'recommended' | 'supported' | 'deprecated' | 'unverified_custom';
  supports_thinking_level: boolean;
  supports_structured_json: boolean;
  supports_multimodal: boolean;
  max_input_tokens: number;
  max_output_tokens: number;
  recommended_for: string[];
  notes: string;
  replacement_model_id: string | null;
}

export interface ModelCompatibilityInfo {
  model_id: string;
  known_in_catalog: boolean;
  is_deprecated: boolean;
  supports_thinking_level: boolean;
  max_input_tokens: number;
  max_output_tokens: number;
  warning: string | null;
  replacement_model_id: string | null;
}

export interface AIRuntimeStatus {
  execution_mode: 'demo_mock' | 'live_ai';
  provider_name: string;
  api_key_configured: boolean;
  live_mode_allowed: boolean;
  active_model: string;
  thinking_level: 'low' | 'medium' | 'high';
  thinking_level_overridden?: boolean;
  model_verified: boolean;
  availability_status:
    | 'mock_ready'
    | 'live_configured_unverified'
    | 'live_missing_credentials'
    | 'live_available'
    | 'live_unavailable';
  status_message: string;
  last_verified_at_utc: string | null;
  active_compatibility: ModelCompatibilityInfo;
  supported_models: GeminiModelSpec[];
  active_dev_operations: number;
}

export interface DevExecutionMetadata {
  execution_mode: 'demo_mock' | 'live_ai';
  provider_name: string;
  model_used: string;
  model_verified: boolean;
  ai_called: boolean;
  external_transmission_occurred: boolean;
  processing_time_ms: number;
  persisted: boolean;
  retry_count?: number;
  input_tokens_estimated?: number;
  input_tokens_actual?: number | null;
  output_tokens_actual?: number | null;
  finish_reason?: string | null;
  model_warning?: string | null;
}

export interface ContextCollectionStats {
  files_total: number;
  files_included: number;
  files_excluded_sensitive: number;
  files_skipped_limit_or_binary: number;
  context_bytes_used: number;
  max_context_bytes: number;
  truncated: boolean;
}

export interface ProjectFileInsight {
  path: string;
  language: string | null;
  byte_size: number;
  line_count: number;
  role: string;
  imports: string[];
  exports: string[];
  symbols: string[];
  issues: string[];
  analysis_confidence: DevAnalysisConfidence;
}

export interface DependencyEdge {
  source_path: string;
  target: string;
  resolved_path: string | null;
  edge_kind: 'relative' | 'external' | 'unresolved' | 'stylesheet' | 'asset';
  is_cycle_member: boolean;
}

export interface CodebaseDiagnostic {
  diagnostic_id: string;
  category: string;
  severity: 'error' | 'warning' | 'info';
  path: string | null;
  line_hint: number | null;
  message: string;
  suggestion: string;
  source: 'static_analyzer' | 'ai_hypothesis';
  confidence: 'high' | 'medium' | 'low';
}

export interface ProjectAnalysisResponse {
  project_id: string;
  project_revision: number;
  detected_stack: string[];
  architecture_style: string;
  entry_points: string[];
  file_insights: ProjectFileInsight[];
  dependency_edges: DependencyEdge[];
  circular_dependencies: string[][];
  missing_dependencies: string[];
  diagnostics: CodebaseDiagnostic[];
  excluded_sensitive_paths: string[];
  recommended_checks: string[];
  ai_summary: string | null;
  ai_recommendations: string[];
  context_stats: ContextCollectionStats;
  provider_metadata: DevExecutionMetadata;
  orchestration_info?: OrchestrationTelemetry | null;
  execution_performed: false;
}

export interface ImplementationPlanStep {
  step_id: string;
  title: string;
  description: string;
  affected_paths: string[];
  rationale: string;
}

export interface ProposedFileChange {
  change_id: string;
  action: 'create' | 'modify' | 'delete';
  path: string;
  language: string | null;
  original_sha256: string | null;
  proposed_content: string | null;
  summary: string;
  diff_preview: string;
  added_lines: number;
  removed_lines: number;
  validation_passed: boolean;
  validation_findings: Array<{
    rule_id: string;
    category: string;
    severity: 'error' | 'warning';
    path: string;
    line_hint: number | null;
    message: string;
  }>;
}

export interface DevelopmentPlanResponse {
  plan_id: string;
  project_id: string;
  base_revision: number;
  request_goal: string;
  plan_status: DevPlanStatus;
  summary: string;
  steps: ImplementationPlanStep[];
  changes: ProposedFileChange[];
  identified_dependencies: string[];
  validation_report: {
    passed: boolean;
    error_count: number;
    warning_count: number;
    findings: Array<{
      rule_id: string;
      severity: 'error' | 'warning';
      path: string;
      message: string;
    }>;
    execution_performed: false;
  };
  risks: string[];
  limitations: string[];
  created_at_utc: string;
  approved_at_utc: string | null;
  applied_revision: number | null;
  can_apply: boolean;
  can_rollback: boolean;
  applied_change_ids: string[];
  rejection_reason?: string | null;
  provider_metadata: DevExecutionMetadata;
  orchestration_info?: OrchestrationTelemetry | null;
}

export interface PlanListResponse {
  project_id: string;
  plans: DevelopmentPlanResponse[];
  total_count: number;
}

export interface StaticCheckResult {
  check_id: string;
  name: string;
  category: string;
  status: 'passed' | 'warning' | 'failed' | 'skipped_disabled';
  path: string | null;
  details: string;
  command_hint: string | null;
}

export interface ProjectValidationResponse {
  project_id: string;
  project_revision: number;
  overall_status: 'passed' | 'warnings' | 'failed';
  detected_project_types: string[];
  discovered_commands: string[];
  execution_performed: false;
  execution_boundary_note: string;
  checks: StaticCheckResult[];
  error_count: number;
  warning_count: number;
}

export interface DiagnosisCause {
  title: string;
  explanation: string;
  affected_path: string | null;
  line_hint: number | null;
  classification: 'confirmed_static_error' | 'ai_hypothesis';
  confidence: 'high' | 'medium' | 'low';
  recommended_actions: string[];
}

export interface ErrorDiagnosisResponse {
  project_id: string;
  redacted_error_summary: string;
  confirmed_errors: DiagnosisCause[];
  ai_hypotheses: DiagnosisCause[];
  provider_metadata: DevExecutionMetadata;
  orchestration_info?: OrchestrationTelemetry | null;
  safety_notes: string[];
  execution_performed: false;
}

export interface DeterministicFileFacts {
  path: string;
  language: string | null;
  role: string;
  byte_size: number;
  line_count: number;
  imports: string[];
  exports: string[];
  symbols: string[];
  outbound_dependencies: string[];
  unresolved_dependencies: string[];
  inbound_dependents: string[];
  static_issues: string[];
  analysis_confidence: DevAnalysisConfidence;
}

export interface CodeExplainResponse {
  project_id: string;
  path: string;
  selection_range: string | null;
  deterministic_facts: DeterministicFileFacts;
  ai_explanation: string;
  sections?: Array<{ title: string; content: string }>;
  key_behaviors: string[];
  dependency_explanation: string;
  potential_issues: string[];
  suggested_improvements: string[];
  safety_notes: string[];
  provider_metadata: DevExecutionMetadata;
  orchestration_info?: OrchestrationTelemetry | null;
  execution_performed: false;
}
