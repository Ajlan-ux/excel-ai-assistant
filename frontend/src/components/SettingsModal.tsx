import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import api from "../services/api";

type AISettings = {
  enabled: boolean;
  provider: "openai" | "openai-compatible";
  api_base_url: string;
  model: string;
  api_key_configured: boolean;
  share_workbook_context: boolean;
  key_storage: "environment" | "memory";
};

function getError(error: unknown, fallback: string): string {
  if (error && typeof error === "object" && "response" in error) {
    const detail = (error as { response?: { data?: { detail?: string } } }).response?.data?.detail;
    if (detail) return String(detail);
  }
  return fallback;
}

export default function SettingsModal({ open, onClose, dark, onDarkChange }: {
  open: boolean; onClose: () => void; dark: boolean; onDarkChange: (dark: boolean) => void;
}) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const [enabled, setEnabled] = useState(true);
  const [provider, setProvider] = useState<AISettings["provider"]>("openai");
  const [endpoint, setEndpoint] = useState("");
  const [model, setModel] = useState("gpt-4o-mini");
  const [apiKey, setApiKey] = useState("");
  const [clearKey, setClearKey] = useState(false);
  const [hasKey, setHasKey] = useState(false);
  const [keyStorage, setKeyStorage] = useState<AISettings["key_storage"]>("memory");
  const [shareContext, setShareContext] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    let active = true;
    const previousFocus = document.activeElement as HTMLElement | null;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
        return;
      }
      if (event.key !== "Tab") return;
      const focusable = dialogRef.current?.querySelectorAll<HTMLElement>(
        "button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href]",
      );
      if (!focusable?.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    dialogRef.current?.querySelector<HTMLElement>("button, input, select, textarea")?.focus();
    setBusy(true);
    setError("");
    void api.get<AISettings>("/api/ai/settings").then(response => {
      if (!active) return;
      setEnabled(response.data.enabled);
      setProvider(response.data.provider);
      setEndpoint(response.data.api_base_url === "https://api.openai.com/v1" &&
        response.data.provider === "openai" ? "" : response.data.api_base_url);
      setModel(response.data.model);
      setHasKey(response.data.api_key_configured);
      setKeyStorage(response.data.key_storage);
      setShareContext(response.data.share_workbook_context);
    }).catch(err => {
      if (active) setError(getError(err, "Could not load AI settings."));
    }).finally(() => {
      if (active) setBusy(false);
    });
    return () => {
      active = false;
      window.removeEventListener("keydown", handleKeyDown);
      previousFocus?.focus();
    };
  }, [open]);

  if (!open) return null;

  async function save() {
    setBusy(true);
    setError("");
    setStatus("");
    try {
      const response = await api.put<AISettings>("/api/ai/settings", {
        enabled, provider, api_base_url: endpoint, model,
        api_key: apiKey || null, clear_api_key: clearKey,
        share_workbook_context: shareContext,
      });
      setHasKey(response.data.api_key_configured);
      setKeyStorage(response.data.key_storage);
      setApiKey("");
      setClearKey(false);
      setStatus("AI settings saved on the backend.");
    } catch (err) {
      setError(getError(err, "Could not save AI settings."));
    } finally {
      setBusy(false);
    }
  }

  async function testConnection() {
    setBusy(true);
    setError("");
    setStatus("");
    try {
      const response = await api.post<{ message: string }>("/api/ai/test-connection");
      setStatus(response.data.message);
    } catch (err) {
      setError(getError(err, "AI connection failed."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={event => {
      if (event.target === event.currentTarget) onClose();
    }}><div ref={dialogRef} className="modal" role="dialog" aria-modal="true" aria-labelledby="settings-title">
      <header><h3 id="settings-title">Settings</h3><button type="button" aria-label="Close settings" onClick={onClose}><X size={18} /></button></header>
      <label className="toggle-row"><span>Dark mode</span><input type="checkbox" checked={dark} onChange={event => onDarkChange(event.target.checked)} /></label>
      <h4>AI provider</h4>
      <label className="toggle-row"><span>Enable AI provider</span><input type="checkbox" checked={enabled} onChange={event => setEnabled(event.target.checked)} /></label>
      <label>Provider<select value={provider} onChange={event => setProvider(event.target.value as AISettings["provider"])}>
        <option value="openai">OpenAI</option><option value="openai-compatible">OpenAI-compatible</option>
      </select></label>
      <label>API endpoint<input value={endpoint} onChange={event => setEndpoint(event.target.value)}
        placeholder={provider === "openai" ? "Default: https://api.openai.com/v1" : "https://your-provider.example/v1"} /></label>
      <label>Model<input value={model} onChange={event => setModel(event.target.value)} maxLength={150} /></label>
      <label>API key<input type="password" autoComplete="new-password" value={apiKey}
        onChange={event => { setApiKey(event.target.value); setClearKey(false); }}
        placeholder={hasKey ? "Saved on backend; leave blank to keep current key" : "Enter provider API key"} /></label>
      {hasKey && <p className="settings-note">A key is configured ({keyStorage === "environment" ? "backend environment" : "backend memory"}). It is never sent back to this page.</p>}
      {hasKey && <label className="toggle-row"><span>Clear saved API key</span><input type="checkbox" checked={clearKey}
        onChange={event => { setClearKey(event.target.checked); if (event.target.checked) setApiKey(""); }} /></label>}
      <label className="toggle-row"><span>Allow sending file content to this provider</span><input type="checkbox"
        checked={shareContext} onChange={event => setShareContext(event.target.checked)} /></label>
      <p className="settings-note">When enabled, limited spreadsheet samples or up to 12,000 characters of extracted PDF/DOCX content may be sent to the configured provider for analysis. With this off, document content stays local and document analysis is limited to extraction checks. Keys entered here stay in backend memory until restart; use backend environment variables for persistence.</p>
      {error && <div className="error-banner" role="alert">{error}</div>}
      {status && <div className="success-banner" role="status">{status}</div>}
      <div className="settings-actions">
        <button className="primary" onClick={() => void save()} disabled={busy || !model.trim()}>Save AI settings</button>
        <button onClick={() => void testConnection()} disabled={busy || !enabled || !hasKey}>Test connection</button>
      </div>
    </div></div>
  );
}
