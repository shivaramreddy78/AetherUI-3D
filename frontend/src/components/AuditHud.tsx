import React from 'react';
import { AlertTriangle, Gauge, Layers, Palette } from 'lucide-react';
import type { SrsAnalysisResponse } from '../types/srs';

interface AuditHudProps {
  analysis: SrsAnalysisResponse | null;
}

export const AuditHud: React.FC<AuditHudProps> = ({ analysis }) => {
  if (!analysis) {
    return (
      <section className="srs-audit-panel" aria-label="Accessibility audit">
        <div className="srs-panel-title">
          <span className="srs-panel-icon"><Gauge size={16} aria-hidden="true" /></span>
          <div><strong>Accessibility telemetry</strong><small>Waiting for image analysis</small></div>
        </div>
        <div className="srs-audit-empty">Upload a screenshot to calculate its palette and WCAG contrast.</div>
      </section>
    );
  }

  const scoreColor = analysis.accessibility_score >= 80
    ? 'var(--srs-emerald)'
    : analysis.accessibility_score >= 50
      ? 'var(--srs-cyan)'
      : 'var(--srs-crimson)';

  return (
    <section className="srs-audit-panel" aria-label="Accessibility audit results">
      <div className="srs-panel-title">
        <span className="srs-panel-icon"><Gauge size={16} aria-hidden="true" /></span>
        <div><strong>Accessibility telemetry</strong><small>Deterministic WCAG 2.1 audit</small></div>
      </div>
      <div className="srs-score-row">
        <div
          className="srs-score-ring"
          style={{ '--score-angle': `${analysis.accessibility_score * 3.6}deg`, '--score-color': scoreColor } as React.CSSProperties}
          aria-label={`Accessibility score ${analysis.accessibility_score} out of 100`}
        >
          <strong>{analysis.accessibility_score}</strong><span>/ 100</span>
        </div>
        <div className="srs-score-copy">
          <strong>{analysis.accessibility_score >= 80 ? 'Strong palette contrast' : analysis.accessibility_score >= 50 ? 'Review contrast pairs' : 'Contrast needs attention'}</strong>
          <span>Processed in {analysis.processing_time_ms} ms</span>
        </div>
      </div>

      <div className="srs-audit-section">
        <h3><Palette size={13} aria-hidden="true" /> Dominant colors</h3>
        <div className="srs-color-grid">
          {analysis.dominant_colors.map((color) => (
            <div className="srs-color-chip" key={color.hex}>
              <span className="srs-color-swatch" style={{ backgroundColor: color.hex }} />
              <span><strong>{color.hex}</strong><small>{color.coverage_pct.toFixed(1)}% · L {color.luminance.toFixed(3)}</small></span>
            </div>
          ))}
        </div>
      </div>

      <div className="srs-audit-section">
        <h3><AlertTriangle size={13} aria-hidden="true" /> Contrast pairs</h3>
        <div className="srs-contrast-list">
          {analysis.contrast_pairs.map((pair, index) => (
            <div className="srs-contrast-row" key={`${pair.fg}-${pair.bg}-${index}`}>
              <span className="srs-contrast-colors">
                <i style={{ backgroundColor: pair.fg }} />
                <i style={{ backgroundColor: pair.bg }} />
              </span>
              <code>{pair.ratio.toFixed(2)}:1</code>
              <span className={pair.wcag_aa ? 'srs-pass' : 'srs-fail'}>{pair.wcag_aa ? 'AA pass' : 'AA fail'}</span>
              <span className={pair.wcag_aaa ? 'srs-pass' : 'srs-muted'}>{pair.wcag_aaa ? 'AAA' : '—'}</span>
            </div>
          ))}
        </div>
      </div>

      <div className="srs-audit-section">
        <h3><Palette size={13} aria-hidden="true" /> Remediated palette</h3>
        <div className="srs-fixed-palette">
          {analysis.auto_fixed_palette.map((color) => (
            <span key={color} title={color} style={{ backgroundColor: color }}><code>{color}</code></span>
          ))}
        </div>
      </div>

      <div className="srs-audit-section">
        <h3><Layers size={13} aria-hidden="true" /> Detected layers</h3>
        <div className="srs-component-list">
          {analysis.detected_components.map((component, index) => (
            <div key={`${component.type}-${index}`}><span>L{component.depth_layer}</span><strong>{component.label}</strong><small>{component.type}</small></div>
          ))}
        </div>
      </div>

      <div className="srs-audit-section">
        <h3><AlertTriangle size={13} aria-hidden="true" /> UX critique</h3>
        <ul className="srs-critique-list">
          {analysis.ux_critique.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}
        </ul>
      </div>
    </section>
  );
};
