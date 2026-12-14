import React, { useCallback, useEffect, useState } from 'react';
import { ArrowRight, Eye, EyeOff, KeyRound, LockKeyhole, Sparkles } from 'lucide-react';
import { AuthApiError, authClient, type AuthUser } from './api/authClient';
import { App } from './App';

type AuthPage = 'login' | 'signup' | 'forgot';

function pageForPath(path: string): AuthPage | null {
  if (path === '/login') return 'login';
  if (path === '/signup') return 'signup';
  if (path === '/forgot-password') return 'forgot';
  return null;
}

function authErrorMessage(error: unknown): string {
  if (error instanceof AuthApiError) {
    if (error.statusCode === 429) return 'Too many attempts. Please wait a little before trying again.';
    return error.message;
  }
  return 'Unable to reach AetherUI. Check your connection and try again.';
}

interface AuthFormProps {
  page: Exclude<AuthPage, 'forgot'>;
  onNavigate: (path: string) => void;
  onAuthenticated: (user: AuthUser) => void;
  onSignupSuccess: (email: string) => void;
  notice?: string | null;
}

function validateSignupPassword(password: string): string | null {
  if (password.length < 8) return 'Password must be at least 8 characters.';
  if (!/[A-Z]/.test(password)) return 'Password must include at least one uppercase letter.';
  if (!/[a-z]/.test(password)) return 'Password must include at least one lowercase letter.';
  if (!/[0-9]/.test(password)) return 'Password must include at least one number.';
  if (!/[^A-Za-z0-9]/.test(password)) return 'Password must include at least one special character.';
  return null;
}

