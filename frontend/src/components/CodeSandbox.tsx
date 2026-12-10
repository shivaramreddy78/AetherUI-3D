import React, { useMemo, useState } from 'react';
import { Check, Copy, Download, Eye } from 'lucide-react';

type Viewport = 'desktop' | 'tablet' | 'mobile';

interface CodeSandboxProps {
  code: string | null;
}

const viewportWidths: Record<Viewport, number> = {
  desktop: 1280,
  tablet: 768,
  mobile: 375,
};

export const CodeSandbox: React.FC<CodeSandboxProps> = ({ code }) => {
  const [viewport, setViewport] = useState<Viewport>('desktop');
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState<string | null>(null);
  const previewCode = useMemo(() => {
    if (!code) return null;
    const parsedDocument = new DOMParser().parseFromString(code, 'text/html');
    parsedDocument.querySelectorAll('script').forEach((script) => script.remove());
    return `<!doctype html>\n${parsedDocument.documentElement.outerHTML}`;
  }, [code]);

  const copyCode = async () => {
    if (!code) return;
    setCopyError(null);
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopyError('Clipboard access is unavailable in this browser.');
    }
  };

  const downloadCode = () => {
    if (!code) return;
    const blob = new Blob([code], { type: 'text/html;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = 'aetherui-generated.html';
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  return (
    <section className="srs-code-panel" aria-label="Generated code preview">
      <div className="srs-code-header">
        <div className="srs-panel-title">
          <span className="srs-panel-icon"><Eye size={16} aria-hidden="true" /></span>
          <div><strong>Responsive sandbox</strong><small>Sandboxed HTML preview</small></div>
        </div>
        <div className="srs-code-actions">
          {(['desktop', 'tablet', 'mobile'] as const).map((size) => (
            <button
              type="button"
              key={size}
              className={viewport === size ? 'is-selected' : ''}
              aria-pressed={viewport === size}
              aria-label={`${size} ${viewportWidths[size]}px preview`}
              onClick={() => setViewport(size)}
            >
              {size === 'desktop' ? '1280' : size === 'tablet' ? '768' : '375'}
            </button>
          ))}
          <button type="button" disabled={!code} aria-label={copied ? 'HTML copied' : 'Copy generated HTML'} onClick={() => void copyCode()}>
            {copied ? <Check size={14} /> : <Copy size={14} />}
          </button>
          <button type="button" disabled={!code} aria-label="Download generated HTML" onClick={downloadCode}>
            <Download size={14} />
          </button>
        </div>
      </div>
      <div className="srs-preview-frame-wrap">
        {code ? (
          <iframe
            title="Generated responsive page preview"
            className="srs-preview-frame"
            sandbox=""
            srcDoc={previewCode ?? ''}
            style={{ width: `${viewportWidths[viewport]}px` }}
          />
        ) : (
          <div className="srs-code-empty">Generated HTML will appear here after analysis.</div>
        )}
      </div>
      <p className="srs-sandbox-note">Sandbox scripts and forms are disabled to keep generated content isolated.</p>
      {copyError && <p className="srs-inline-error" role="alert">{copyError}</p>}
    </section>
  );
};
