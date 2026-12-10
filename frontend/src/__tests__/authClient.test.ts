import { afterEach, describe, expect, it, vi } from 'vitest';
import { authClient } from '../api/authClient';

describe('authClient session initialization', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    document.cookie = 'aether_csrf=; Max-Age=0; path=/';
  });

  it('preserves the current session CSRF token instead of rotating it on reload', async () => {
    document.cookie = 'aether_csrf=session-csrf-token; path=/';
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          id: 'user-id',
          email: 'developer@example.com',
          created_at_utc: '2025-01-01T00:00:00Z',
        }),
        { status: 200 },
      ),
    );

    const user = await authClient.initializeSession();
    expect(user?.email).toBe('developer@example.com');
    expect(fetchMock).toHaveBeenCalledOnce();
    const [, init] = fetchMock.mock.calls[0];
    expect(new Headers(init?.headers).get('X-CSRF-Token')).toBe('session-csrf-token');
  });

  it('obtains an anonymous CSRF token after a signed-out session check', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      if (String(input).endsWith('/session')) {
        return new Response('null', { status: 200 });
      }
      document.cookie = 'aether_csrf=anonymous-csrf-token; path=/';
      return new Response(JSON.stringify({ csrf_token: 'anonymous-csrf-token' }), { status: 200 });
    });

    expect(await authClient.initializeSession()).toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(document.cookie).toContain('aether_csrf=anonymous-csrf-token');
  });

  it('bootstraps a CSRF token before login when logout cleared the cookie', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      if (String(input).endsWith('/csrf')) {
        document.cookie = 'aether_csrf=fresh-anonymous-token; path=/';
        return new Response(JSON.stringify({ csrf_token: 'fresh-anonymous-token' }), { status: 200 });
      }
      return new Response(
        JSON.stringify({
          id: 'user-id',
          email: 'developer@example.com',
          created_at_utc: '2025-01-01T00:00:00Z',
        }),
        { status: 200 },
      );
    });

    await authClient.login('developer@example.com', 'secure-password');

    expect(fetchMock).toHaveBeenCalledTimes(2);
    const [, init] = fetchMock.mock.calls[1];
    expect(new Headers(init?.headers).get('X-CSRF-Token')).toBe('fresh-anonymous-token');
  });
});