const AuthForm: React.FC<AuthFormProps> = ({ page, onNavigate, onAuthenticated, onSignupSuccess, notice }) => {
  const isSignup = page === 'signup';
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [passwordVisible, setPasswordVisible] = useState(false);
  const [confirmVisible, setConfirmVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    const trimmedEmail = email.trim().toLowerCase();
    if (isSignup) {
      if (!trimmedEmail.endsWith('@gmail.com')) {
        setError('Email must be a valid Gmail address ending in @gmail.com.');
        return;
      }
      const pwError = validateSignupPassword(password);
      if (pwError) {
        setError(pwError);
        return;
      }
      if (password !== confirmPassword) {
        setError('Passwords do not match.');
        return;
      }
    }
    setBusy(true);
    try {
      if (isSignup) {
        const created = await authClient.signup(trimmedEmail, password);
        onSignupSuccess(created.email);
      } else {
        const user = await authClient.login(trimmedEmail, password);
        onAuthenticated(user);
      }
    } catch (requestError) {
      setError(authErrorMessage(requestError));
    } finally {
      setBusy(false);
    }
  };

  const pwChecks = isSignup
    ? [
        { label: '8+ characters', ok: password.length >= 8 },
        { label: 'Uppercase', ok: /[A-Z]/.test(password) },
        { label: 'Lowercase', ok: /[a-z]/.test(password) },
        { label: 'Number', ok: /[0-9]/.test(password) },
        { label: 'Special char', ok: /[^A-Za-z0-9]/.test(password) },
      ]
    : [];

  return (
    <form className="auth-form" onSubmit={(event) => void handleSubmit(event)}>
      {notice && !isSignup && (
        <div className="auth-notice" role="status" style={{ padding: '10px 12px', borderRadius: 8, background: 'rgba(56, 189, 248, 0.12)', border: '1px solid rgba(56, 189, 248, 0.35)', color: '#bae6fd', fontSize: '0.85rem', marginBottom: 8 }}>
          {notice}
        </div>
      )}
      <label className="auth-label" htmlFor="auth-email">
        {isSignup ? 'Gmail address' : 'Email address'}
      </label>
      <input
        id="auth-email"
        className="auth-input"
        type="email"
        name="email"
        autoComplete="email"
        placeholder={isSignup ? 'you@gmail.com' : 'you@gmail.com'}
        required
        maxLength={254}
        value={email}
        onChange={(event) => setEmail(event.target.value)}
      />

      <div className="auth-label-row">
        <label className="auth-label" htmlFor="auth-password">Password</label>
        {!isSignup && (
          <button type="button" className="auth-text-button" onClick={() => onNavigate('/forgot-password')}>
            Forgot password?
          </button>
        )}
      </div>
      <div className="auth-password-wrap">
        <LockKeyhole className="auth-input-icon" size={16} aria-hidden="true" />
        <input
          id="auth-password"
          className="auth-input auth-password-input"
          type={passwordVisible ? 'text' : 'password'}
          name="password"
          autoComplete={isSignup ? 'new-password' : 'current-password'}
          placeholder={isSignup ? 'Min 8 chars, upper, lower, number, symbol' : 'Enter your password'}
          required
          minLength={isSignup ? 8 : 1}
          maxLength={128}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <button
          type="button"
          className="auth-password-toggle"
          aria-label={passwordVisible ? 'Hide password' : 'Show password'}
          aria-pressed={passwordVisible}
          onClick={() => setPasswordVisible((visible) => !visible)}
        >
          {passwordVisible ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
        </button>
      </div>
      {isSignup && (
        <>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 6, marginBottom: 10 }}>
            {pwChecks.map((c) => (
              <span
                key={c.label}
                style={{
                  fontSize: '0.72rem',
                  padding: '2px 8px',
                  borderRadius: 999,
                  border: `1px solid ${c.ok ? 'rgba(34, 197, 94, 0.45)' : 'rgba(148, 163, 184, 0.25)'}`,
                  background: c.ok ? 'rgba(34, 197, 94, 0.12)' : 'rgba(15, 23, 42, 0.4)',
                  color: c.ok ? '#86efac' : '#94a3b8',
                }}
              >
                {c.ok ? '✓ ' : ''}{c.label}
              </span>
            ))}
          </div>
          <label className="auth-label" htmlFor="auth-confirm-password">Confirm password</label>
          <div className="auth-password-wrap">
            <LockKeyhole className="auth-input-icon" size={16} aria-hidden="true" />
            <input
              id="auth-confirm-password"
              className="auth-input auth-password-input"
              type={confirmVisible ? 'text' : 'password'}
              name="confirmPassword"
              autoComplete="new-password"
              placeholder="Re-enter your password"
              required
              minLength={8}
              maxLength={128}
              value={confirmPassword}
              onChange={(event) => setConfirmPassword(event.target.value)}
            />
            <button
              type="button"
              className="auth-password-toggle"
              aria-label={confirmVisible ? 'Hide confirm password' : 'Show confirm password'}
              aria-pressed={confirmVisible}
              onClick={() => setConfirmVisible((visible) => !visible)}
            >
              {confirmVisible ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
            </button>
          </div>
        </>
      )}

      {error && <div className="auth-error" role="alert">{error}</div>}
      <button className="auth-submit" type="submit" disabled={busy}>
        {busy ? 'Please wait...' : isSignup ? 'Create account' : 'Sign in'}
        {!busy && <ArrowRight size={16} aria-hidden="true" />}
      </button>

      <p className="auth-switch">
        {isSignup ? 'Already have an account?' : 'New to AetherUI?'}{' '}
        <button
          type="button"
          className="auth-text-button auth-switch-button"
          onClick={() => onNavigate(isSignup ? '/login' : '/signup')}
        >
          {isSignup ? 'Sign in' : 'Create an account'}
        </button>
      </p>
    </form>
  );
};

interface AuthAppProps {
  initialPath?: string;
}

