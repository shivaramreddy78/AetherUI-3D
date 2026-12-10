function csrfCookie(): string | null {
  if (typeof document === 'undefined') return null;
  const entry = document.cookie
    .split('; ')
    .find((cookie) => cookie.startsWith('aether_csrf='));
  if (!entry) return null;
  return decodeURIComponent(entry.slice('aether_csrf='.length));
}

export function hasCsrfCookie(): boolean {
  return csrfCookie() !== null;
}

export function withSessionSecurity(init?: RequestInit): RequestInit {
  const headers = new Headers(init?.headers);
  const csrfToken = csrfCookie();
  if (csrfToken) headers.set('X-CSRF-Token', csrfToken);
  return {
    ...init,
    credentials: 'same-origin',
    headers,
  };
}

export function notifyIfSessionExpired(response: Response): void {
  if (response.status === 401 && typeof window !== 'undefined') {
    window.dispatchEvent(new Event('aether:unauthorized'));
  }
}
