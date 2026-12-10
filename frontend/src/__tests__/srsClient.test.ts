import { afterEach, describe, expect, it, vi } from 'vitest';
import { analyzeScreenshot } from '../api/srsClient';

describe('SRS screenshot analysis client', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    document.cookie = 'aether_csrf=; Max-Age=0; path=/';
  });

  it('posts the image and sketch mode with the session CSRF token', async () => {
    document.cookie = 'aether_csrf=spatial-csrf; path=/';
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({
        accessibility_score: 100,
        processing_time_ms: 10,
        dominant_colors: [],
        contrast_pairs: [],
        detected_components: [],
        ux_critique: [],
        auto_fixed_palette: [],
        html_tailwind_code: '<!doctype html>',
      }), { status: 200 }),
    );
    const file = new File(['image'], 'screen.png', { type: 'image/png' });

    await analyzeScreenshot(file, true);

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/analyze');
    expect(init?.method).toBe('POST');
    expect(new Headers(init?.headers).get('X-CSRF-Token')).toBe('spatial-csrf');
    expect(init?.body).toBeInstanceOf(FormData);
    expect((init?.body as FormData).get('file')).toBe(file);
    expect((init?.body as FormData).get('sketch_mode')).toBe('true');
  });
});