export const AuthApp: React.FC<AuthAppProps> = ({ initialPath }) => {
  const [path, setPath] = useState(initialPath ?? window.location.pathname);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [checkingSession, setCheckingSession] = useState(true);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [authNotice, setAuthNotice] = useState<string | null>(null);

  const navigate = useCallback((nextPath: string, replace = false) => {
    if (nextPath !== '/login') {
      setAuthNotice(null);
    }
    if (replace) window.history.replaceState({}, '', nextPath);
    else window.history.pushState({}, '', nextPath);
    setPath(nextPath);
  }, []);

  const handleSignupSuccess = useCallback((createdEmail: string) => {
    setAuthNotice(`Account created for ${createdEmail}. Sign in with your credentials to open your workspace.`);
    window.history.pushState({}, '', '/login');
    setPath('/login');
  }, []);

  useEffect(() => {
    const handlePopState = () => setPath(window.location.pathname);
    const handleUnauthorized = () => {
      setUser(null);
      setSessionError(null);
      navigate('/login', true);
    };
    window.addEventListener('popstate', handlePopState);
    window.addEventListener('aether:unauthorized', handleUnauthorized);
    return () => {
      window.removeEventListener('popstate', handlePopState);
      window.removeEventListener('aether:unauthorized', handleUnauthorized);
    };
  }, [navigate]);

  useEffect(() => {
    let active = true;
    void authClient.initializeSession()
      .then((currentUser) => {
        if (active) setUser(currentUser);
      })
      .catch((error: unknown) => {
        if (!active) return;
        setSessionError(authErrorMessage(error));
      })
      .finally(() => {
        if (active) setCheckingSession(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!checkingSession && user && pageForPath(path)) navigate('/', true);
    if (!checkingSession && !user && !pageForPath(path) && !sessionError) navigate('/login', true);
  }, [checkingSession, navigate, path, sessionError, user]);

  const handleAuthenticated = (authenticatedUser: AuthUser) => {
    setUser(authenticatedUser);
    setSessionError(null);
    navigate('/');
  };

  const handleLogout = async () => {
    try {
      await authClient.logout();
      setUser(null);
      navigate('/login', true);
    } catch (error) {
      if (error instanceof AuthApiError && error.statusCode === 401) {
        setUser(null);
        navigate('/login', true);
        return;
      }
      setSessionError(authErrorMessage(error));
    }
  };

  if (checkingSession) {
    return (
      <main className="auth-loading" aria-live="polite">
        <div className="auth-brand-mark"><Sparkles size={18} aria-hidden="true" /></div>
        <p>Securing your workspace…</p>
      </main>
    );
  }

  if (sessionError) {
    return (
      <main className="auth-loading">
        <div className="auth-error auth-session-error" role="alert">{sessionError}</div>
        <button
          type="button"
          className="auth-submit"
          onClick={() => window.location.reload()}
        >
          Try again
        </button>
      </main>
    );
  }

  if (user) return <App currentUser={user} onLogout={handleLogout} />;

  const page = pageForPath(path) ?? 'login';
  if (page === 'forgot') {
    return (
      <AuthLayout>
        <div className="auth-heading">
          <div className="auth-icon"><KeyRound size={18} aria-hidden="true" /></div>
          <h1>Password recovery</h1>
          <p>Password reset delivery is not configured for this server yet.</p>
        </div>
        <div className="auth-recovery-note" role="status">
          Contact your workspace administrator to recover access. No email will be sent from this page.
        </div>
        <button type="button" className="auth-submit auth-back-button" onClick={() => navigate('/login')}>
          Back to sign in
        </button>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout>
      <div className="auth-heading">
        <div className="auth-icon"><LockKeyhole size={18} aria-hidden="true" /></div>
        <h1>{page === 'signup' ? 'Create your account' : 'Welcome back'}</h1>
        <p>
          {page === 'signup'
            ? 'A secure home for your AI-powered development workspace.'
            : 'Sign in to continue to your development workspace.'}
        </p>
      </div>
      <AuthForm
        page={page}
        onNavigate={navigate}
        onAuthenticated={handleAuthenticated}
        onSignupSuccess={handleSignupSuccess}
        notice={authNotice}
      />
    </AuthLayout>
  );
};

const AuthLayout: React.FC<React.PropsWithChildren> = ({ children }) => (
  <main className="auth-screen">
    <aside className="auth-story">
      <div className="auth-story-brand">
        <span className="auth-brand-mark"><Sparkles size={17} aria-hidden="true" /></span>
        <span>AETHERUI <b>3D</b></span>
      </div>
      <div className="auth-story-content">
        <span className="auth-eyebrow">YOUR AI DEVELOPMENT WORKSPACE</span>
        <h2>Understand. Build.<br /><span>See it come to life.</span></h2>
        <p>An AI-powered development workspace to understand, edit, preview and improve web projects.</p>
        <div className="auth-steps" aria-label="Workspace workflow">
          <span><i>01</i> Understand your project</span>
          <span><i>02</i> Build with AI assistance</span>
          <span><i>03</i> Preview and refine</span>
        </div>
      </div>
      <span className="auth-story-footer">AETHERUI 3D · DEVELOPMENT WORKSPACE</span>
    </aside>
    <section className="auth-panel">
      <div className="auth-mobile-brand">
        <span className="auth-brand-mark"><Sparkles size={16} aria-hidden="true" /></span>
        <span>AETHERUI <b>3D</b></span>
      </div>
      <div className="auth-card">{children}</div>
      <p className="auth-legal">Secure account access · Sessions expire automatically</p>
    </section>
  </main>
);
