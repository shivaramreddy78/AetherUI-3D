import type { CodeValidationFinding } from './workspace';

export interface ColorNode {
  hex: string;
  rgb: [number, number, number];
  luminance: number;
  coverage_pct: number;
}

export interface ContrastPair {
  fg: string;
  bg: string;
  ratio: number;
  wcag_aa: boolean;
  wcag_aaa: boolean;
}

export interface BoundingBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface LayoutRegion {
  region_id: string;
  bbox: BoundingBox;
  area_pct: number;
  aspect_ratio: number;
  edge_density: number;
  depth_hint: number;
  classification_certainty: string;
}

export interface EvidenceReference {
  source_type: string;
  reference_id: string;
  detail: string;
  verified: boolean;
}

export interface ConfidenceMetadata {
  score: number;
  band: 'high' | 'medium' | 'low';
  basis: string;
  is_uncertain: boolean;
}

export interface VisualObservation {
  category: string;
  observation: string;
  observation_type: 'measured' | 'visually_observed' | 'inferred';
  provenance: string;
  confidence: ConfidenceMetadata;
  evidence_references: EvidenceReference[];
  uncertainty_note: string | null;
}

export interface ComponentObservation {
  component_type: string;
  label: string;
  depth_layer: number;
  bbox: BoundingBox | null;
  matched_region_id: string | null;
  visual_role_notes: string;
  provenance: string;
  confidence: ConfidenceMetadata;
  uncertainty_note: string | null;
}

export interface LayoutInterpretation {
  composition_summary: string;
  visual_hierarchy: string;
  layout_organization: string;
  major_regions_summary: string[];
  typography_characteristics: string;
  color_relationships: string;
  spacing_and_alignment: string;
  visual_density: 'low' | 'balanced' | 'high' | 'uncertain';
  design_consistency: string;
  usability_considerations: string[];
  responsive_considerations: string[];
  uncertain_interpretations: string[];
  provenance: string;
}

export interface DesignRecommendation {
  title: string;
  category: string;
  problem: string;
  explanation: string;
  suggested_improvement: string;
  priority: 'critical' | 'high' | 'medium' | 'low';
  confidence: number;
  supporting_evidence: string[];
  evidence_references: EvidenceReference[];
  relevant_region_id: string | null;
  is_subjective_preference: boolean;
  provenance: string;
}

export interface VisualAnalysisResponse {
  dominant_colors: ColorNode[];
  contrast_pairs: ContrastPair[];
  accessibility_score: number;
  accessibility_score_methodology: string;
  accessibility_limitations: string;
  auto_fixed_palette: string[];
  layout_regions: LayoutRegion[];
  layout_limitations: string;
  layout_interpretation: LayoutInterpretation;
  component_observations: ComponentObservation[];
  visual_observations: VisualObservation[];
  recommendations: DesignRecommendation[];
  uncertain_findings: string[];
  analysis_metadata: {
    image_format: string;
    original_width: number;
    original_height: number;
    processed_width: number;
    processed_height: number;
    sampled_pixel_count: number;
    total_processing_time_ms: number;
    deterministic_time_ms: number;
    ai_time_ms: number;
    external_transmission_occurred: boolean;
  };
  provider_metadata: {
    execution_mode: 'demo_mock' | 'live_ai';
    provider_name: string;
    model_used: string;
    model_verified: boolean;
    prompt_version: string;
    ai_called: boolean;
  };
  provenance_map: Record<string, string>;
}

export interface GeneratedCodeFile {
  path: string;
  file_type: 'html' | 'tsx' | 'ts' | 'css';
  source_code: string;
  byte_size: number;
  provenance: string;
  ir_node_ids: string[];
  assumption_ids: string[];
  validation_status: 'passed' | 'warnings' | 'failed';
  findings: CodeValidationFinding[];
}

export interface QualityCheckScore {
  metric_id: string;
  label: string;
  score: number;
  is_objective_measurement: boolean;
  basis: string;
  rationale: string;
}

export interface CodeSynthesisResponse {
  request_options: Record<string, unknown>;
  analysis_summary: {
    dominant_colors: ColorNode[];
    contrast_pairs: ContrastPair[];
    accessibility_score: number;
    auto_fixed_palette: string[];
    layout_regions: LayoutRegion[];
    recommendations: DesignRecommendation[];
    uncertain_findings: string[];
    visual_ai_called: boolean;
    visual_model_used: string;
  };
  design_spec_ir: {
    ir_version: string;
    image_format: string;
    canvas_width: number;
    canvas_height: number;
    color_tokens: Array<{
      token_name: string;
      hex: string;
      role: string;
      wcag_aa_verified: boolean;
      provenance: string;
    }>;
    accepted_recommendations: Array<{
      title: string;
      category: string;
      suggested_improvement: string;
    }>;
    provenance: string;
  };
  files: GeneratedCodeFile[];
  validation: {
    passed: boolean;
    checks_executed: string[];
    blocking_errors: CodeValidationFinding[];
    warnings: CodeValidationFinding[];
    disallowed_imports: string[];
    unsafe_patterns: string[];
    external_urls: string[];
    secret_findings: string[];
    accessibility_findings: string[];
    responsive_heuristics: string[];
    total_files: number;
    total_bytes: number;
    tsc_verified: false;
    runtime_executed: false;
    execution_performed: false;
  };
  quality: {
    deterministic_checks_passed: number;
    deterministic_checks_total: number;
    ir_token_adherence_pct: number;
    evidence_traceability_coverage_pct: number;
    deterministic_checks: QualityCheckScore[];
    heuristic_indicators: QualityCheckScore[];
    unverified_claims: string[];
    limitations: string[];
  };
  traceability: Array<{
    file_path: string;
    ir_node_ids: string[];
    evidence_references: EvidenceReference[];
    assumption_ids: string[];
    unverified_references: string[];
    provenance: string;
  }>;
  assumptions: Array<{
    assumption_id: string;
    category: string;
    description: string;
    rationale: string;
    confidence_band: 'medium' | 'low';
    origin: string;
  }>;
  limitations: string[];
  provider_metadata: {
    execution_mode: 'demo_mock' | 'live_ai';
    provider_name: string;
    model_used: string;
    model_verified: boolean;
    prompt_version: string;
    ai_called: boolean;
    deterministic_time_ms: number;
    visual_ai_time_ms: number;
    synthesis_time_ms: number;
    total_processing_time_ms: number;
    external_transmission_occurred: boolean;
    persisted: false;
  };
  provenance_map: Record<string, string>;
}
