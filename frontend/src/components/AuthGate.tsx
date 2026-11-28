import { createContext, useContext, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { LockKeyhole } from "lucide-react";
import api, { clearAuthToken, isApiConfigured } from "../services/api";

type AuthStatus = { configured: boolean; message: string | null; auth_mode: "single" | "accounts" };
export type AuthUser = {
  auth_mode: "single" | "accounts";
  id?: number;
  email: string | null;
  is_admin: boolean;
  must_change_password: boolean;
  totp_enabled?: boolean;
};

type AuthContextValue = { user: AuthUser; logout: () => void };
const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthGate.");
  return value;
}

function getError(error: unknown): string {
  if (error && typeof error === "object" && "response" in error) {
    const detail = (error as { response?: { data?: { detail?: string } } }).response?.data?.detail;
    if (detail) return String(detail);
  }
  return import.meta.env.DEV
    ? "Could not connect to the local backend. Start FastAPI, then try again."
    : "Could not connect to the configured backend. Check its URL and availability.";
}

export default function AuthGate({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>();
  const [user, setUser] = useState<AuthUser>();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [mfaToken, setMfaToken] = useState("");
  const [mfaCode, setMfaCode] = useState("");
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");

  function logout() {
    const token = sessionStorage.getItem("excel-ai-access-token");
    clearAuthToken();
    setUser(undefined);
    if (token) {
      void api.post("/api/auth/logout", {}, {
        headers: { Authorization: `Bearer ${token}` },
      }).catch(() => setError("This device signed out, but the backend could not revoke the server session."));
    }
  }

  async function checkStatus() {
    setBusy(true);
    setError("");
    try {
      if (!isApiConfigured) {
        clearAuthToken();
        setUser(undefined);
        setStatus(undefined);
        setError("Production API URL is not configured. Set VITE_API_BASE_URL in the frontend deployment settings, then rebuild.");
        return;
      }
      const response = await api.get<AuthStatus>("/api/auth/status");
      setStatus(response.data);
      if (!response.data.configured) {
        clearAuthToken();
        setUser(undefined);
        setError(response.data.message || "Configure application authentication before signing in.");
        return;
      }
      if (sessionStorage.getItem("excel-ai-access-token")) {
        const currentUser = await api.get<AuthUser>("/api/auth/me");
        setUser(currentUser.data);
      } else {
        setUser(undefined);
      }
    } catch (reason) {
      clearAuthToken();
      setUser(undefined);
      setError(getError(reason));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    void checkStatus();
    const handleExpired = () => {
      setUser(undefined);
      setError("Your session expired. Sign in again to continue.");
    };
    window.addEventListener("excel-ai-auth-expired", handleExpired);
    return () => window.removeEventListener("excel-ai-auth-expired", handleExpired);
  }, []);

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !password) return;
    setBusy(true);
    setError("");
    try {
      const response = await api.post<{
        access_token?: string;
        mfa_required?: boolean;
        mfa_token?: string;
      }>("/api/auth/login", {
        ...(status?.auth_mode === "accounts" ? { email } : {}),
        password,
      });
      setPassword("");
      if (response.data.mfa_required && response.data.mfa_token) {
        setMfaToken(response.data.mfa_token);
        setMfaCode("");
        return;
      }
      if (!response.data.access_token) throw new Error("The server returned an invalid sign-in response.");
      sessionStorage.setItem("excel-ai-access-token", response.data.access_token);
      const currentUser = await api.get<AuthUser>("/api/auth/me");
      setUser(currentUser.data);
    } catch (reason) {
      clearAuthToken();
      setError(getError(reason));
    } finally {
      setBusy(false);
    }
  }

  async function verifyMfa(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !mfaToken || !/^\d{6}$/.test(mfaCode)) return;
    setBusy(true);
    setError("");
    try {
      const response = await api.post<{ access_token: string }>("/api/auth/mfa/verify", {
        challenge: mfaToken,
        code: mfaCode,
      });
      sessionStorage.setItem("excel-ai-access-token", response.data.access_token);
      setMfaToken("");
      setMfaCode("");
      const currentUser = await api.get<AuthUser>("/api/auth/me");
      setUser(currentUser.data);
    } catch (reason) {
      setError(getError(reason));
    } finally {
      setBusy(false);
    }
  }

  async function changePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !password || newPassword.length < 16 || newPassword !== confirmPassword) return;
    setBusy(true);
    setError("");
    try {
      const response = await api.post<{ access_token: string }>("/api/auth/change-password", {
        current_password: password,
        new_password: newPassword,
      });
      sessionStorage.setItem("excel-ai-access-token", response.data.access_token);
      setPassword("");
      setNewPassword("");
      setConfirmPassword("");
      const currentUser = await api.get<AuthUser>("/api/auth/me");
      setUser(currentUser.data);
    } catch (reason) {
      setError(getError(reason));
    } finally {
      setBusy(false);
    }
  }

  if (user && !user.must_change_password) {
    return <AuthContext.Provider value={{ user, logout }}>{children}</AuthContext.Provider>;
  }

  const configured = status?.configured;
  return (
    <main className="auth-page">
      <section className="auth-card" aria-labelledby="auth-title">
        <span className="auth-icon"><LockKeyhole size={22} aria-hidden="true" /></span>
        <h1 id="auth-title">Excel AI Assistant</h1>
        {user?.must_change_password ? (
          <>
            <p>Set a new password before continuing. Use at least 16 characters.</p>
            <form onSubmit={event => void changePassword(event)}>
              <label htmlFor="temporary-password">Temporary password</label>
              <input id="temporary-password" type="password" autoComplete="current-password"
                value={password} onChange={event => setPassword(event.target.value)} disabled={busy} required />
              <label htmlFor="new-password">New password</label>
              <input id="new-password" type="password" autoComplete="new-password"
                value={newPassword} onChange={event => setNewPassword(event.target.value)} disabled={busy} minLength={16} required />
              <label htmlFor="confirm-password">Confirm new password</label>
              <input id="confirm-password" type="password" autoComplete="new-password"
                value={confirmPassword} onChange={event => setConfirmPassword(event.target.value)} disabled={busy} required />
              {error && <div className="error-banner" role="alert">{error}</div>}
              <button type="submit" className="primary"
                disabled={busy || !password || newPassword.length < 16 || newPassword !== confirmPassword}>
                {busy ? "Updating..." : "Change password"}
              </button>
            </form>
          </>
        ) : mfaToken ? (
          <>
            <p>Enter the six-digit code from your authenticator app.</p>
            <form onSubmit={event => void verifyMfa(event)}>
              <label htmlFor="mfa-code">Authenticator code</label>
              <input id="mfa-code" type="text" inputMode="numeric" autoComplete="one-time-code"
                pattern="[0-9]{6}" maxLength={6} value={mfaCode}
                onChange={event => setMfaCode(event.target.value.replace(/\D/g, "").slice(0, 6))}
                disabled={busy} required />
              {error && <div className="error-banner" role="alert">{error}</div>}
              <button type="submit" className="primary" disabled={busy || mfaCode.length !== 6}>
                {busy ? "Verifying..." : "Verify and sign in"}
              </button>
              <button type="button" onClick={() => { setMfaToken(""); setMfaCode(""); setError(""); }}
                disabled={busy}>Back to sign in</button>
            </form>
          </>
        ) : configured ? (
          <>
            <p>{status?.auth_mode === "accounts"
              ? "Sign in with the account provided by your administrator."
              : "Sign in to access the files stored on this computer."}</p>
            <form onSubmit={event => void signIn(event)}>
              {status?.auth_mode === "accounts" && <>
                <label htmlFor="account-email">Email</label>
                <input id="account-email" type="email" autoComplete="username"
                  value={email} onChange={event => setEmail(event.target.value)} disabled={busy} required />
              </>}
              <label htmlFor="app-password">Password</label>
              <input id="app-password" type="password" autoComplete="current-password"
                value={password} onChange={event => setPassword(event.target.value)} disabled={busy} required />
              {error && <div className="error-banner" role="alert">{error}</div>}
              <button type="submit" className="primary" disabled={busy || !password || (
                status?.auth_mode === "accounts" && !email
              )}>
                {busy ? "Checking..." : "Sign in"}
              </button>
            </form>
          </>
        ) : (
          <>
            <div className="auth-setup" role={error ? "alert" : "status"}>
              {busy ? "Connecting to backend..." : error || "Authentication is not configured."}
            </div>
            {status?.auth_mode === "single" && <p className="auth-help">
              Set a unique APP_PASSWORD of at least 16 characters in the project-root .env file, then restart FastAPI.
            </p>}
            <button type="button" onClick={() => void checkStatus()} disabled={busy}>Retry connection</button>
          </>
        )}
      </section>
    </main>
  );
}
