import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { AuthUser } from '../api/authClient';
import { AuthApp } from '../AuthApp';

const authMocks = vi.hoisted(() => ({
  initializeSession: vi.fn(),
  currentUser: vi.fn(),
  login: vi.fn(),
  signup: vi.fn(),
  logout: vi.fn(),
}));

vi.mock('../api/authClient', async () => {
  const actual = await vi.importActual<typeof import('../api/authClient')>('../api/authClient');
  return {
    ...actual,
    authClient: authMocks,
  };
});

vi.mock('../App', () => ({
  App: ({ currentUser }: { currentUser: AuthUser }) => (
    <div>Authenticated dashboard for {currentUser.email}</div>
  ),
}));

const user: AuthUser = {
  id: 'user-id',
  email: 'developer@gmail.com',
  created_at_utc: '2025-01-01T00:00:00Z',
};

describe('AuthApp', () => {
  beforeEach(() => {
    authMocks.initializeSession.mockResolvedValue(null);
    authMocks.login.mockReset();
    authMocks.signup.mockReset();
    authMocks.logout.mockReset();
  });

  afterEach(() => {
    cleanup();
  });

  it('validates sign-up password length, toggles visibility, and enters the dashboard on success', async () => {
    const userActions = userEvent.setup();
    authMocks.signup.mockResolvedValue(user);
    render(<AuthApp initialPath="/signup" />);

    await screen.findByRole('heading', { name: 'Create your account' });
    const email = screen.getByLabelText('Gmail address');
    const password = screen.getByLabelText('Password');
    await userActions.type(email, 'developer@gmail.com');
    const confirmPassword = screen.getByLabelText('Confirm password');
    await userActions.type(password, 'short');
    await userActions.type(confirmPassword, 'short');
    expect(password).toHaveAttribute('type', 'password');
    await userActions.click(screen.getByRole('button', { name: 'Create account' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Password must be at least 8 characters.');
    expect(authMocks.signup).not.toHaveBeenCalled();

    await userActions.click(screen.getByRole('button', { name: 'Show password' }));
    expect(password).toHaveAttribute('type', 'text');
    expect(screen.getByRole('button', { name: 'Hide password' })).toHaveAttribute('aria-pressed', 'true');

    await userActions.clear(password);
    await userActions.clear(confirmPassword);
    await userActions.type(confirmPassword, 'A-Secure-Password-123!');
    await userActions.type(password, 'A-Secure-Password-123!');
    await userActions.click(screen.getByRole('button', { name: 'Create account' }));
    await screen.findByRole('heading', { name: 'Welcome back' });
    expect(screen.getByRole('status')).toHaveTextContent('Account created');

    expect(authMocks.signup).toHaveBeenCalledWith('developer@gmail.com', 'A-Secure-Password-123!');
  });

  it('explains that reset delivery is unavailable instead of pretending to send email', async () => {
    render(<AuthApp initialPath="/forgot-password" />);
    expect(
      await screen.findByText(/Password reset delivery is not configured for this server yet/i),
    ).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('No email will be sent from this page.');
  });

  it('routes between login and sign-up pages without a full reload', async () => {
    const userActions = userEvent.setup();
    render(<AuthApp initialPath="/login" />);

    await screen.findByRole('heading', { name: 'Welcome back' });
    await userActions.click(screen.getByRole('button', { name: 'Create an account' }));
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Create your account' })).toBeInTheDocument());
  });
});
