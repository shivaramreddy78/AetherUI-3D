export interface SrsColorNode {
  hex: string;
  rgb: [number, number, number];
  luminance: number;
  coverage_pct: number;
}

export interface SrsContrastPair {
  fg: string;
  bg: string;
  ratio: number;
  wcag_aa: boolean;
  wcag_aaa: boolean;
}

export interface SrsDetectedComponent {
  type: string;
  label: string;
  depth_layer: number;
}

export interface SrsAnalysisResponse {
  accessibility_score: number;
  processing_time_ms: number;
  dominant_colors: SrsColorNode[];
  contrast_pairs: SrsContrastPair[];
  detected_components: SrsDetectedComponent[];
  ux_critique: string[];
  auto_fixed_palette: string[];
  html_tailwind_code: string;
}
