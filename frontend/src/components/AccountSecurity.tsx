import { useEffect, useState, type FormEvent } from "react";
import { ShieldCheck } from "lucide-react";
import api from "../services/api";

type MFAStatus = { enabled: boolean; pending_setup: boolean };
type AIUsage = {
  period_start: string;
  monthly_limit: number;
  used: number;
  remaining: number | null;
  request_count: number;
  denied_count: number;
  admin_bypass: boolean;
};

function getError(error: unknown, fallback: string): string {
  if (error && typeof error === "object" && "response" in error) {
    const detail = (error as { response?: { data?: { detail?: string } } }).response?.data?.detail;
    if (detail) return String(detail);
  }
  return fallback;
}

export default function AccountSecurity({ authMode }: { authMode: "single" | "accounts" }) {
  const [mfa, setMfa] = useState<MFAStatus>();
  const [usage, setUsage] = useState<AIUsage>();
  const [secret, setSecret] = useState("");
  const [uri, setUri] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function load() {
    setBusy(true);
    setError("");
    try {
      const [mfaResponse, usageResponse] = await Promise.all([
        api.get<MFAStatus>("/api/auth/mfa"),
        api.get<AIUsage>("/api/ai/usage"),
      ]);
      setMfa(mfaResponse.data);
      setUsage(usageResponse.data);
    } catch (reason) {
      setError(getError(reason, "Could not load account security settings."));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (authMode === "accounts") void load();
  }, [authMode]);

  if (authMode !== "accounts") return null;

  async function beginSetup() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await api.post<{ secret: string; otpauth_uri: string }>("/api/auth/mfa/setup");
      setSecret(response.data.secret);
      setUri(response.data.otpauth_uri);
      setCode("");
      setNotice("Add this secret to your authenticator app, then enter its six-digit code to confirm.");
      setMfa({ enabled: false, pending_setup: true });
    } catch (reason) {
      setError(getError(reason, "Could not start authenticator setup."));
    } finally {
      setBusy(false);
    }
  }

  async function submitCode(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !/^\d{6}$/.test(code)) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (mfa?.enabled) {
        const response = await api.post<{ access_token: string }>("/api/auth/mfa/disable", { code });
        sessionStorage.setItem("excel-ai-access-token", response.data.access_token);
        setNotice("Authenticator MFA was disabled.");
      } else {
        const response = await api.post<{ access_token: string }>("/api/auth/mfa/confirm", { code });
        sessionStorage.setItem("excel-ai-access-token", response.data.access_token);
        setNotice("Authenticator MFA is enabled for your next sign-in.");
      }
      setCode("");
      setSecret("");
      setUri("");
      await load();
    } catch (reason) {
      setError(getError(reason, "Could not update authenticator settings."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="settings-card account-security-card">
      <div>
        <h3><ShieldCheck size={18} aria-hidden="true" /> Account security</h3>
        <p>Authenticator MFA is optional. When enabled, sign-in requires a fresh six-digit code.</p>
        {usage && <p className="settings-note" role="status">
          AI requests this month: {usage.used} of {usage.monthly_limit} credits used
          {usage.remaining === null ? " · administrator limit bypass is enabled" : ` · ${usage.remaining} remaining`}
          {" · "}period started {usage.period_start}
        </p>}
        {secret && <div className="mfa-setup-secret">
          <strong>Authenticator setup secret (shown only during setup)</strong>
          <code>{secret}</code>
          <small>Enter the secret manually in your authenticator app. Keep it private; do not share it.</small>
          <details><summary>Manual setup URI</summary><code>{uri}</code></details>
        </div>}
        {mfa?.enabled ? (
          <form className="mfa-code-form" onSubmit={event => void submitCode(event)}>
            <label htmlFor="mfa-disable-code">Code to disable MFA</label>
            <input id="mfa-disable-code" type="text" inputMode="numeric" autoComplete="one-time-code"
              pattern="[0-9]{6}" maxLength={6} value={code}
              onChange={event => setCode(event.target.value.replace(/\D/g, "").slice(0, 6))}
              disabled={busy} required />
            <button type="submit" disabled={busy || code.length !== 6}>Disable MFA</button>
          </form>
        ) : mfa?.pending_setup ? (
          <form className="mfa-code-form" onSubmit={event => void submitCode(event)}>
            <label htmlFor="mfa-confirm-code">Authenticator code</label>
            <input id="mfa-confirm-code" type="text" inputMode="numeric" autoComplete="one-time-code"
              pattern="[0-9]{6}" maxLength={6} value={code}
              onChange={event => setCode(event.target.value.replace(/\D/g, "").slice(0, 6))}
              disabled={busy} required />
            <button type="submit" className="primary" disabled={busy || code.length !== 6}>Confirm MFA setup</button>
          </form>
        ) : (
          <button type="button" className="primary" onClick={() => void beginSetup()} disabled={busy}>
            Set up authenticator MFA
          </button>
        )}
      </div>
      {error && <div className="error-banner" role="alert">{error}</div>}
      {notice && <div className="success-banner" role="status">{notice}</div>}
    </article>
  );
}
