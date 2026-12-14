export type WorkspaceStatus = 'empty' | 'active' | 'reset' | 'error';
export type WorkspaceSourceMode = 'blank' | 'starter' | 'synthesis_mock' | 'synthesis_live';

export interface WorkspaceProjectMetadata {
  project_id: string;
  name: string;
  description: string;
  status: WorkspaceStatus;
  source_mode: WorkspaceSourceMode;
  revision: number;
  created_at_utc: string;
  updated_at_utc: string;
  file_count: number;
  total_bytes: number;
  has_synthesis_snapshot: boolean;
  previewable: boolean;
}

export interface WorkspaceFileMetadata {
  path: string;
  name: string;
  kind: 'file' | 'folder';
  extension: string | null;
  language: string | null;
  byte_size: number;
  sha256: string | null;
  editable: boolean;
  previewable: boolean;
  read_only_reason: string | null;
  updated_at_utc: string;
}

export interface WorkspaceTreeNode {
  path: string;
  name: string;
  kind: 'file' | 'folder';
  extension: string | null;
  language: string | null;
  byte_size: number;
  editable: boolean;
  previewable: boolean;
  read_only_reason: string | null;
  children: WorkspaceTreeNode[];
}

export interface WorkspaceProjectStats {
  file_count: number;
  folder_count: number;
  total_bytes: number;
  max_files: number;
  max_total_bytes: number;
}

export interface WorkspaceProjectResponse {
  project: WorkspaceProjectMetadata;
  tree: WorkspaceTreeNode[];
  files: WorkspaceFileMetadata[];
  stats: WorkspaceProjectStats;
  synthesis_notes: string[];
  file_mapping: Record<string, string>;
}

export interface WorkspaceListResponse {
  projects: WorkspaceProjectMetadata[];
  total_count: number;
  max_projects?: number;
}

export interface WorkspaceFileContentResponse {
  project_id: string;
  metadata: WorkspaceFileMetadata;
  content: string;
  execution_performed: false;
}

export interface WorkspaceBatchSaveResponse {
  project: WorkspaceProjectMetadata;
  saved_files: WorkspaceFileMetadata[];
}

export interface CodeValidationFinding {
  rule_id: string;
  category: string;
  severity: 'error' | 'warning';
  path: string;
  line_hint: number | null;
  message: string;
}

export interface WorkspacePreviewAssetInfo {
  path: string;
  status: 'inlined' | 'blocked' | 'missing' | 'unsupported';
  detail: string;
}

export interface WorkspacePreviewResponse {
  project_id: string;
  project_revision: number;
  entry_path: string | null;
  status: 'ready' | 'blocked' | 'unsupported' | 'empty';
  rendered: boolean;
  preview_html: string | null;
  csp_policy: string;
  sandbox_attribute: '';
  scripts_enabled: false;
  same_origin_enabled: false;
  execution_performed: false;
  blocking_errors: CodeValidationFinding[];
  warnings: CodeValidationFinding[];
  assets: WorkspacePreviewAssetInfo[];
  explanation: string;
}

export interface ApiErrorEnvelope {
  error_code: string;
  message: string;
  execution_mode?: string | null;
  request_id?: string | null;
}

export interface EditorTabState {
  path: string;
  name: string;
  language: string | null;
  editable: boolean;
  readOnlyReason: string | null;
  savedContent: string;
  draftContent: string;
  savedSha256: string | null;
  byteSize: number;
}
