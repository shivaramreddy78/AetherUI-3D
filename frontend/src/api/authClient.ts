import { hasCsrfCookie, withSessionSecurity } from './requestSecurity';

export interface AuthUser {
  id: string;
  email: string;
  created_at_utc: string;
}

export class AuthApiError extends Error {
  constructor(
    readonly statusCode: number,
    message: string,
  ) {
    super(message);
    this.name = 'AuthApiError';
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/v1/auth${path}`, withSessionSecurity(init));
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const message =
      typeof payload === 'object' &&
      payload !== null &&
      'message' in payload &&
      typeof payload.message === 'string'
        ? payload.message
        : 'Authentication request failed. Please try again.';
    throw new AuthApiError(response.status, message);
  }
  return payload as T;
}

async function ensureCsrfCookie(): Promise<void> {
  if (!hasCsrfCookie()) {
    await request<{ csrf_token: string }>('/csrf');
  }
}

export const authClient = {
  async csrf(): Promise<void> {
    await request<{ csrf_token: string }>('/csrf');
  },

  async initializeSession(): Promise<AuthUser | null> {
    const user = await request<AuthUser | null>('/session');
    if (user && hasCsrfCookie()) return user;
    if (!hasCsrfCookie()) {
      await this.csrf();
    }
    return null;
  },

  currentUser(): Promise<AuthUser> {
    return request<AuthUser>('/me');
  },

  async login(email: string, password: string): Promise<AuthUser> {
    await ensureCsrfCookie();
    return request<AuthUser>('/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    });
  },

  async signup(email: string, password: string): Promise<AuthUser> {
    await ensureCsrfCookie();
    return request<AuthUser>('/signup', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    });
  },

  async logout(): Promise<void> {
    await request<void>('/logout', { method: 'POST' });
  },
};
