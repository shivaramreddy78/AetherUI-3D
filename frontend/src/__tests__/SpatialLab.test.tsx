import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { analyzeScreenshot } from '../api/srsClient';
import { SpatialLab } from '../SpatialLab';

vi.mock('../api/srsClient', () => ({
  analyzeScreenshot: vi.fn(),
  SrsApiError: class SrsApiError extends Error {
    constructor(readonly statusCode: number, message: string) { super(message); }
  },
}));

vi.mock('../components/SpatialStage', () => ({
  SpatialStage: () => <div data-testid="spatial-stage" />,
}));

const analysis = {
  accessibility_score: 82,
  processing_time_ms: 185,
  dominant_colors: [{ hex: '#0F172A', rgb: [15, 23, 42] as [number, number, number], luminance: 0.011, coverage_pct: 55 }],
  contrast_pairs: [{ fg: '#FFFFFF', bg: '#0F172A', ratio: 17.85, wcag_aa: true, wcag_aaa: true }],
  detected_components: [{ type: 'navbar', label: 'Top Navigation', depth_layer: 1 }],
  ux_critique: ['Measured contrast is above the WCAG AA threshold.'],
  auto_fixed_palette: ['#090D16', '#F8FAFC', '#00F0FF', '#8B5CF6'],
  html_tailwind_code: '<!doctype html><html><body><h1>Generated layout</h1><script src="https://cdn.tailwindcss.com"></script></body></html>',
};

describe('SpatialLab', () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('validates uploads, analyzes a screenshot, and shows the isolated responsive preview', async () => {
    const user = userEvent.setup();
    vi.mocked(analyzeScreenshot).mockResolvedValue(analysis);
    Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: vi.fn(() => 'blob:test-image') });
    Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: vi.fn() });
    render(<SpatialLab onBack={vi.fn()} />);

    const input = screen.getByLabelText('Choose screenshot image');
    fireEvent.change(input, {
      target: { files: [new File(['bad'], 'not-image.txt', { type: 'text/plain' })] },
    });
    expect(screen.getByRole('alert')).toHaveTextContent('Choose a PNG, JPEG, or WEBP image.');

    const image = new File(['image-bytes'], 'interface.png', { type: 'image/png' });
    fireEvent.change(input, { target: { files: [image] } });
    await user.click(screen.getByRole('button', { name: /Analyze screenshot/i }));

    await screen.findByText('Strong palette contrast');
    expect(analyzeScreenshot).toHaveBeenCalledWith(image, false, expect.any(AbortSignal));
    await user.click(screen.getByRole('tab', { name: 'Code sandbox' }));

    const preview = await screen.findByTitle('Generated responsive page preview');
    expect(preview).toHaveAttribute('sandbox', '');
    expect(preview.getAttribute('srcdoc')).not.toContain('<script');
    await user.click(screen.getByRole('button', { name: 'tablet 768px preview' }));
    expect(preview).toHaveStyle({ width: '768px' });
    await user.click(screen.getByRole('button', { name: 'mobile 375px preview' }));
    expect(preview).toHaveStyle({ width: '375px' });
    const anchorClick = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    await user.click(screen.getByRole('button', { name: 'Download generated HTML' }));
    expect(anchorClick).toHaveBeenCalled();
    expect(URL.createObjectURL).toHaveBeenCalledWith(expect.any(Blob));
    const downloadBlob = vi.mocked(URL.createObjectURL).mock.calls.at(-1)?.[0];
    expect(downloadBlob).toBeInstanceOf(Blob);
    if (!(downloadBlob instanceof Blob)) throw new Error('Generated HTML download did not create a Blob.');
    const downloadedHtml = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => typeof reader.result === 'string'
        ? resolve(reader.result)
        : reject(new Error('Could not read the generated HTML Blob.'));
      reader.onerror = () => reject(reader.error);
      reader.readAsText(downloadBlob);
    });
    expect(downloadedHtml).toBe(analysis.html_tailwind_code);
    expect(screen.getByRole('button', { name: 'Copy generated HTML' })).toBeEnabled();
    await waitFor(() => expect(preview.getAttribute('srcdoc')).toContain('<h1>Generated layout</h1>'));
  });
});
