import { withSessionSecurity } from './requestSecurity';
import type { SrsAnalysisResponse } from '../types/srs';

export class SrsApiError extends Error {
  constructor(
    readonly statusCode: number,
    message: string,
  ) {
    super(message);
    this.name = 'SrsApiError';
  }
}

export async function analyzeScreenshot(
  file: File,
  sketchMode: boolean,
  signal?: AbortSignal,
): Promise<SrsAnalysisResponse> {
  const body = new FormData();
  body.append('file', file);
  body.append('sketch_mode', String(sketchMode));

  const response = await fetch('/api/analyze', withSessionSecurity({
    method: 'POST',
    body,
    ...(signal ? { signal } : {}),
  }));
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const record = typeof payload === 'object' && payload !== null
      ? payload as Record<string, unknown>
      : {};
    const detail = typeof record.message === 'string'
      ? record.message
      : typeof record.detail === 'string'
        ? record.detail
        : 'Screenshot analysis failed. Please try again.';
    throw new SrsApiError(response.status, detail);
  }
  return payload as SrsAnalysisResponse;
}
