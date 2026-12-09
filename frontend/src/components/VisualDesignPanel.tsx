import React, { useEffect, useRef, useState } from 'react';
import {
  Ban,
  CheckCircle2,
  Eye,
  FolderPlus,
  GitCompare,
  Layers,
  RefreshCw,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { WorkspaceApiError, isAbortError, workspaceClient } from '../api/workspaceClient';
import type { CodeSynthesisResponse, VisualAnalysisResponse } from '../types/visual';

export interface VisualDesignPanelProps {
  projectId: string | null;
  projectName: string | null;
  onInitWorkspaceFromSynthesis: (payload: {
    project_name: string;
    description: string;
    synthesis_result: Record<string, unknown>;
  }) => Promise<void>;
  onSendFindingsToPlan: (goalText: string) => void;
  onErrorBanner: (message: string) => void;
  onStatusMessage: (message: string) => void;
}

function formatVisualError(err: unknown): string {
  if (err instanceof WorkspaceApiError) {
    return `[${err.errorCode}] ${err.message}`;
  }
  if (err instanceof Error) {
    return err.message;
  }
  return 'Visual intelligence request failed.';
}

export const VisualDesignPanel: React.FC<VisualDesignPanelProps> = ({
  projectId,
  projectName,
  onInitWorkspaceFromSynthesis,
  onSendFindingsToPlan,
  onErrorBanner,
  onStatusMessage,
}) => {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);

  const [textSize, setTextSize] = useState<'normal' | 'large'>('normal');
  const [includeLayoutRegions, setIncludeLayoutRegions] = useState(true);
  const [mediaResolution, setMediaResolution] = useState<'' | 'low' | 'medium' | 'high'>('');
  const [analysisFocus, setAnalysisFocus] = useState('');

  const [framework, setFramework] = useState<'html' | 'react'>('html');
  const [typescript, setTypescript] = useState(false);
  const [accessibilityTarget, setAccessibilityTarget] = useState<'AA' | 'AAA'>('AA');
  const [generationMode, setGenerationMode] = useState<'full_bundle' | 'component_library'>('full_bundle');
  const [componentPrefix, setComponentPrefix] = useState('Aether');
  const [customInstructions, setCustomInstructions] = useState('');

  const [busyOp, setBusyOp] = useState<'analyze' | 'synthesize' | 'init' | null>(null);
  const [inlineError, setInlineError] = useState<string | null>(null);

  const [analysis, setAnalysis] = useState<VisualAnalysisResponse | null>(null);
  const [acceptedRecTitles, setAcceptedRecTitles] = useState<Set<string>>(new Set());
  const [synthesis, setSynthesis] = useState<CodeSynthesisResponse | null>(null);
  const [inspectedFilePath, setInspectedFilePath] = useState<string | null>(null);

  const [workspaceNameInput, setWorkspaceNameInput] = useState('Design Vision Workspace');
  const [workspaceDescInput, setWorkspaceDescInput] = useState('');

  const reqSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      reqSeqRef.current += 1;
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (!selectedFile || typeof URL.createObjectURL !== 'function') {
      setPreviewUrl(null);
      return undefined;
    }
    const url = URL.createObjectURL(selectedFile);
    setPreviewUrl(url);
    return () => {
      if (typeof URL.revokeObjectURL === 'function') {
        URL.revokeObjectURL(url);
      }
    };
  }, [selectedFile]);

  const cancelActive = () => {
    reqSeqRef.current += 1;
    abortRef.current?.abort();
    abortRef.current = null;
    setBusyOp(null);
    onStatusMessage('Cancelled visual intelligence request.');
  };

  const handleAnalyzeDesign = async () => {
    if (busyOp) return;
    if (!selectedFile) {
      setInlineError('Upload a PNG, JPEG, or WEBP screenshot to analyze.');
      return;
    }
    if (typeof workspaceClient.analyzeDesign !== 'function') {
      setInlineError('Visual analysis client method is unavailable.');
      return;
    }

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const seq = ++reqSeqRef.current;

    setBusyOp('analyze');
    setInlineError(null);

    try {
      const formData = new FormData();
      formData.append('file', selectedFile);
      formData.append('text_size', textSize);
      formData.append('include_layout_regions', String(includeLayoutRegions));
      if (analysisFocus.trim()) {
        formData.append('analysis_focus', analysisFocus.trim());
      }
      if (mediaResolution) {
        formData.append('media_resolution', mediaResolution);
      }

      const res = await workspaceClient.analyzeDesign(formData, { signal: controller.signal });
      if (!mountedRef.current || controller.signal.aborted || seq !== reqSeqRef.current) return;

      setAnalysis(res);
      setAcceptedRecTitles(new Set(res.recommendations.map((r) => r.title)));
      onStatusMessage(
        `Visual analysis complete (WCAG score ${res.accessibility_score}/100, ${res.recommendations.length} recommendation(s))`
      );
    } catch (err) {
      if (!mountedRef.current || controller.signal.aborted || isAbortError(err) || seq !== reqSeqRef.current) {
        return;
      }
      const msg = formatVisualError(err);
      setInlineError(msg);
      onErrorBanner(msg);
    } finally {
      if (mountedRef.current && seq === reqSeqRef.current) {
        setBusyOp(null);
      }
    }
  };

  const handleSynthesizePreview = async () => {
    if (busyOp) return;
    if (!selectedFile) {
      setInlineError('Upload a PNG, JPEG, or WEBP screenshot to synthesize code.');
      return;
    }
    if (typeof workspaceClient.synthesizeCode !== 'function') {
      setInlineError('Code synthesis preview client method is unavailable.');
      return;
    }

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const seq = ++reqSeqRef.current;

    setBusyOp('synthesize');
    setInlineError(null);

    try {
      const formData = new FormData();
      formData.append('file', selectedFile);
      formData.append('framework', framework);
      formData.append('styling_system', 'tailwind');
      formData.append('typescript', framework === 'html' ? 'false' : String(typescript));
      formData.append('accessibility_target', accessibilityTarget);
      formData.append('generation_mode', generationMode);
      formData.append('component_prefix', componentPrefix.trim() || 'Aether');
      formData.append('responsive_breakpoints', JSON.stringify(['mobile', 'tablet', 'desktop']));
      formData.append('text_size', textSize);
      formData.append('include_layout_regions', String(includeLayoutRegions));
      if (analysisFocus.trim()) {
        formData.append('analysis_focus', analysisFocus.trim());
      }
      if (mediaResolution) {
        formData.append('media_resolution', mediaResolution);
      }
      if (customInstructions.trim()) {
        formData.append('custom_instructions', customInstructions.trim());
      }
      for (const title of acceptedRecTitles) {
        formData.append('accepted_recommendation_titles', title);
      }

      const res = await workspaceClient.synthesizeCode(formData, { signal: controller.signal });
      if (!mountedRef.current || controller.signal.aborted || seq !== reqSeqRef.current) return;

      setSynthesis(res);
      setInspectedFilePath(res.files[0]?.path ?? null);
      onStatusMessage(
        `Synthesized ${res.files.length} file(s) for review (${res.validation.passed ? 'validation passed' : 'validation failed'})`
      );
    } catch (err) {
      if (!mountedRef.current || controller.signal.aborted || isAbortError(err) || seq !== reqSeqRef.current) {
        return;
      }
      const msg = formatVisualError(err);
      setInlineError(msg);
      onErrorBanner(msg);
    } finally {
      if (mountedRef.current && seq === reqSeqRef.current) {
        setBusyOp(null);
      }
    }
  };

  const handleInitReviewedWorkspace = async () => {
    if (!synthesis || busyOp) return;
    const trimmed = workspaceNameInput.trim();
    if (!trimmed) {
      setInlineError('Enter a project name before initializing a workspace.');
      return;
    }
    setBusyOp('init');
    setInlineError(null);
    try {
      await onInitWorkspaceFromSynthesis({
        project_name: trimmed,
        description: workspaceDescInput.trim(),
        synthesis_result: synthesis as unknown as Record<string, unknown>,
      });
    } catch (err) {
      const msg = formatVisualError(err);
      setInlineError(msg);
      onErrorBanner(msg);
    } finally {
      if (mountedRef.current) {
        setBusyOp(null);
      }
    }
  };

  const handleSendToActivePlan = () => {
    if (!analysis && !synthesis) return;
    const recs = analysis
      ? analysis.recommendations.filter((r) => acceptedRecTitles.has(r.title))
      : synthesis?.analysis_summary.recommendations ?? [];
    const safePalette = analysis?.auto_fixed_palette ?? synthesis?.analysis_summary.auto_fixed_palette ?? [];
    const score = analysis?.accessibility_score ?? synthesis?.analysis_summary.accessibility_score ?? null;

    const lines: string[] = [
      `Apply visual design findings${score !== null ? ` (WCAG score ${score}/100)` : ''}:`,
    ];
    for (const r of recs.slice(0, 5)) {
      lines.push(`- ${r.title}: ${r.suggested_improvement}`);
    }
    if (safePalette.length > 0) {
      lines.push(`- Align accessible color tokens near: ${safePalette.slice(0, 4).join(', ')}.`);
    }
    if (customInstructions.trim()) {
      lines.push(`- Extra guidance: ${customInstructions.trim()}`);
    }
    onSendFindingsToPlan(lines.join('\n').slice(0, 780));
  };

  const inspectedFile = synthesis?.files.find((f) => f.path === inspectedFilePath) ?? synthesis?.files[0] ?? null;
  const inspectedTrace =
    inspectedFile && synthesis
      ? synthesis.traceability.find((t) => t.file_path === inspectedFile.path) ?? null
      : null;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', fontSize: '12px' }} data-testid="visual-design-panel">
      <div
        style={{
          padding: '10px',
          borderRadius: '6px',
          border: '1px solid var(--border-subtle)',
          background: 'var(--bg-surface)',
          display: 'flex',
          flexDirection: 'column',
          gap: '8px',
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '6px' }}>
          <strong>Design &amp; Visual Intelligence Lab</strong>
          {busyOp && busyOp !== 'init' && (
            <button
              type="button"
              className="ws-btn"
              style={{ padding: '2px 7px', fontSize: '11px' }}
              onClick={cancelActive}
            >
              <Ban size={11} aria-hidden="true" />
              Cancel Vision Request
            </button>
          )}
        </div>

        <label className="ws-form-row">
          <span>Upload UI Screenshot (PNG, JPEG, WEBP)</span>
          <input
            type="file"
            className="ws-input"
            aria-label="Design screenshot upload"
            accept="image/png,image/jpeg,image/webp"
            disabled={Boolean(busyOp)}
            onChange={(e) => {
              const file = e.target.files?.[0] ?? null;
              setSelectedFile(file);
              setAnalysis(null);
              setSynthesis(null);
              setInlineError(null);
            }}
          />
        </label>

        {previewUrl && (
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <img
              src={previewUrl}
              alt="Uploaded design preview"
              style={{
                maxHeight: '72px',
                maxWidth: '120px',
                borderRadius: '4px',
                border: '1px solid var(--border-strong)',
                objectFit: 'contain',
                background: '#0b0f17',
              }}
            />
            <span style={{ color: 'var(--text-secondary)', fontSize: '11px' }}>
              {selectedFile?.name} ({selectedFile ? `${(selectedFile.size / 1024).toFixed(1)} KB` : ''})
            </span>
          </div>
        )}

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
          <label className="ws-form-row">
            <span>WCAG Text Size</span>
            <select
              aria-label="WCAG text size"
              className="ws-select"
              value={textSize}
              disabled={Boolean(busyOp)}
              onChange={(e) => setTextSize(e.target.value as 'normal' | 'large')}
            >
              <option value="normal">Normal Text (4.5:1 AA)</option>
              <option value="large">Large Text (3.0:1 AA)</option>
            </select>
          </label>

          <label className="ws-form-row">
            <span>Media Resolution</span>
            <select
              aria-label="Media resolution"
              className="ws-select"
              value={mediaResolution}
              disabled={Boolean(busyOp)}
              onChange={(e) => setMediaResolution(e.target.value as '' | 'low' | 'medium' | 'high')}
            >
              <option value="">Default</option>
              <option value="low">Low</option>
              <option value="medium">Medium</option>
              <option value="high">High</option>
            </select>
          </label>
        </div>

        <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
          <input
            type="text"
            className="ws-input"
            style={{ flex: 1, minWidth: '160px' }}
            aria-label="Visual analysis focus"
            placeholder="Optional focus (e.g. hero contrast, card spacing)..."
            maxLength={200}
            value={analysisFocus}
            disabled={Boolean(busyOp)}
            onChange={(e) => setAnalysisFocus(e.target.value)}
          />
          <label style={{ display: 'inline-flex', alignItems: 'center', gap: '5px', fontSize: '11px' }}>
            <input
              type="checkbox"
              checked={includeLayoutRegions}
              disabled={Boolean(busyOp)}
              onChange={(e) => setIncludeLayoutRegions(e.target.checked)}
            />
            <span>Layout regions</span>
          </label>
        </div>

        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', justifyContent: 'flex-end' }}>
          <button
            type="button"
            className="ws-btn ws-btn-primary"
            disabled={!selectedFile || Boolean(busyOp)}
            onClick={() => {
              void handleAnalyzeDesign();
            }}
          >
            <Eye size={12} aria-hidden="true" />
            {busyOp === 'analyze' ? 'Analyzing...' : 'Analyze Design'}
          </button>
          <button
            type="button"
            className="ws-btn"
            disabled={!selectedFile || Boolean(busyOp)}
            onClick={() => {
              void handleSynthesizePreview();
            }}
          >
            <Sparkles size={12} aria-hidden="true" />
            {busyOp === 'synthesize' ? 'Synthesizing...' : 'Generate Reviewable Code'}
          </button>
        </div>
      </div>

      {inlineError && (
        <div
          style={{
            padding: '8px 10px',
            borderRadius: '6px',
            border: '1px solid rgba(248, 113, 113, 0.5)',
            background: 'rgba(248, 113, 113, 0.1)',
            color: '#fecaca',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: '8px',
          }}
        >
          <span>{inlineError}</span>
          <button
            type="button"
            className="ws-btn"
            style={{ padding: '2px 7px', fontSize: '11px' }}
            onClick={() => {
              setInlineError(null);
              if (selectedFile) void handleAnalyzeDesign();
            }}
          >
            <RefreshCw size={11} aria-hidden="true" />
            Retry
          </button>
        </div>
      )}

      {/* Visual Intelligence & Accessibility Results */}
      {analysis && (
        <div
          data-testid="visual-analysis-results"
          style={{
            padding: '10px',
            borderRadius: '6px',
            border: '1px solid var(--border-subtle)',
            background: 'var(--bg-surface)',
            display: 'flex',
            flexDirection: 'column',
            gap: '10px',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '6px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
              <span
                className={
                  analysis.accessibility_score >= 80
                    ? 'ws-badge ws-badge-ok'
                    : analysis.accessibility_score >= 55
                      ? 'ws-badge ws-badge-warn'
                      : 'ws-badge ws-badge-err'
                }
                data-testid="visual-wcag-score"
              >
                WCAG Score: {analysis.accessibility_score}/100
              </span>
              <span className="ws-badge">
                {analysis.provider_metadata.execution_mode} · {analysis.provider_metadata.model_used}
              </span>
              <span className="ws-badge">
                {analysis.layout_regions.length} layout region(s)
              </span>
              <span className="ws-badge">
                {analysis.component_observations.length} component(s)
              </span>
            </div>

            {projectId && (
              <button
                type="button"
                className="ws-btn"
                onClick={handleSendToActivePlan}
                title={`Send accepted findings as a multi-file change plan for ${projectName ?? projectId}`}
              >
                <GitCompare size={12} aria-hidden="true" />
                Apply Findings to Active Plan
              </button>
            )}
          </div>

          <div style={{ color: 'var(--text-secondary)', fontSize: '11px' }}>
            <strong>Methodology:</strong> {analysis.accessibility_score_methodology}
          </div>

          {/* Dominant Palette + Auto-Fixed Palette */}
          <div>
            <strong>Dominant Colors &amp; WCAG Auto-Fix Palette:</strong>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', marginTop: '6px' }}>
              {analysis.dominant_colors.map((c) => (
                <span
                  key={c.hex}
                  className="ws-badge"
                  style={{ display: 'inline-flex', alignItems: 'center', gap: '5px' }}
                  title={`Luminance ${c.luminance.toFixed(2)} · RGB(${c.rgb.join(', ')})`}
                >
                  <span
                    style={{
                      width: '10px',
                      height: '10px',
                      borderRadius: '2px',
                      backgroundColor: c.hex,
                      border: '1px solid rgba(255,255,255,0.25)',
                    }}
                  />
                  {c.hex} ({c.coverage_pct.toFixed(0)}%)
                </span>
              ))}
              {analysis.auto_fixed_palette.map((hex) => (
                <span key={`fix-${hex}`} className="ws-badge ws-badge-ok" title="Auto-fixed WCAG candidate">
                  <span
                    style={{
                      width: '10px',
                      height: '10px',
                      borderRadius: '2px',
                      backgroundColor: hex,
                      marginRight: '4px',
                      border: '1px solid rgba(255,255,255,0.25)',
                    }}
                  />
                  safe: {hex}
                </span>
              ))}
            </div>
          </div>

          {/* Contrast Pairs */}
          {analysis.contrast_pairs.length > 0 && (
            <div>
              <strong>Evaluated Contrast Pairs:</strong>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', marginTop: '4px' }}>
                {analysis.contrast_pairs.slice(0, 6).map((pair, idx) => (
                  <span
                    key={`${pair.fg}-${pair.bg}-${idx}`}
                    className={pair.wcag_aa ? 'ws-badge ws-badge-ok' : 'ws-badge ws-badge-err'}
                  >
                    {pair.fg}/{pair.bg} · {pair.ratio.toFixed(2)}:1 {pair.wcag_aaa ? 'AAA' : pair.wcag_aa ? 'AA' : 'Fail'}
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* Layout & Typography Interpretation */}
          <div style={{ padding: '8px', borderRadius: '4px', background: 'var(--bg-canvas)', border: '1px solid var(--border-subtle)' }}>
            <div>
              <strong>Layout ({analysis.layout_interpretation.visual_density} density):</strong>{' '}
              <span style={{ color: 'var(--text-secondary)' }}>{analysis.layout_interpretation.composition_summary}</span>
            </div>
            <div style={{ marginTop: '4px', color: 'var(--text-secondary)', fontSize: '11px' }}>
              <strong>Typography:</strong> {analysis.layout_interpretation.typography_characteristics} ·{' '}
              <strong>Spacing:</strong> {analysis.layout_interpretation.spacing_and_alignment}
            </div>
          </div>

          {/* Observations & Components */}
          {analysis.visual_observations.length > 0 && (
            <div>
              <strong>Visual Observations ({analysis.visual_observations.length}):</strong>
              <ul style={{ margin: '4px 0 0', paddingLeft: '18px', color: 'var(--text-secondary)' }}>
                {analysis.visual_observations.slice(0, 6).map((obs, idx) => (
                  <li key={idx} style={{ marginBottom: '3px' }}>
                    <code>[{obs.provenance}:{obs.confidence.band}]</code> {obs.observation}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Recommendations (Selectable for Code Synthesis) */}
          {analysis.recommendations.length > 0 && (
            <div>
              <strong>Recommendations (select items to guide Code Synthesis / Active Plan):</strong>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', marginTop: '6px' }}>
                {analysis.recommendations.map((rec) => {
                  const checked = acceptedRecTitles.has(rec.title);
                  return (
                    <label
                      key={rec.title}
                      style={{
                        display: 'flex',
                        flexDirection: 'column',
                        gap: '3px',
                        padding: '7px',
                        borderRadius: '4px',
                        border: '1px solid var(--border-subtle)',
                        background: 'var(--bg-canvas)',
                        cursor: 'pointer',
                      }}
                    >
                      <span style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '6px' }}>
                        <span style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={(ev) => {
                              setAcceptedRecTitles((prev) => {
                                const next = new Set(prev);
                                if (ev.target.checked) next.add(rec.title);
                                else next.delete(rec.title);
                                return next;
                              });
                            }}
                          />
                          <strong>{rec.title}</strong>
                        </span>
                        <span className={rec.priority === 'critical' || rec.priority === 'high' ? 'ws-badge ws-badge-err' : 'ws-badge'}>
                          {rec.priority} · {rec.category}
                        </span>
                      </span>
                      <span style={{ color: 'var(--text-secondary)', fontSize: '11px' }}>
                        {rec.suggested_improvement}
                      </span>
                    </label>
                  );
                })}
              </div>
            </div>
          )}

          {analysis.uncertain_findings.length > 0 && (
            <div style={{ color: 'var(--warning)', fontSize: '11px' }}>
              <strong>Uncertain / Limitations:</strong> {analysis.uncertain_findings.slice(0, 3).join(' · ')}
            </div>
          )}
        </div>
      )}

      {/* Synthesis Target Settings */}
      <div
        style={{
          padding: '10px',
          borderRadius: '6px',
          border: '1px solid var(--border-subtle)',
          background: 'var(--bg-surface)',
          display: 'flex',
          flexDirection: 'column',
          gap: '8px',
        }}
      >
        <strong style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
          <Layers size={13} aria-hidden="true" />
          Design-to-Code Synthesis Options
        </strong>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
          <label className="ws-form-row">
            <span>Target Framework</span>
            <select
              aria-label="Synthesis target framework"
              className="ws-select"
              value={framework}
              disabled={Boolean(busyOp)}
              onChange={(e) => {
                const next = e.target.value as 'html' | 'react';
                setFramework(next);
                if (next === 'html') setTypescript(false);
              }}
            >
              <option value="html">HTML5 + Tailwind (Previewable)</option>
              <option value="react">React TSX (Component Bundle)</option>
            </select>
          </label>
          <label className="ws-form-row">
            <span>Accessibility Target</span>
            <select
              aria-label="Synthesis accessibility target"
              className="ws-select"
              value={accessibilityTarget}
              disabled={Boolean(busyOp)}
              onChange={(e) => setAccessibilityTarget(e.target.value as 'AA' | 'AAA')}
            >
              <option value="AA">WCAG AA (4.5:1)</option>
              <option value="AAA">WCAG AAA (7.0:1)</option>
            </select>
          </label>
          <label className="ws-form-row">
            <span>Generation Mode</span>
            <select
              aria-label="Synthesis generation mode"
              className="ws-select"
              value={generationMode}
              disabled={Boolean(busyOp)}
              onChange={(e) => setGenerationMode(e.target.value as 'full_bundle' | 'component_library')}
            >
              <option value="full_bundle">Full Bundle</option>
              <option value="component_library">Component Library</option>
            </select>
          </label>
          <label className="ws-form-row">
            <span>Component Prefix</span>
            <input
              type="text"
              className="ws-input"
              aria-label="Component prefix"
              maxLength={24}
              value={componentPrefix}
              disabled={Boolean(busyOp)}
              onChange={(e) => setComponentPrefix(e.target.value)}
            />
          </label>
        </div>
        <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
          <input
            type="text"
            className="ws-input"
            style={{ flex: 1, minWidth: '160px' }}
            aria-label="Synthesis custom instructions"
            placeholder="Optional custom instructions (e.g. Preserve semantic cards & dark contrast)..."
            maxLength={500}
            value={customInstructions}
            disabled={Boolean(busyOp)}
            onChange={(e) => setCustomInstructions(e.target.value)}
          />
          {framework === 'react' && (
            <label style={{ display: 'inline-flex', alignItems: 'center', gap: '5px', fontSize: '11px' }}>
              <input
                type="checkbox"
                checked={typescript}
                disabled={Boolean(busyOp)}
                onChange={(e) => setTypescript(e.target.checked)}
              />
              <span>TypeScript</span>
            </label>
          )}
        </div>
      </div>

      {/* Reviewable Synthesis Output (Before Workspace Init) */}
      {synthesis && (
        <div
          data-testid="reviewable-synthesis-bundle"
          style={{
            padding: '10px',
            borderRadius: '6px',
            border: '1px solid var(--border-subtle)',
            background: 'var(--bg-surface)',
            display: 'flex',
            flexDirection: 'column',
            gap: '10px',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '6px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
              <span className={synthesis.validation.passed ? 'ws-badge ws-badge-ok' : 'ws-badge ws-badge-err'}>
                <ShieldCheck size={11} aria-hidden="true" style={{ marginRight: '4px' }} />
                Static Validation: {synthesis.validation.passed ? 'Passed' : 'Failed'}
              </span>
              <span className="ws-badge">
                Deterministic: {synthesis.quality.deterministic_checks_passed}/{synthesis.quality.deterministic_checks_total}
              </span>
              <span className="ws-badge">
                IR Adherence: {synthesis.quality.ir_token_adherence_pct.toFixed(0)}%
              </span>
              <span className="ws-badge">
                Traceability: {synthesis.quality.evidence_traceability_coverage_pct.toFixed(0)}%
              </span>
            </div>
            <span className="ws-badge">execution_performed: false</span>
          </div>

          <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
            {synthesis.files.map((f) => (
              <button
                key={f.path}
                type="button"
                className={inspectedFile?.path === f.path ? 'ws-btn ws-btn-primary' : 'ws-btn'}
                style={{ padding: '3px 8px', fontSize: '11px' }}
                onClick={() => setInspectedFilePath(f.path)}
              >
                {f.path} ({f.byte_size}B · {f.validation_status})
              </button>
            ))}
          </div>

          {inspectedFile && (
            <div>
              {inspectedTrace && (
                <div style={{ fontSize: '11px', color: 'var(--text-secondary)', marginBottom: '4px' }}>
                  <strong>Traceability:</strong> {inspectedTrace.ir_node_ids.length} IR node(s),{' '}
                  {inspectedTrace.evidence_references.length} evidence ref(s),{' '}
                  {inspectedTrace.assumption_ids.length} assumption(s) · provenance: {inspectedTrace.provenance}
                </div>
              )}
              <pre
                style={{
                  margin: 0,
                  padding: '8px',
                  borderRadius: '4px',
                  background: 'var(--bg-canvas)',
                  border: '1px solid var(--border-subtle)',
                  maxHeight: '180px',
                  overflow: 'auto',
                  fontSize: '11px',
                  color: 'var(--text-secondary)',
                }}
              >
                {inspectedFile.source_code}
              </pre>
            </div>
          )}

          {synthesis.assumptions.length > 0 && (
            <div style={{ fontSize: '11px', color: 'var(--text-secondary)' }}>
              <strong>Assumptions ({synthesis.assumptions.length}):</strong>{' '}
              {synthesis.assumptions.slice(0, 3).map((a) => `${a.assumption_id}: ${a.description}`).join(' · ')}
            </div>
          )}

          <div
            style={{
              padding: '8px',
              borderRadius: '4px',
              background: 'var(--bg-canvas)',
              border: '1px solid var(--border-subtle)',
              display: 'flex',
              flexDirection: 'column',
              gap: '6px',
            }}
          >
            <strong>Commit Reviewed Bundle to New Workspace</strong>
            <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
              <input
                type="text"
                className="ws-input"
                style={{ flex: 1, minWidth: '140px' }}
                aria-label="Reviewed workspace name"
                maxLength={80}
                value={workspaceNameInput}
                onChange={(e) => setWorkspaceNameInput(e.target.value)}
              />
              <input
                type="text"
                className="ws-input"
                style={{ flex: 1, minWidth: '140px' }}
                aria-label="Reviewed workspace description"
                placeholder="Optional description..."
                maxLength={240}
                value={workspaceDescInput}
                onChange={(e) => setWorkspaceDescInput(e.target.value)}
              />
              <button
                type="button"
                className="ws-btn ws-btn-primary"
                disabled={Boolean(busyOp) || !synthesis.validation.passed}
                onClick={() => {
                  void handleInitReviewedWorkspace();
                }}
              >
                <FolderPlus size={12} aria-hidden="true" />
                {busyOp === 'init' ? 'Initializing...' : 'Initialize Reviewed Workspace'}
              </button>
              {projectId && (
                <button
                  type="button"
                  className="ws-btn"
                  disabled={Boolean(busyOp)}
                  onClick={handleSendToActivePlan}
                >
                  <CheckCircle2 size={12} aria-hidden="true" />
                  Send to Active Workspace Plan
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
