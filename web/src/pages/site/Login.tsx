import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../../lib/api";
import { DitherMountain } from "../../components/DitherMountain";
import { Logo } from "../../components/Logo";

interface AuthOptions {
  google: boolean;
  local: boolean;
  dev: boolean;
}

// Sign-in itself happens on the Flask server (/auth/google, /local/login or /dev/login),
// which sets the session cookie and redirects back to /dashboard.
export function Login() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [options, setOptions] = useState<AuthOptions | null>(null);
  const error = params.get("error");

  useEffect(() => {
    api("/api/me").then(() => navigate("/dashboard", { replace: true })).catch(() => {});
    api<AuthOptions>("/api/auth/options")
      .then(setOptions)
      .catch(() => setOptions({ google: true, local: true, dev: false }));
  }, [navigate]);

  const nothingEnabled = options && !options.google && !options.local && !options.dev;

  return (
    <div className="auth-page">
      <header><Link to="/"><Logo /></Link></header>
      <div className="auth-card">
        <h1>Sign in</h1>
        <p className="muted" style={{ marginBottom: 20 }}>Cost, tokens and latency for every AI request.</p>
        {error && <div className="alert alert-bad">{error}</div>}
        {options?.google && (
          <a className="btn btn-primary btn-lg" href="/auth/google">
            <GoogleMark /> Continue with Google
          </a>
        )}
        {options?.local && <a className={`btn btn-lg${options.google ? "" : " btn-primary"}`} href="/local/login">Continue on this machine</a>}
        {options?.dev && <a className="btn btn-lg" href="/dev/login">Continue as test user</a>}
        {nothingEnabled && (
          <div className="alert alert-warn">
            Google OAuth is not configured yet. Set STACKSENSE_GOOGLE_CLIENT_ID and STACKSENSE_GOOGLE_CLIENT_SECRET on the
            server, or run the dashboard on 127.0.0.1 to sign in locally.
          </div>
        )}
        <p className="faint" style={{ fontSize: 13, marginTop: 12 }}>
          New here? Signing in creates your account. Then follow the <Link to="/docs#hosted" style={{ color: "var(--fg)", textDecoration: "underline", textUnderlineOffset: 3 }}>two-step setup</Link>.
        </p>
      </div>
      <DitherMountain kind="dawn" seed={5} glow={0.6} cols={1100} rows={300} />
    </div>
  );
}

function GoogleMark() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
      <path fill="#fff" d="M21.35 11.1H12v2.98h5.35c-.23 1.4-1.66 4.1-5.35 4.1-3.22 0-5.85-2.67-5.85-5.96S8.78 6.26 12 6.26c1.83 0 3.06.78 3.76 1.45l2.57-2.48C16.69 3.7 14.55 2.75 12 2.75 6.89 2.75 2.75 6.89 2.75 12S6.89 21.25 12 21.25c5.34 0 8.88-3.75 8.88-9.04 0-.6-.07-1.06-.15-1.51z" />
    </svg>
  );
}
