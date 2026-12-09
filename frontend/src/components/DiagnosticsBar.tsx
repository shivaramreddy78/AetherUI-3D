import React from 'react';
import type {
  WorkspacePreviewResponse,
  WorkspaceProjectResponse,
} from '../types/workspace';

export interface DiagnosticsBarProps {
  projectData: WorkspaceProjectResponse | null;
  preview: WorkspacePreviewResponse | null;
  dirtyCount: number;
  statusMessage: string;
}

export const DiagnosticsBar: React.FC<DiagnosticsBarProps> = ({
  projectData,
  preview,
  dirtyCount,
  statusMessage,
}) => {
  const project = projectData?.project ?? null;
  const stats = projectData?.stats ?? null;

  return (
    <footer className="ws-statusbar" aria-label="Workspace Diagnostics and Status">
      <div style={{ display: 'flex', alignItems: 'center', gap: '12px', overflow: 'hidden' }}>
        <span aria-live="polite" style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
          {statusMessage}
        </span>
        {project && (
          <span className="ws-badge" title="Workspace source and status">
            {project.source_mode} · {project.status} · r{project.revision}
          </span>
        )}
        {dirtyCount > 0 && (
          <span className="ws-badge ws-badge-warn" title="Unsaved editor tabs">
            {dirtyCount} unsaved
          </span>
        )}
      </div>

      <div style={{ display: 'flex', alignItems: 'center', gap: '12px', whiteSpace: 'nowrap' }}>
        {stats && (
          <span>
            {stats.file_count}/{stats.max_files} files · {(stats.total_bytes / 1024).toFixed(1)} KB
          </span>
        )}
        {preview && (
          <span>
            Preview: {preview.status} · sandbox=&quot;&quot; · scripts:off
          </span>
        )}
      </div>
    </footer>
  );
};
