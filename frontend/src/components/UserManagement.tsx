import { useEffect, useState, type FormEvent } from "react";
import { RefreshCw, ShieldOff, UserPlus } from "lucide-react";
import api from "../services/api";

type ManagedUser = {
  id: number;
  email: string;
  is_admin: boolean;
  is_active: boolean;
  must_change_password: boolean;
  totp_enabled: boolean;
  created_at: string;
};
type UsageRow = {
  user_id: number | null;
  email: string;
  is_admin: boolean;
  request_count: number;
  quota_used: number;
  remaining: number | null;
  denied_count: number;
};
type AuditRow = {
  id: number;
  email: string | null;
  action: string;
  target: string | null;
  outcome: string;
  occurred_at: string;
};

function errorMessage(error: unknown, fallback: string): string {
  if (error && typeof error === "object" && "response" in error) {
    const detail = (error as { response?: { data?: { detail?: string } } }).response?.data?.detail;
    if (detail) return String(detail);
  }
  return fallback;
}

export default function UserManagement({ currentUserId }: { currentUserId: number }) {
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [usage, setUsage] = useState<UsageRow[]>([]);
  const [audit, setAudit] = useState<AuditRow[]>([]);
  const [usagePeriod, setUsagePeriod] = useState("");
  const [email, setEmail] = useState("");
  const [oneTimePassword, setOneTimePassword] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function loadUsers() {
    setBusy(true);
    setError("");
    try {
      const response = await api.get<ManagedUser[]>("/api/admin/users");
      setUsers(response.data);
    } catch (reason) {
      setError(errorMessage(reason, "Could not load accounts."));
    } finally {
      setBusy(false);
    }
  }

  async function loadDashboard() {
    setBusy(true);
    setError("");
    try {
      const [usersResponse, usageResponse, auditResponse] = await Promise.all([
        api.get<ManagedUser[]>("/api/admin/users"),
        api.get<{ period_start: string; users: UsageRow[] }>("/api/admin/ai-usage"),
        api.get<AuditRow[]>("/api/admin/audit?limit=30"),
      ]);
      setUsers(usersResponse.data);
      setUsagePeriod(usageResponse.data.period_start);
      setUsage(usageResponse.data.users);
      setAudit(auditResponse.data);
    } catch (reason) {
      setError(errorMessage(reason, "Could not load account security data."));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => { void loadDashboard(); }, []);

  async function createUser(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !email.trim()) return;
    setBusy(true);
    setError("");
    setNotice("");
    setOneTimePassword("");
    try {
      const response = await api.post<{ email: string; temporary_password: string }>("/api/admin/users", {
        email: email.trim(),
      });
      setEmail("");
      setOneTimePassword(response.data.temporary_password);
      setNotice(`Account created for ${response.data.email}. Share this temporary password with the user through a secure channel.`);
      await loadUsers();
    } catch (reason) {
      setError(errorMessage(reason, "Could not create the account."));
    } finally {
      setBusy(false);
    }
  }

  async function toggleActive(user: ManagedUser) {
    const action = user.is_active ? "disable" : "enable";
    if (user.is_active && !window.confirm(`Disable access for ${user.email}? Their files will be retained.`)) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api.patch(`/api/admin/users/${user.id}/active`, { active: !user.is_active });
      setNotice(`${user.email} was ${user.is_active ? "disabled" : "enabled"}.`);
      await loadUsers();
    } catch (reason) {
      setError(errorMessage(reason, `Could not ${action} the account.`));
    } finally {
      setBusy(false);
    }
  }

  async function resetPassword(user: ManagedUser) {
    if (!window.confirm(`Issue a temporary password for ${user.email}? Their current sessions will be revoked.`)) return;
    setBusy(true);
    setError("");
    setNotice("");
    setOneTimePassword("");
    try {
      const response = await api.post<{ email: string; temporary_password: string }>(
        `/api/admin/users/${user.id}/reset-password`,
      );
      setOneTimePassword(response.data.temporary_password);
      setNotice(`Temporary password created for ${response.data.email}. Share it through a secure channel.`);
      await loadUsers();
    } catch (reason) {
      setError(errorMessage(reason, "Could not reset the password."));
    } finally {
      setBusy(false);
    }
  }

  async function resetMfa(user: ManagedUser) {
    if (!user.totp_enabled || !window.confirm(`Disable authenticator MFA for ${user.email}? Their current sessions will be revoked.`)) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api.post(`/api/admin/users/${user.id}/reset-mfa`);
      setNotice(`Authenticator MFA was reset for ${user.email}.`);
      await loadUsers();
    } catch (reason) {
      setError(errorMessage(reason, "Could not reset authenticator MFA."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="user-management-card">
      <header>
        <div><h3>Account management</h3><p>Create invite-only accounts and control access. Deactivation retains each user's files.</p></div>
        <button type="button" className="icon-button" aria-label="Refresh account security data" onClick={() => void loadDashboard()} disabled={busy}>
          <RefreshCw size={16} aria-hidden="true" />
        </button>
      </header>
      <form className="user-create-form" onSubmit={event => void createUser(event)}>
        <label htmlFor="new-account-email">Invite account by email</label>
        <div>
          <input id="new-account-email" type="email" autoComplete="off" maxLength={320} value={email}
            onChange={event => setEmail(event.target.value)} placeholder="name@example.com" disabled={busy} required />
          <button type="submit" className="primary" disabled={busy || !email.trim()}>
            <UserPlus size={15} aria-hidden="true" /> Create account
          </button>
        </div>
      </form>
      {oneTimePassword && <div className="temporary-password" role="status">
        <strong>Temporary password (shown once)</strong><code>{oneTimePassword}</code>
      </div>}
      {error && <div className="error-banner" role="alert">{error}</div>}
      {notice && <div className="success-banner" role="status">{notice}</div>}
      <div className="managed-users" aria-live="polite">
        {users.map(user => (
          <div className="managed-user-row" key={user.id}>
            <div><strong>{user.email}</strong><small>{user.is_admin ? "Administrator" : "User"} · {user.is_active ? "Active" : "Disabled"}
              {user.must_change_password ? " · Password change required" : ""}
              {user.totp_enabled ? " · MFA enabled" : ""}</small></div>
            <div className="managed-user-actions">
              <button type="button" onClick={() => void resetPassword(user)} disabled={busy || !user.is_active}>Reset password</button>
              <button type="button" onClick={() => void resetMfa(user)} disabled={busy || !user.totp_enabled}
                aria-label={`Reset MFA for ${user.email}`}><ShieldOff size={14} aria-hidden="true" /> Reset MFA</button>
              <button type="button" onClick={() => void toggleActive(user)} disabled={busy || user.id === currentUserId}>
                {user.is_active ? "Disable" : "Enable"}
              </button>
            </div>
          </div>
        ))}
        {!busy && users.length === 0 && <p className="user-empty-state">No accounts are available.</p>}
      </div>
      <section className="admin-usage-section" aria-labelledby="usage-heading">
        <div className="admin-subsection-heading"><h4 id="usage-heading">AI usage</h4>
          <span>{usagePeriod ? `Period starts ${usagePeriod}` : "Loading usage..."}</span></div>
        <div className="admin-table-scroll"><table className="admin-data-table">
          <thead><tr><th>Account</th><th>Requests</th><th>Credits used</th><th>Remaining</th><th>Denied</th></tr></thead>
          <tbody>{usage.map(row => <tr key={row.user_id ?? "local"}>
            <td>{row.email}{row.is_admin ? " · Admin" : ""}</td>
            <td>{row.request_count}</td><td>{row.quota_used}</td>
            <td>{row.remaining === null ? "Unlimited" : row.remaining}</td><td>{row.denied_count}</td>
          </tr>)}
          {!usage.length && <tr><td colSpan={5}>No AI provider usage recorded for this period.</td></tr>}
          </tbody>
        </table></div>
      </section>
      <section className="admin-usage-section" aria-labelledby="audit-heading">
        <div className="admin-subsection-heading"><h4 id="audit-heading">Recent security activity</h4>
          <span>Retained for the configured audit period</span></div>
        <div className="admin-table-scroll"><table className="admin-data-table">
          <thead><tr><th>Time</th><th>Account</th><th>Event</th><th>Result</th></tr></thead>
          <tbody>{audit.map(row => <tr key={row.id}>
            <td>{new Date(row.occurred_at).toLocaleString()}</td>
            <td>{row.email || "Unavailable"}</td><td>{row.action.replace(/_/g, " ")}</td><td>{row.outcome}</td>
          </tr>)}
          {!audit.length && <tr><td colSpan={4}>No security events have been recorded.</td></tr>}
          </tbody>
        </table></div>
      </section>
    </article>
  );
}
