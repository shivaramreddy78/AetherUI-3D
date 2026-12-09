import React, { useState } from 'react';
import { Cpu, Monitor, RefreshCw, ShieldCheck, ShieldAlert, Smartphone, Tablet } from 'lucide-react';
import type { WorkspacePreviewResponse } from '../types/workspace';

export type PreviewViewport = 'desktop' | 'tablet' | 'mobile';

export interface PreviewPanelProps {
  preview: WorkspacePreviewResponse | null;
  loading: boolean;
  projectLoaded: boolean;
  htmlEntryPaths?: string[];
  selectedEntryPath?: string | null;
  hasUnsavedPreviewEdits?: boolean;
  onChangeEntryPath?: (entryPath: string) => void;
  onSaveAllAndRefresh?: () => Promise<void>;
  onRefreshPreview: () => Promise<void>;
  onSwitchToAiDev?: () => void;
  mobileActive?: boolean;
}

export const PreviewPanel: React.FC<PreviewPanelProps> = ({
  preview,
  loading,
  projectLoaded,
  htmlEntryPaths = [],
  selectedEntryPath = null,
  hasUnsavedPreviewEdits = false,
  onChangeEntryPath,
  onSaveAllAndRefresh,
  onRefreshPreview,
  onSwitchToAiDev,
  mobileActive = false,
}) => {
  const [viewport, setViewport] = useState<PreviewViewport>('desktop');
  const badgeClass =
    preview?.status === 'ready'
      ? 'ws-badge ws-badge-ok'
      : preview?.status === 'blocked'
        ? 'ws-badge ws-badge-err'
        : preview?.status === 'unsupported'
          ? 'ws-badge ws-badge-warn'
          : 'ws-badge';

  const canRenderIframe =
    Boolean(preview) &&
    preview?.status === 'ready' &&
    preview.rendered === true &&
    Boolean(preview.preview_html);

  return (
    <section
      className={mobileActive ? 'ws-pane is-mobile-active' : 'ws-pane'}
      aria-label="Isolated Preview Panel"
    >
      <div className="ws-pane-header">
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <span>Preview</span>
          {preview && (
            <span className={badgeClass} data-testid="preview-status-badge">
              {preview.status}
            </span>
          )}
        </div>

        <div style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
          {htmlEntryPaths.length > 0 && onChangeEntryPath && (
            <select
              aria-label="Preview entry file"
              className="ws-select"
              style={{ padding: '3px 6px', fontSize: '11px' }}
              disabled={!projectLoaded || loading}
              value={selectedEntryPath ?? preview?.entry_path ?? htmlEntryPaths[0]}
              onChange={(e) => onChangeEntryPath(e.target.value)}
            >
              {htmlEntryPaths.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          )}
          <div style={{ display: 'inline-flex', gap: '2px' }} role="group" aria-label="Preview viewport size">
            <button
              type="button"
              className={viewport === 'desktop' ? 'ws-btn ws-btn-primary' : 'ws-btn'}
              aria-label="Desktop preview viewport"
              aria-pressed={viewport === 'desktop'}
              style={{ padding: '3px 6px', fontSize: '11px' }}
              onClick={() => setViewport('desktop')}
            >
              <Monitor size={11} aria-hidden="true" />
            </button>
            <button
              type="button"
              className={viewport === 'tablet' ? 'ws-btn ws-btn-primary' : 'ws-btn'}
              aria-label="Tablet 768px preview viewport"
              aria-pressed={viewport === 'tablet'}
              style={{ padding: '3px 6px', fontSize: '11px' }}
              onClick={() => setViewport('tablet')}
            >
              <Tablet size={11} aria-hidden="true" />
            </button>
            <button
              type="button"
              className={viewport === 'mobile' ? 'ws-btn ws-btn-primary' : 'ws-btn'}
              aria-label="Mobile 390px preview viewport"
              aria-pressed={viewport === 'mobile'}
              style={{ padding: '3px 6px', fontSize: '11px' }}
              onClick={() => setViewport('mobile')}
            >
              <Smartphone size={11} aria-hidden="true" />
            </button>
          </div>
          <span
            className="ws-badge"
            title="Sandbox empty attribute disables scripts, forms, popups, and same-origin access"
            style={{ textTransform: 'none' }}
          >
            <ShieldCheck size={12} aria-hidden="true" style={{ marginRight: '4px' }} />
            sandbox=&quot;&quot;
          </span>
          <button
            type="button"
            className="ws-btn"
            aria-label="Refresh Preview"
            disabled={!projectLoaded || loading}
            onClick={() => {
              void onRefreshPreview();
            }}
          >
            <RefreshCw size={12} aria-hidden="true" />
            Refresh
          </button>
          {onSwitchToAiDev && (
            <button
              type="button"
              className="ws-btn"
              onClick={onSwitchToAiDev}
              title="Open Phase 5 AI Engineering Workspace"
            >
              <Cpu size={12} aria-hidden="true" />
              AI Studio
            </button>
          )}
        </div>
      </div>

      {hasUnsavedPreviewEdits && (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '8px',
            padding: '6px 12px',
            borderBottom: '1px solid rgba(251, 191, 36, 0.35)',
            background: 'rgba(251, 191, 36, 0.08)',
            color: 'var(--warning)',
            fontSize: '11px',
          }}
          role="note"
        >
          <span>Unsaved HTML/CSS/SVG edits exist — preview shows saved disk content.</span>
          {onSaveAllAndRefresh && (
            <button
              type="button"
              className="ws-btn"
              style={{ padding: '2px 7px', fontSize: '11px' }}
              disabled={loading}
              onClick={() => {
                void onSaveAllAndRefresh();
              }}
            >
              Save &amp; Refresh Preview
            </button>
          )}
        </div>
      )}

      {preview && preview.assets.length > 0 && (
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            gap: '6px',
            padding: '6px 12px',
            borderBottom: '1px solid var(--border-subtle)',
            background: 'var(--bg-surface)',
            fontSize: '11px',
          }}
        >
          {preview.assets.map((asset) => (
            <span
              key={`${asset.path}:${asset.status}`}
              className={
                asset.status === 'inlined'
                  ? 'ws-badge ws-badge-ok'
                  : asset.status === 'blocked'
                    ? 'ws-badge ws-badge-err'
                    : 'ws-badge ws-badge-warn'
              }
              title={asset.detail}
            >
              {asset.path}: {asset.status}
            </span>
          ))}
        </div>
      )}

      <div className="ws-pane-body" style={{ display: 'flex', flexDirection: 'column' }}>
        {loading ? (
          <div className="ws-empty-state">
            <span>Building isolated static preview...</span>
          </div>
        ) : !projectLoaded || !preview ? (
          <div className="ws-empty-state">
            <span>No preview loaded</span>
            <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
              Open or create a static HTML/CSS/SVG workspace to preview it safely.
            </span>
          </div>
        ) : canRenderIframe ? (
          <div
            style={{
              flex: 1,
              minHeight: 0,
              width: '100%',
              display: 'flex',
              justifyContent: viewport === 'desktop' ? 'stretch' : 'center',
              overflow: 'auto',
              background: viewport === 'desktop' ? 'transparent' : 'var(--bg-surface)',
              padding: viewport === 'desktop' ? 0 : '10px',
            }}
          >
            <iframe
              title="Isolated Workspace Preview"
              sandbox=""
              srcDoc={preview.preview_html ?? ''}
              className="ws-preview-frame"
              data-viewport={viewport}
              style={{
                width: viewport === 'desktop' ? '100%' : viewport === 'tablet' ? '768px' : '390px',
                maxWidth: '100%',
                flex: viewport === 'desktop' ? 1 : '0 0 auto',
                border: viewport === 'desktop' ? 'none' : '1px solid var(--border-strong)',
                borderRadius: viewport === 'desktop' ? 0 : '8px',
              }}
            />
          </div>
        ) : (
          <div
            className="ws-empty-state"
            style={{ alignItems: 'flex-start', textAlign: 'left', justifyContent: 'flex-start', overflowY: 'auto' }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <ShieldAlert
                size={18}
                color={preview.status === 'blocked' ? 'var(--danger)' : 'var(--warning)'}
                aria-hidden="true"
              />
              <strong style={{ fontSize: '14px', color: 'var(--text-primary)' }}>
                Preview {preview.status}
              </strong>
            </div>

            <p style={{ margin: 0, fontSize: '13px', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
              {preview.explanation}
            </p>

            {preview.blocking_errors.length > 0 && (
              <div style={{ width: '100%' }}>
                <div style={{ fontSize: '12px', fontWeight: 600, color: 'var(--danger)', marginBottom: '6px' }}>
                  Blocking Security / Policy Findings ({preview.blocking_errors.length})
                </div>
                <ul style={{ margin: 0, paddingLeft: '18px', fontSize: '12px', color: 'var(--text-secondary)' }}>
                  {preview.blocking_errors.map((finding, idx) => (
                    <li key={`${finding.rule_id}-${idx}`} style={{ marginBottom: '4px' }}>
                      <code>[{finding.rule_id}]</code> {finding.path}: {finding.message}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {preview.warnings.length > 0 && (
              <div style={{ width: '100%' }}>
                <div style={{ fontSize: '12px', fontWeight: 600, color: 'var(--warning)', marginBottom: '6px' }}>
                  Warnings ({preview.warnings.length})
                </div>
                <ul style={{ margin: 0, paddingLeft: '18px', fontSize: '12px', color: 'var(--text-secondary)' }}>
                  {preview.warnings.map((finding, idx) => (
                    <li key={`${finding.rule_id}-${idx}`} style={{ marginBottom: '4px' }}>
                      <code>[{finding.rule_id}]</code> {finding.path}: {finding.message}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
};
