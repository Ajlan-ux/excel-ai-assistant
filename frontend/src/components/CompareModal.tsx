import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import api from "../services/api";

function getError(error: unknown): string {
  if (error && typeof error === "object" && "response" in error) {
    const detail = (error as { response?: { data?: { detail?: string } } }).response?.data?.detail;
    if (detail) return String(detail);
  }
  return "The workbooks could not be compared. Check the selected files and try again.";
}

export default function CompareModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const [left, setLeft] = useState<File>();
  const [right, setRight] = useState<File>();
  const [leftSheet, setLeftSheet] = useState("Sheet1");
  const [rightSheet, setRightSheet] = useState("Sheet1");
  const [keys, setKeys] = useState("");
  const [result, setResult] = useState<Record<string, unknown>>();
  const [busy, setBusy] = useState(false);
  const [error, setErrorMessage] = useState("");
  useEffect(() => {
    if (!open) return;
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
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      previousFocus?.focus();
    };
  }, [open]);
  if (!open) return null;

  async function compare() {
    if (!left || !right) return;
    setBusy(true);
    setErrorMessage("");
    setResult(undefined);
    const form = new FormData();
    form.append("left", left);
    form.append("right", right);
    try {
      const response = await api.post(`/api/compare?left_sheet=${encodeURIComponent(leftSheet)}&right_sheet=${encodeURIComponent(rightSheet)}&key_columns=${encodeURIComponent(keys)}`, form);
      setResult(response.data);
    } catch (err) {
      setErrorMessage(getError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={event => {
      if (event.target === event.currentTarget) onClose();
    }}><div ref={dialogRef} className="modal" role="dialog" aria-modal="true" aria-labelledby="compare-title">
      <header><h3 id="compare-title">Compare workbooks</h3><button type="button" aria-label="Close workbook comparison" onClick={onClose}><X size={18} /></button></header>
      <div className="two-columns">
        <label>First workbook<input type="file" accept=".xlsx,.xls" onChange={event => setLeft(event.target.files?.[0])} /></label>
        <label>Second workbook<input type="file" accept=".xlsx,.xls" onChange={event => setRight(event.target.files?.[0])} /></label>
      </div>
      <div className="two-columns">
        <label>Left worksheet<input value={leftSheet} onChange={event => setLeftSheet(event.target.value)} /></label>
        <label>Right worksheet<input value={rightSheet} onChange={event => setRightSheet(event.target.value)} /></label>
      </div>
      <label>Key columns (comma separated)<input value={keys} onChange={event => setKeys(event.target.value)} placeholder="ID, email" /></label>
      {error && <div className="error-banner" role="alert">{error}</div>}
      <button className="primary" onClick={() => void compare()} disabled={!left || !right || busy}>
        {busy ? "Comparing…" : "Compare workbooks"}
      </button>
      {result && <div className="result-grid">
        {Object.entries(result).map(([key, value]) => <div key={key}><b>{key.split("_").join(" ")}</b><span>{String(value)}</span></div>)}
      </div>}
    </div></div>
  );
}
