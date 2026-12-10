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
}

const AuthForm: React.FC<AuthFormProps> = ({ page, onNavigate, onAuthenticated }) => {
  const isSignup = page === 'signup';
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [passwordVisible, setPasswordVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    if (isSignup && password.length < 12) {
      setError('Password must be at least 12 characters.');
      return;
    }
    setBusy(true);
    try {
      const user = isSignup
        ? await authClient.signup(email.trim(), password)
        : await authClient.login(email.trim(), password);
      onAuthenticated(user);
    } catch (requestError) {
      setError(authErrorMessage(requestError));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="auth-form" onSubmit={(event) => void handleSubmit(event)}>
      <label className="auth-label" htmlFor="auth-email">Email address</label>
      <input
        id="auth-email"
        className="auth-input"
        type="email"
        name="email"
        autoComplete="email"
        placeholder="you@company.com"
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
          placeholder={isSignup ? 'At least 12 characters' : 'Enter your password'}
          required
          minLength={isSignup ? 12 : 1}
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
      {isSignup && <p className="auth-field-hint">Use 12-128 characters. Your password is never stored in plain text.</p>}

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

  const navigate = useCallback((nextPath: string, replace = false) => {
    if (replace) window.history.replaceState({}, '', nextPath);
    else window.history.pushState({}, '', nextPath);
    setPath(nextPath);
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
      <AuthForm page={page} onNavigate={navigate} onAuthenticated={handleAuthenticated} />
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
