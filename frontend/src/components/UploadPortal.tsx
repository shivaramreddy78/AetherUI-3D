import React, { useRef, useState } from 'react';
import { ImagePlus, ScanLine, Upload } from 'lucide-react';

interface UploadPortalProps {
  busy: boolean;
  onChoose: (file: File) => void;
  onAnalyze: () => void;
  hasFile: boolean;
  sketchMode: boolean;
  onSketchModeChange: (enabled: boolean) => void;
}

function makeSample(label: string, mobile: boolean): Promise<File> {
  const canvas = document.createElement('canvas');
  canvas.width = mobile ? 375 : 960;
  canvas.height = mobile ? 812 : 600;
  const ctx = canvas.getContext('2d');
  if (!ctx) return Promise.reject(new Error('Canvas is unavailable in this browser.'));
  ctx.fillStyle = '#080d19';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = '#101a2d';
  ctx.fillRect(0, 0, canvas.width, mobile ? 62 : 76);
  ctx.fillStyle = '#00f0ff';
  ctx.font = 'bold 18px system-ui';
  ctx.fillText('AETHERUI', 28, mobile ? 39 : 47);
  ctx.fillStyle = '#f1f5f9';
  ctx.font = `bold ${mobile ? 30 : 42}px system-ui`;
  ctx.fillText(mobile ? 'Your next idea.' : label, 36, mobile ? 142 : 190);
  ctx.fillStyle = '#94a3b8';
  ctx.font = '17px system-ui';
  ctx.fillText('Design, explore and build with clarity.', 38, mobile ? 184 : 232);
  const cardY = mobile ? 235 : 286;
  const cardW = mobile ? 315 : 410;
  ctx.fillStyle = '#131f34';
  ctx.fillRect(32, cardY, cardW, mobile ? 220 : 220);
  ctx.strokeStyle = '#253b54';
  ctx.strokeRect(32, cardY, cardW, mobile ? 220 : 220);
  ctx.fillStyle = '#8b5cf6';
  ctx.fillRect(54, cardY + 28, 62, 62);
  ctx.fillStyle = '#e2e8f0';
  ctx.fillRect(138, cardY + 38, mobile ? 150 : 220, 12);
  ctx.fillStyle = '#64748b';
  ctx.fillRect(138, cardY + 61, mobile ? 120 : 180, 8);
  ctx.fillStyle = '#00aebd';
  ctx.fillRect(54, cardY + 128, mobile ? 265 : 320, 38);
  ctx.fillStyle = '#07111c';
  ctx.font = 'bold 14px system-ui';
  ctx.fillText('EXPLORE DESIGN', 66, cardY + 153);
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (!blob) {
        reject(new Error('Could not generate the sample image.'));
        return;
      }
      resolve(new File([blob], `${label.toLowerCase().replaceAll(' ', '-')}.png`, { type: 'image/png' }));
    }, 'image/png');
  });
}

export const UploadPortal: React.FC<UploadPortalProps> = ({
  busy,
  onChoose,
  onAnalyze,
  hasFile,
  sketchMode,
  onSketchModeChange,
}) => {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [sampleError, setSampleError] = useState<string | null>(null);

  const accept = (file?: File) => {
    if (file) {
      setSampleError(null);
      onChoose(file);
    }
  };

  const loadSample = async (label: string, mobile: boolean) => {
    setSampleError(null);
    try {
      accept(await makeSample(label, mobile));
    } catch {
      setSampleError('Could not generate the sample image in this browser.');
    }
  };

  return (
    <section className="srs-upload-panel" aria-label="Screenshot upload">
      <div className="srs-panel-title">
        <span className="srs-panel-icon"><ScanLine size={16} aria-hidden="true" /></span>
        <div><strong>Image ingestion</strong><small>PNG · JPG · WEBP · max 10 MB</small></div>
      </div>
      <button
        type="button"
        className={`srs-dropzone ${dragging ? 'is-dragging' : ''}`}
        disabled={busy}
        onClick={() => inputRef.current?.click()}
        onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          accept(event.dataTransfer.files[0]);
        }}
      >
        <span className="srs-upload-glyph"><Upload size={19} aria-hidden="true" /></span>
        <strong>Drop a screenshot or wireframe</strong>
        <span>or choose a file from your device</span>
      </button>
      <input
        ref={inputRef}
        className="srs-file-input"
        type="file"
        accept="image/png,image/jpeg,image/webp"
        aria-label="Choose screenshot image"
        onChange={(event) => accept(event.target.files?.[0])}
      />
      <div className="srs-sample-row">
        <span>Try a sample</span>
        <button type="button" disabled={busy} onClick={() => void loadSample('SaaS Dashboard', false)}>
          <ImagePlus size={13} aria-hidden="true" /> SaaS Dashboard
        </button>
        <button type="button" disabled={busy} onClick={() => void loadSample('Mobile Checkout', true)}>
          <ImagePlus size={13} aria-hidden="true" /> Mobile UI
        </button>
      </div>
      {sampleError && <p className="srs-inline-error" role="alert">{sampleError}</p>}
      <label className="srs-toggle-row">
        <span><strong>Sketch enhancement</strong><small>Adaptive thresholding for hand-drawn lines</small></span>
        <input
          type="checkbox"
          checked={sketchMode}
          disabled={busy}
          onChange={(event) => onSketchModeChange(event.target.checked)}
        />
      </label>
      <button type="button" className="srs-primary-button" disabled={!hasFile || busy} onClick={onAnalyze}>
        {busy ? <><span className="srs-spinner" /> Analyzing image…</> : <><ScanLine size={15} /> Analyze screenshot</>}
      </button>
    </section>
  );
};
