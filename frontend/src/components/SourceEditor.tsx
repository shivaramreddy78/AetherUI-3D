import React, { useEffect, useMemo, useRef } from 'react';
import { HelpCircle, Lock, RotateCcw, Save, X } from 'lucide-react';
import type { EditorTabState } from '../types/workspace';

export interface EditorJumpTarget {
  path: string;
  line: number;
  seq: number;
}

export interface SourceEditorProps {
  tabs: EditorTabState[];
  activeTabPath: string | null;
  busy: boolean;
  loadingFile: boolean;
  jumpTarget?: EditorJumpTarget | null;
  onSelectTab: (path: string) => void;
  onCloseTab: (path: string) => void;
  onChangeDraft: (path: string, content: string) => void;
  onSaveActive: () => Promise<void>;
  onSaveAll: () => Promise<void>;
  onRevertActive: () => void;
  onExplainCode?: (payload: {
    path: string;
    selectedCode: string | null;
    startLine: number | null;
    endLine: number | null;
  }) => void;
  mobileActive?: boolean;
}

const LARGE_FILE_BYTES_WARNING = 128 * 1024;

export const SourceEditor: React.FC<SourceEditorProps> = ({
  tabs,
  activeTabPath,
  busy,
  loadingFile,
  jumpTarget = null,
  onSelectTab,
  onCloseTab,
  onChangeDraft,
  onSaveActive,
  onSaveAll,
  onRevertActive,
  onExplainCode,
  mobileActive = false,
}) => {
  const activeTab = useMemo(
    () => tabs.find((tab) => tab.path === activeTabPath) ?? null,
    [tabs, activeTabPath]
  );

  const dirtyPaths = useMemo(
    () =>
      new Set(
        tabs.filter((tab) => tab.draftContent !== tab.savedContent).map((tab) => tab.path)
      ),
    [tabs]
  );

  const activeDirty = activeTab ? dirtyPaths.has(activeTab.path) : false;

  const gutterRef = useRef<HTMLPreElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const lineCount = useMemo(() => {
    if (!activeTab) return 0;
    let count = 1;
    const text = activeTab.draftContent;
    for (let i = 0; i < text.length; i += 1) {
      if (text.charCodeAt(i) === 10) count += 1;
    }
    return Math.min(count, 5000);
  }, [activeTab]);

  const gutterText = useMemo(() => {
    if (lineCount <= 0) return '';
    const nums = new Array<string>(lineCount);
    for (let i = 0; i < lineCount; i += 1) {
      nums[i] = String(i + 1);
    }
    return nums.join('\n');
  }, [lineCount]);

  useEffect(() => {
    if (gutterRef.current && textareaRef.current) {
      gutterRef.current.scrollTop = textareaRef.current.scrollTop;
    }
  }, [activeTabPath, lineCount]);

  useEffect(() => {
    if (!jumpTarget || !activeTab || jumpTarget.path !== activeTab.path) return;
    const ta = textareaRef.current;
    if (!ta) return;
    const targetTop = Math.max(0, (jumpTarget.line - 1) * 20 - 40);
    ta.scrollTop = targetTop;
    if (gutterRef.current) {
      gutterRef.current.scrollTop = targetTop;
    }
  }, [jumpTarget, activeTab]);

  const handleTriggerExplain = () => {
    if (!activeTab || !onExplainCode) return;
    const ta = textareaRef.current;
    if (ta && ta.selectionEnd > ta.selectionStart) {
      const s = ta.selectionStart;
      const e = ta.selectionEnd;
      const beforeStart = activeTab.draftContent.slice(0, s);
      const beforeEnd = activeTab.draftContent.slice(0, e);
      const startLine = beforeStart.split('\n').length;
      const endLine = beforeEnd.split('\n').length;
      const selectedCode = activeTab.draftContent.slice(s, e);
      onExplainCode({
        path: activeTab.path,
        selectedCode: selectedCode.trim() ? selectedCode : null,
        startLine,
        endLine,
      });
      return;
    }
    onExplainCode({
      path: activeTab.path,
      selectedCode: null,
      startLine: null,
      endLine: null,
    });
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
      event.preventDefault();
      if (activeTab && activeTab.editable && activeDirty && !busy) {
        void onSaveActive();
      }
      return;
    }
    if (event.key === 'Tab' && activeTab && activeTab.editable) {
      event.preventDefault();
      const target = event.currentTarget;
      const start = target.selectionStart;
      const end = target.selectionEnd;
      const updated =
        activeTab.draftContent.slice(0, start) + '  ' + activeTab.draftContent.slice(end);
      onChangeDraft(activeTab.path, updated);
      requestAnimationFrame(() => {
        target.selectionStart = start + 2;
        target.selectionEnd = start + 2;
      });
    }
  };

  return (
    <section
      className={mobileActive ? 'ws-pane is-mobile-active' : 'ws-pane'}
      aria-label="Source Code Editor"
    >
      <div className="ws-pane-header">
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', minWidth: 0 }}>
          <span>Editor</span>
          {activeTab && (
            <span
              className="ws-badge"
              style={{ textTransform: 'none', maxWidth: '220px', overflow: 'hidden', textOverflow: 'ellipsis' }}
              title={activeTab.path}
            >
              {activeTab.path}
            </span>
          )}
        </div>

        <div style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
          {onExplainCode && (
            <button
              type="button"
              className="ws-btn"
              disabled={!activeTab || loadingFile}
              onClick={handleTriggerExplain}
              title="Explain active file or highlighted code selection in AI Studio"
            >
              <HelpCircle size={12} aria-hidden="true" />
              Explain Code
            </button>
          )}
          <button
            type="button"
            className="ws-btn"
            disabled={!activeTab || !activeTab.editable || !activeDirty || busy}
            onClick={onRevertActive}
            title="Revert unsaved changes in current file"
          >
            <RotateCcw size={12} aria-hidden="true" />
            Revert
          </button>
          <button
            type="button"
            className="ws-btn"
            disabled={dirtyPaths.size === 0 || busy}
            onClick={() => {
              void onSaveAll();
            }}
            title="Save all modified files"
          >
            Save All
          </button>
          <button
            type="button"
            className="ws-btn ws-btn-primary"
            disabled={!activeTab || !activeTab.editable || !activeDirty || busy}
            onClick={() => {
              void onSaveActive();
            }}
            title="Save active file (Ctrl/Cmd+S)"
          >
            <Save size={12} aria-hidden="true" />
            Save
          </button>
        </div>
      </div>

      {tabs.length > 0 && (
        <div className="ws-tabs-bar" role="tablist" aria-label="Open files">
          {tabs.map((tab) => {
            const isSelected = tab.path === activeTabPath;
            const isDirty = dirtyPaths.has(tab.path);
            return (
              <div
                key={tab.path}
                className="ws-tab"
                role="tab"
                aria-selected={isSelected}
                tabIndex={0}
                onClick={() => onSelectTab(tab.path)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    onSelectTab(tab.path);
                  }
                }}
              >
                <span>
                  {tab.name}
                  {isDirty ? ' *' : ''}
                </span>
                {!tab.editable && <Lock size={11} color="var(--warning)" aria-hidden="true" />}
                <button
                  type="button"
                  className="ws-btn ws-btn-ghost"
                  aria-label={`Close ${tab.name}`}
                  style={{ padding: '1px 2px' }}
                  onClick={(event) => {
                    event.stopPropagation();
                    onCloseTab(tab.path);
                  }}
                >
                  <X size={12} aria-hidden="true" />
                </button>
              </div>
            );
          })}
        </div>
      )}

      {activeTab && !activeTab.editable && (
        <div
          style={{
            padding: '7px 12px',
            background: 'rgba(251, 191, 36, 0.1)',
            borderBottom: '1px solid rgba(251, 191, 36, 0.35)',
            color: 'var(--warning)',
            fontSize: '12px',
            display: 'flex',
            alignItems: 'center',
            gap: '8px',
          }}
          role="note"
        >
          <Lock size={13} aria-hidden="true" />
          <span>Read-only: {activeTab.readOnlyReason ?? 'File cannot be edited here.'}</span>
        </div>
      )}

      {activeTab && activeTab.byteSize > LARGE_FILE_BYTES_WARNING && (
        <div
          style={{
            padding: '6px 12px',
            background: 'rgba(56, 189, 248, 0.1)',
            borderBottom: '1px solid rgba(56, 189, 248, 0.3)',
            color: 'var(--accent)',
            fontSize: '12px',
          }}
          role="note"
        >
          Large file ({(activeTab.byteSize / 1024).toFixed(1)} KB) — editing may be slower.
        </div>
      )}

      <div className="ws-pane-body">
        {loadingFile ? (
          <div className="ws-empty-state">
            <span>Loading file contents...</span>
          </div>
        ) : !activeTab ? (
          <div className="ws-empty-state">
            <span>No file open</span>
            <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
              Select a file from the explorer to inspect or edit source code.
            </span>
          </div>
        ) : (
          <div className="ws-editor-wrap">
            <pre ref={gutterRef} className="ws-editor-gutter" aria-hidden="true">
              {gutterText}
            </pre>
            <textarea
              ref={textareaRef}
              className="ws-editor-textarea"
              aria-label={`Source editor for ${activeTab.path}`}
              spellCheck={false}
              readOnly={!activeTab.editable}
              value={activeTab.draftContent}
              onScroll={(event) => {
                if (gutterRef.current) {
                  gutterRef.current.scrollTop = event.currentTarget.scrollTop;
                }
              }}
              onChange={(event) => onChangeDraft(activeTab.path, event.target.value)}
              onKeyDown={handleKeyDown}
            />
          </div>
        )}
      </div>
    </section>
  );
};
