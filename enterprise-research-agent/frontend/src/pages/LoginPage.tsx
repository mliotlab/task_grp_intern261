import { type FormEvent, useState } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { ApiError } from "../api/client";
import { useAuth } from "../auth/context";
import {
  AlertCircleIcon,
  EyeIcon,
  EyeOffIcon,
  FileTextIcon,
  LayersIcon,
  LockIcon,
  LogoMark,
  MailIcon,
  QuoteIcon,
  ShieldCheckIcon,
} from "../components/icons";

type Mode = "signin" | "register";

const MIN_PASSWORD_LENGTH = 8;

const FEATURES = [
  { icon: FileTextIcon, text: "Upload PDF, DOCX and Markdown into private collections" },
  { icon: LayersIcon, text: "The agent plans sub-questions and reads the right passages" },
  { icon: QuoteIcon, text: "Every finding links back to its document and page" },
];

function errorMessage(err: unknown, mode: Mode): string {
  if (err instanceof ApiError) {
    if (err.status === 401) return "Incorrect email or password.";
    if (err.status === 409) return "An account with this email already exists.";
    return err.message;
  }
  return mode === "signin" ? "Sign in failed. Please try again." : "Could not create the account.";
}

export default function LoginPage() {
  const { isAuthenticated, login, register } = useAuth();
  const location = useLocation();
  const [mode, setMode] = useState<Mode>("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (isAuthenticated) {
    const from = (location.state as { from?: { pathname?: string } } | null)?.from?.pathname;
    return <Navigate to={from && from !== "/login" ? from : "/collections"} replace />;
  }

  const isSignIn = mode === "signin";

  function selectMode(next: Mode) {
    if (next === mode) return;
    setMode(next);
    setError(null);
    setPassword("");
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const credentials = { email: email.trim(), password };
      await (isSignIn ? login(credentials) : register(credentials));
    } catch (err) {
      setError(errorMessage(err, mode));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth-layout">
      <aside className="auth-brand">
        <div className="auth-brand-inner">
          <div className="brand brand-on-ink">
            <LogoMark size={36} />
            <span>Enterprise Research Agent</span>
          </div>

          <div className="auth-brand-copy">
            <h2 className="auth-brand-title">
              Answers from your documents, <span>with every claim cited.</span>
            </h2>
            <ul className="feature-list">
              {FEATURES.map(({ icon: FeatureIcon, text }) => (
                <li key={text}>
                  <span className="feature-icon">
                    <FeatureIcon size={18} />
                  </span>
                  {text}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </aside>

      <main className="auth-main">
        <div className="auth-panel">
          <div className="brand auth-mobile-brand">
            <LogoMark size={32} />
            <span>Enterprise Research Agent</span>
          </div>

          <header className="auth-header">
            <h1>{isSignIn ? "Welcome back" : "Create your account"}</h1>
            <p className="auth-subtitle">
              {isSignIn
                ? "Sign in to continue to your research workspace."
                : "Start organising documents and running cited research."}
            </p>
          </header>

          <div className="segmented" role="tablist" aria-label="Account">
            <button
              type="button"
              role="tab"
              aria-selected={isSignIn}
              className="segmented-option"
              onClick={() => selectMode("signin")}
            >
              Sign in
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={!isSignIn}
              className="segmented-option"
              onClick={() => selectMode("register")}
            >
              Create account
            </button>
          </div>

          <form onSubmit={onSubmit} className="auth-form">
            <div className="field">
              <label htmlFor="email">Email</label>
              <div className="input-group">
                <MailIcon className="input-icon" />
                <input
                  id="email"
                  type="email"
                  autoComplete="email"
                  placeholder="you@company.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                  autoFocus
                />
              </div>
            </div>

            <div className="field">
              <label htmlFor="password">Password</label>
              <div className="input-group">
                <LockIcon className="input-icon" />
                <input
                  id="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete={isSignIn ? "current-password" : "new-password"}
                  minLength={isSignIn ? undefined : MIN_PASSWORD_LENGTH}
                  aria-describedby={isSignIn ? undefined : "password-hint"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
                <button
                  type="button"
                  className="input-action"
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  aria-pressed={showPassword}
                  onClick={() => setShowPassword((v) => !v)}
                >
                  {showPassword ? <EyeOffIcon /> : <EyeIcon />}
                </button>
              </div>
              {!isSignIn && (
                <p id="password-hint" className="field-hint">
                  Use at least {MIN_PASSWORD_LENGTH} characters.
                </p>
              )}
            </div>

            {error && (
              <div role="alert" className="form-error">
                <AlertCircleIcon />
                <span>{error}</span>
              </div>
            )}

            <button
              type="submit"
              className="button button-primary button-block"
              disabled={submitting}
              aria-busy={submitting}
            >
              {submitting && <span className="spinner" aria-hidden="true" />}
              {submitting
                ? isSignIn
                  ? "Signing in…"
                  : "Creating account…"
                : isSignIn
                  ? "Sign in"
                  : "Create account"}
            </button>
          </form>

          <p className="auth-footnote">
            <ShieldCheckIcon size={16} />
            Your documents and reports are only visible to your account.
          </p>
        </div>
      </main>
    </div>
  );
}
