import React, { useEffect, useState } from 'react';
import { ArrowLeft, Sparkles } from 'lucide-react';
import { analyzeScreenshot, SrsApiError } from './api/srsClient';
import { AuditHud } from './components/AuditHud';
import { CodeSandbox } from './components/CodeSandbox';
import { SpatialStage } from './components/SpatialStage';
import { UploadPortal } from './components/UploadPortal';
import type { SrsAnalysisResponse } from './types/srs';

interface SpatialLabProps {
  onBack: () => void;
}

export const SpatialLab: React.FC<SpatialLabProps> = ({ onBack }) => {
  const [file, setFile] = useState<File | null>(null);
  const [imageUrl, setImageUrl] = useState<string | null>(null);
  const [analysis, setAnalysis] = useState<SrsAnalysisResponse | null>(null);
  const [sketchMode, setSketchMode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [rightTab, setRightTab] = useState<'audit' | 'code'>('audit');

  useEffect(() => () => {
    if (imageUrl) URL.revokeObjectURL(imageUrl);
  }, [imageUrl]);

  const chooseFile = (nextFile: File) => {
    setError(null);
    setAnalysis(null);
    const allowed = ['image/png', 'image/jpeg', 'image/webp'];
    if (!allowed.includes(nextFile.type)) {
      setError('Choose a PNG, JPEG, or WEBP image.');
      return;
    }
    if (nextFile.size > 10 * 1024 * 1024) {
      setError('Image exceeds the 10 MB upload limit.');
      return;
    }
    if (imageUrl) URL.revokeObjectURL(imageUrl);
    setFile(nextFile);
    setImageUrl(URL.createObjectURL(nextFile));
  };

  const runAnalysis = async () => {
    if (!file) return;
    setBusy(true);
    setError(null);
    const controller = new AbortController();
    try {
      const result = await analyzeScreenshot(file, sketchMode, controller.signal);
      setAnalysis(result);
      setRightTab('audit');
    } catch (requestError) {
      if (requestError instanceof SrsApiError) {
        setError(requestError.statusCode === 429
          ? 'Analysis is rate-limited. Wait briefly, then try again.'
          : requestError.message);
      } else {
        setError('Could not reach the analysis service. Check the connection and try again.');
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="srs-spatial-app">
      <header className="srs-topbar">
        <button type="button" className="srs-back-button" onClick={onBack}><ArrowLeft size={15} /> Workspace</button>
        <div className="srs-brand-lockup"><span><Sparkles size={15} /></span><strong>AETHERUI <i>3D</i></strong><small>SPATIAL OBSERVATORY</small></div>
        <div className={`srs-status-pill ${busy ? 'is-busy' : analysis ? 'is-ready' : ''}`}>
          <i /> {busy ? 'Analysis in progress' : analysis ? 'Analysis complete' : 'Awaiting screenshot'}
        </div>
      </header>

      <div className="srs-spatial-layout">
        <aside className="srs-left-rail">
          <UploadPortal
            busy={busy}
            onChoose={chooseFile}
            onAnalyze={() => void runAnalysis()}
            hasFile={Boolean(file)}
            sketchMode={sketchMode}
            onSketchModeChange={setSketchMode}
          />
          {file && <div className="srs-selected-file"><span>{file.name}</span><small>{(file.size / 1024).toFixed(0)} KB · {file.type.split('/')[1]?.toUpperCase()}</small></div>}
          {error && <div className="srs-error-callout" role="alert">{error}</div>}
        </aside>

        <section className="srs-center-workspace">
          <div className="srs-stage-heading">
            <div><span className="srs-eyebrow">MULTIMODAL UI LAB</span><h1>Spatial analysis</h1></div>
            <span className="srs-stage-hint">Orbit controls · Drag to inspect</span>
          </div>
          <SpatialStage imageUrl={imageUrl} analysis={analysis} processing={busy} />
          <div className="srs-center-footer">
            <span>CV / WCAG ENGINE <b>READY</b></span>
            <span>{analysis ? `${analysis.dominant_colors.length} palette nodes · ${analysis.detected_components.length} layers` : '6-cluster palette · WCAG 2.1'}</span>
          </div>
        </section>

        <aside className="srs-right-rail">
          <div className="srs-right-tabs" role="tablist" aria-label="Spatial analysis results">
            <button type="button" role="tab" aria-selected={rightTab === 'audit'} onClick={() => setRightTab('audit')}>Audit HUD</button>
            <button type="button" role="tab" aria-selected={rightTab === 'code'} onClick={() => setRightTab('code')}>Code sandbox</button>
          </div>
          {rightTab === 'audit' ? <AuditHud analysis={analysis} /> : <CodeSandbox code={analysis?.html_tailwind_code ?? null} />}
        </aside>
      </div>
    </main>
  );
};
