import React, { useEffect, useId, useRef, useState } from 'react';

export interface NewProjectModalProps {
  open: boolean;
  busy: boolean;
  onClose: () => void;
  onSubmit: (payload: {
    name: string;
    description: string;
    starter_template: 'blank' | 'static_html';
  }) => Promise<void>;
}

export const NewProjectModal: React.FC<NewProjectModalProps> = ({
  open,
  busy,
  onClose,
  onSubmit,
}) => {
  const titleId = useId();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [template, setTemplate] = useState<'blank' | 'static_html'>('static_html');
  const [error, setError] = useState<string | null>(null);
  const nameInputRef = useRef<HTMLInputElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const wasOpenRef = useRef(false);

  useEffect(() => {
    if (open) {
      if (!wasOpenRef.current) {
        previousFocusRef.current =
          document.activeElement instanceof HTMLElement ? document.activeElement : null;
        wasOpenRef.current = true;
        setName('');
        setDescription('');
        setTemplate('static_html');
        setError(null);
      }
      nameInputRef.current?.focus();
      const onKey = (e: KeyboardEvent) => {
        if (e.key === 'Escape' && !busy) onClose();
      };
      window.addEventListener('keydown', onKey);
      return () => window.removeEventListener('keydown', onKey);
    }
    if (wasOpenRef.current) {
      wasOpenRef.current = false;
      const prev = previousFocusRef.current;
      previousFocusRef.current = null;
      if (prev && prev.isConnected) {
        prev.focus();
      }
    }
    return undefined;
  }, [open, busy, onClose]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setError('Project name is required.');
      return;
    }
    setError(null);
    await onSubmit({
      name: trimmed,
      description: description.trim(),
      starter_template: template,
    });
  };

  return (
    <div className="ws-modal-backdrop" role="presentation" onClick={() => !busy && onClose()}>
      <div
        className="ws-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id={titleId} style={{ margin: 0, fontSize: '15px' }}>
          Create Workspace Project
        </h2>

        <form onSubmit={(e) => { void handleSubmit(e); }} style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          <label className="ws-form-row">
            <span>Project Name</span>
            <input
              ref={nameInputRef}
              type="text"
              className="ws-input"
              maxLength={80}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Obsidian HUD Prototype"
              autoFocus
            />
          </label>

          <label className="ws-form-row">
            <span>Description (optional)</span>
            <input
              type="text"
              className="ws-input"
              maxLength={240}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Workspace notes..."
            />
          </label>

          <label className="ws-form-row">
            <span>Starter Template</span>
            <select
              className="ws-select"
              value={template}
              onChange={(e) => setTemplate(e.target.value as 'blank' | 'static_html')}
            >
              <option value="static_html">Static HTML + CSS Starter (Preview Ready)</option>
              <option value="blank">Empty Workspace (Zero Files)</option>
            </select>
          </label>

          {busy && (
            <div
              role="status"
              aria-live="polite"
              style={{
                padding: '10px 12px',
                borderRadius: '8px',
                background: 'rgba(56, 189, 248, 0.1)',
                border: '1px solid rgba(56, 189, 248, 0.28)',
                color: '#bae6fd',
                fontSize: '12px',
                display: 'flex',
                flexDirection: 'column',
                gap: '4px',
              }}
            >
              <strong>Synthesizing workspace with Gemini…</strong>
              <span>1. Analyzing design &amp; layout → 2. Generating code → 3. Validating &amp; preparing preview</span>
            </div>
          )}

          {error && <div style={{ color: 'var(--danger)', fontSize: '12px' }}>{error}</div>}

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px' }}>
            <button type="button" className="ws-btn" onClick={onClose} disabled={busy}>
              Cancel
            </button>
            <button type="submit" className="ws-btn ws-btn-primary" disabled={busy}>
              {busy ? 'Creating...' : 'Create Project'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

export interface RenameProjectModalProps {
  open: boolean;
  busy: boolean;
  initialName: string;
  initialDescription: string;
  onClose: () => void;
  onSubmit: (payload: { name: string; description: string }) => Promise<void>;
}

export const RenameProjectModal: React.FC<RenameProjectModalProps> = ({
  open,
  busy,
  initialName,
  initialDescription,
  onClose,
  onSubmit,
}) => {
  const titleId = useId();
  const [name, setName] = useState(initialName);
  const [description, setDescription] = useState(initialDescription);
  const [error, setError] = useState<string | null>(null);
  const renameInputRef = useRef<HTMLInputElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const wasOpenRef = useRef(false);

  useEffect(() => {
    if (open) {
      if (!wasOpenRef.current) {
        previousFocusRef.current =
          document.activeElement instanceof HTMLElement ? document.activeElement : null;
        wasOpenRef.current = true;
        setName(initialName);
        setDescription(initialDescription);
        setError(null);
      }
      renameInputRef.current?.focus();
      const onKey = (e: KeyboardEvent) => {
        if (e.key === 'Escape' && !busy) onClose();
      };
      window.addEventListener('keydown', onKey);
      return () => window.removeEventListener('keydown', onKey);
    }
    if (wasOpenRef.current) {
      wasOpenRef.current = false;
      const prev = previousFocusRef.current;
      previousFocusRef.current = null;
      if (prev && prev.isConnected) {
        prev.focus();
      }
    }
    return undefined;
  }, [open, initialName, initialDescription, busy, onClose]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setError('Project name cannot be empty.');
      return;
    }
    setError(null);
    await onSubmit({ name: trimmed, description: description.trim() });
  };

  return (
    <div className="ws-modal-backdrop" role="presentation" onClick={() => !busy && onClose()}>
      <div
        className="ws-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id={titleId} style={{ margin: 0, fontSize: '15px' }}>
          Rename Workspace
        </h2>

        <form onSubmit={(e) => { void handleSubmit(e); }} style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          <label className="ws-form-row">
            <span>New Name</span>
            <input
              ref={renameInputRef}
              type="text"
              className="ws-input"
              maxLength={80}
              value={name}
              onChange={(e) => setName(e.target.value)}
              autoFocus
            />
          </label>

          <label className="ws-form-row">
            <span>Description</span>
            <input
              type="text"
              className="ws-input"
              maxLength={240}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>

          {busy && (
            <div
              role="status"
              aria-live="polite"
              style={{
                padding: '10px 12px',
                borderRadius: '8px',
                background: 'rgba(56, 189, 248, 0.1)',
                border: '1px solid rgba(56, 189, 248, 0.28)',
                color: '#bae6fd',
                fontSize: '12px',
                display: 'flex',
                flexDirection: 'column',
                gap: '4px',
              }}
            >
              <strong>Synthesizing workspace with Gemini…</strong>
              <span>1. Analyzing design &amp; layout → 2. Generating code → 3. Validating &amp; preparing preview</span>
            </div>
          )}

          {error && <div style={{ color: 'var(--danger)', fontSize: '12px' }}>{error}</div>}

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px' }}>
            <button type="button" className="ws-btn" onClick={onClose} disabled={busy}>
              Cancel
            </button>
            <button type="submit" className="ws-btn ws-btn-primary" disabled={busy}>
              {busy ? 'Saving...' : 'Save Changes'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

export interface SynthesizeModalProps {
  open: boolean;
  busy: boolean;
  onClose: () => void;
  onSubmitUpload: (formData: FormData) => Promise<void>;
  onSubmitSynthesisJson: (payload: {
    project_name: string;
    description: string;
    synthesis_result: Record<string, unknown>;
  }) => Promise<void>;
}

export const SynthesizeModal: React.FC<SynthesizeModalProps> = ({
  open,
  busy,
  onClose,
  onSubmitUpload,
  onSubmitSynthesisJson,
}) => {
  const titleId = useId();
  const [mode, setMode] = useState<'upload' | 'json'>('upload');
  const [projectName, setProjectName] = useState('Synthesized UI Workspace');
  const [description, setDescription] = useState('');
  const [framework, setFramework] = useState<'html' | 'react'>('html');
  const [typescript, setTypescript] = useState(false);
  const [accessibilityTarget, setAccessibilityTarget] = useState<'AA' | 'AAA'>('AA');
  const [generationMode, setGenerationMode] = useState<'full_bundle' | 'component_library'>('full_bundle');
  const [customInstructions, setCustomInstructions] = useState('');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [jsonText, setJsonText] = useState('');
  const [error, setError] = useState<string | null>(null);
  const synthNameInputRef = useRef<HTMLInputElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const wasOpenRef = useRef(false);

  useEffect(() => {
    if (open) {
      if (!wasOpenRef.current) {
        previousFocusRef.current =
          document.activeElement instanceof HTMLElement ? document.activeElement : null;
        wasOpenRef.current = true;
        setError(null);
        setSelectedFile(null);
      }
      synthNameInputRef.current?.focus();
      const onKey = (e: KeyboardEvent) => {
        if (e.key === 'Escape' && !busy) onClose();
      };
      window.addEventListener('keydown', onKey);
      return () => window.removeEventListener('keydown', onKey);
    }
    if (wasOpenRef.current) {
      wasOpenRef.current = false;
      const prev = previousFocusRef.current;
      previousFocusRef.current = null;
      if (prev && prev.isConnected) {
        prev.focus();
      }
    }
    return undefined;
  }, [open, busy, onClose]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedName = projectName.trim();
    if (!trimmedName) {
      setError('Project name is required.');
      return;
    }

    if (mode === 'upload') {
      if (!selectedFile) {
        setError('Please select a PNG, JPEG, or WEBP screenshot.');
        return;
      }
      setError(null);
      const formData = new FormData();
      formData.append('file', selectedFile);
      formData.append('project_name', trimmedName);
      formData.append('description', description.trim());
      formData.append('framework', framework);
      formData.append('styling_system', 'tailwind');
      formData.append('typescript', framework === 'html' ? 'false' : String(typescript));
      formData.append('accessibility_target', accessibilityTarget);
      formData.append('generation_mode', generationMode);
      if (customInstructions.trim()) {
        formData.append('custom_instructions', customInstructions.trim());
      }
      await onSubmitUpload(formData);
      return;
    }

    let parsed: unknown;
    try {
      parsed = JSON.parse(jsonText);
    } catch {
      setError('Invalid JSON payload. Paste a valid Phase 3.3 CodeSynthesisResponse object.');
      return;
    }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      setError('Synthesis payload must be a JSON object.');
      return;
    }
    setError(null);
    await onSubmitSynthesisJson({
      project_name: trimmedName,
      description: description.trim(),
      synthesis_result: parsed as Record<string, unknown>,
    });
  };

  return (
    <div className="ws-modal-backdrop" role="presentation" onClick={() => !busy && onClose()}>
      <div
        className="ws-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onClick={(e) => e.stopPropagation()}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <h2 id={titleId} style={{ margin: 0, fontSize: '15px' }}>
            Initialize from AI Synthesis
          </h2>
          <div style={{ display: 'flex', gap: '6px' }}>
            <button
              type="button"
              className={mode === 'upload' ? 'ws-btn ws-btn-primary' : 'ws-btn'}
              onClick={() => setMode('upload')}
            >
              Screenshot Upload
            </button>
            <button
              type="button"
              className={mode === 'json' ? 'ws-btn ws-btn-primary' : 'ws-btn'}
              onClick={() => setMode('json')}
            >
              Synthesis JSON
            </button>
          </div>
        </div>

        <form onSubmit={(e) => { void handleSubmit(e); }} style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          <label className="ws-form-row">
            <span>Workspace Name</span>
            <input
              ref={synthNameInputRef}
              type="text"
              className="ws-input"
              maxLength={80}
              value={projectName}
              onChange={(e) => setProjectName(e.target.value)}
            />
          </label>

          <label className="ws-form-row">
            <span>Description (optional)</span>
            <input
              type="text"
              className="ws-input"
              maxLength={240}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>

          {mode === 'upload' ? (
            <>
              <label className="ws-form-row">
                <span>UI Screenshot (PNG / JPEG / WEBP)</span>
                <input
                  type="file"
                  className="ws-input"
                  accept="image/png,image/jpeg,image/webp"
                  onChange={(e) => setSelectedFile(e.target.files?.[0] ?? null)}
                />
              </label>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
                <label className="ws-form-row">
                  <span>Framework</span>
                  <select
                    className="ws-select"
                    value={framework}
                    onChange={(e) => {
                      const next = e.target.value as 'html' | 'react';
                      setFramework(next);
                      if (next === 'html') setTypescript(false);
                    }}
                  >
                    <option value="html">HTML5 (Previewable)</option>
                    <option value="react">React TSX (Source-Only Preview Notice)</option>
                  </select>
                </label>

                <label className="ws-form-row">
                  <span>WCAG Target</span>
                  <select
                    className="ws-select"
                    value={accessibilityTarget}
                    onChange={(e) => setAccessibilityTarget(e.target.value as 'AA' | 'AAA')}
                  >
                    <option value="AA">WCAG AA</option>
                    <option value="AAA">WCAG AAA</option>
                  </select>
                </label>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px', alignItems: 'center' }}>
                <label className="ws-form-row">
                  <span>Bundle Mode</span>
                  <select
                    className="ws-select"
                    value={generationMode}
                    onChange={(e) =>
                      setGenerationMode(e.target.value as 'full_bundle' | 'component_library')
                    }
                  >
                    <option value="full_bundle">Full Bundle</option>
                    <option value="component_library">Component Library</option>
                  </select>
                </label>

                <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '12px', marginTop: '14px' }}>
                  <input
                    type="checkbox"
                    checked={framework === 'react' && typescript}
                    disabled={framework === 'html'}
                    onChange={(e) => setTypescript(e.target.checked)}
                  />
                  <span>Emit TypeScript (React)</span>
                </label>
              </div>

              <label className="ws-form-row">
                <span>Custom Instructions (optional)</span>
                <input
                  type="text"
                  className="ws-input"
                  maxLength={500}
                  value={customInstructions}
                  onChange={(e) => setCustomInstructions(e.target.value)}
                  placeholder="Preserve spatial dark layout..."
                />
              </label>
            </>
          ) : (
            <label className="ws-form-row">
              <span>Phase 3.3 CodeSynthesisResponse JSON</span>
              <textarea
                className="ws-textarea-sm"
                rows={7}
                value={jsonText}
                onChange={(e) => setJsonText(e.target.value)}
                placeholder='{"files": [...], "validation": {"passed": true}}'
              />
            </label>
          )}

          {busy && (
            <div
              role="status"
              aria-live="polite"
              style={{
                padding: '10px 12px',
                borderRadius: '8px',
                background: 'rgba(56, 189, 248, 0.1)',
                border: '1px solid rgba(56, 189, 248, 0.28)',
                color: '#bae6fd',
                fontSize: '12px',
                display: 'flex',
                flexDirection: 'column',
                gap: '4px',
              }}
            >
              <strong>Synthesizing workspace with Gemini…</strong>
              <span>1. Analyzing design &amp; layout → 2. Generating code → 3. Validating &amp; preparing preview</span>
            </div>
          )}

          {error && <div style={{ color: 'var(--danger)', fontSize: '12px' }}>{error}</div>}

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px' }}>
            <button type="button" className="ws-btn" onClick={onClose} disabled={busy}>
              Cancel
            </button>
            <button type="submit" className="ws-btn ws-btn-primary" disabled={busy}>
              {busy ? 'Synthesizing...' : error ? 'Retry Synthesis' : 'Create Workspace'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
