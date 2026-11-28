import { useEffect, useMemo, useState, type ChangeEvent } from "react";
import { ArrowDownToLine, File, FileSpreadsheet, FileText, Pencil, Search, Trash2, Upload, X } from "lucide-react";
import api from "../services/api";
import type { ManagedFile } from "../types";

type Preview = {
  id: number;
  filename: string;
  file_type: string;
  text?: string;
  tables?: string[][][];
  page_count?: number | null;
  scanned_or_empty?: boolean;
  truncated?: boolean;
};

function getError(error: unknown, fallback: string): string {
  if (error && typeof error === "object" && "response" in error) {
    const detail = (error as { response?: { data?: { detail?: string } } }).response?.data?.detail;
    if (detail) return String(detail);
  }
  return fallback;
}

function formatSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.ceil(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function FileIcon({ file }: { file: ManagedFile }) {
  if (file.is_spreadsheet) return <FileSpreadsheet size={18} aria-hidden="true" />;
  if (file.file_type === "pdf" || file.file_type === "docx") return <FileText size={18} aria-hidden="true" />;
  return <File size={18} aria-hidden="true" />;
}

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function FileManagement({
  files, onFilesChanged, onOpenSpreadsheet, onRecordActivity,
}: {
  files: ManagedFile[];
  onFilesChanged: () => Promise<void>;
  onOpenSpreadsheet: (file: ManagedFile) => void;
  onRecordActivity: (fileId: number) => void;
}) {
  const [query, setQuery] = useState("");
  const [sortBy, setSortBy] = useState<"date" | "name" | "type">("date");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [renameTarget, setRenameTarget] = useState<ManagedFile>();
  const [renameValue, setRenameValue] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<ManagedFile>();
  const [preview, setPreview] = useState<Preview>();
  const [previewBusy, setPreviewBusy] = useState(false);
  const [pdfUrl, setPdfUrl] = useState("");

  useEffect(() => {
    if (!renameTarget && !deleteTarget && !preview) return;
    const previousFocus = document.activeElement as HTMLElement | null;
    const dialog = document.querySelector<HTMLElement>(".file-dialog, .file-preview-dialog");
    const focusable = () => dialog?.querySelectorAll<HTMLElement>(
      "button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href]",
    );
    const first = focusable()?.[0];
    first?.focus();
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        if (!busy) {
          setRenameTarget(undefined);
          setDeleteTarget(undefined);
          setPreview(undefined);
        }
        return;
      }
      if (event.key !== "Tab") return;
      const controls = focusable();
      if (!controls?.length) return;
      const firstControl = controls[0];
      const lastControl = controls[controls.length - 1];
      if (event.shiftKey && document.activeElement === firstControl) {
        event.preventDefault();
        lastControl.focus();
      } else if (!event.shiftKey && document.activeElement === lastControl) {
        event.preventDefault();
        firstControl.focus();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      previousFocus?.focus();
    };
  }, [renameTarget?.id, deleteTarget?.id, preview?.id, busy]);

  const visibleFiles = useMemo(() => {
    const normalizedQuery = query.trim().toLocaleLowerCase();
    return [...files]
      .filter(file => file.filename.toLocaleLowerCase().includes(normalizedQuery))
      .sort((left, right) => {
        if (sortBy === "name") return left.filename.localeCompare(right.filename);
        if (sortBy === "type") return left.file_type.localeCompare(right.file_type) ||
          left.filename.localeCompare(right.filename);
        return new Date(right.uploaded_at).getTime() - new Date(left.uploaded_at).getTime();
      });
  }, [files, query, sortBy]);

  useEffect(() => {
    if (!preview || preview.file_type !== "pdf") {
      setPdfUrl("");
      return;
    }
    let active = true;
    let createdUrl = "";
    void api.get<Blob>(`/api/files/${preview.id}/content`, { responseType: "blob" })
      .then(response => {
        if (!active) return;
        createdUrl = URL.createObjectURL(response.data);
        setPdfUrl(createdUrl);
      })
      .catch(reason => setError(getError(reason, "The PDF preview could not be loaded.")));
    return () => {
      active = false;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [preview?.id, preview?.file_type]);

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const selected = event.target.files?.[0];
    event.target.value = "";
    if (!selected) return;
    setBusy(true);
    setError("");
    setNotice("");
    const form = new FormData();
    form.append("file", selected);
    try {
      const response = await api.post("/api/files/upload", form);
      await onFilesChanged();
      setNotice(`${response.data.filename} was imported successfully.`);
    } catch (reason) {
      setError(getError(reason, "The file could not be imported."));
    } finally {
      setBusy(false);
    }
  }

  async function openFile(file: ManagedFile) {
    if (!file.available) {
      setError("This file is missing from managed storage. It was not changed.");
      return;
    }
    setError("");
    setNotice("");
    onRecordActivity(file.id);
    if (file.is_spreadsheet) {
      onOpenSpreadsheet(file);
      return;
    }
    setPreviewBusy(true);
    try {
      const response = await api.get(`/api/files/${file.id}/preview`);
      setPreview({ id: file.id, filename: file.filename, ...response.data });
    } catch (reason) {
      setError(getError(reason, "The file could not be previewed."));
    } finally {
      setPreviewBusy(false);
    }
  }

  async function download(file: ManagedFile) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await api.get<Blob>(`/api/files/${file.id}/download`, { responseType: "blob" });
      saveBlob(response.data, file.filename);
      setNotice(`${file.filename} was downloaded.`);
    } catch (reason) {
      setError(getError(reason, "The file could not be downloaded."));
    } finally {
      setBusy(false);
    }
  }

  async function rename() {
    if (!renameTarget || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api.patch(`/api/files/${renameTarget.id}`, { filename: renameValue });
      await onFilesChanged();
      setNotice(`${renameValue} was renamed successfully.`);
      setRenameTarget(undefined);
    } catch (reason) {
      setError(getError(reason, "The file could not be renamed."));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!deleteTarget || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await api.delete(`/api/files/${deleteTarget.id}`);
      await onFilesChanged();
      setNotice(response.data.file_missing
        ? `${deleteTarget.filename} was removed from the library; its stored file was already missing.`
        : `${deleteTarget.filename} and its stored copy were deleted.`);
      setDeleteTarget(undefined);
      if (preview?.id === deleteTarget.id) setPreview(undefined);
    } catch (reason) {
      setError(getError(reason, "The file could not be deleted."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel-page file-management">
      <header className="file-page-heading">
        <div><h2>File Management</h2><p>Manage imported spreadsheets and documents stored in this workspace.</p></div>
        <label className="primary upload-button"><Upload size={16} aria-hidden="true" />
          {busy ? "Working..." : "Import file"}
          <input aria-label="Import Excel, PDF, or Word file" type="file"
            accept=".xlsx,.xls,.csv,.pdf,.docx" onChange={event => void upload(event)} disabled={busy} />
        </label>
      </header>
      <div className="file-management-toolbar">
        <label className="file-search"><Search size={16} aria-hidden="true" />
          <input value={query} onChange={event => setQuery(event.target.value)}
            placeholder="Search by filename" aria-label="Search files by filename" />
        </label>
        <label className="file-sort">Sort by
          <select value={sortBy} onChange={event => setSortBy(event.target.value as typeof sortBy)}>
            <option value="date">Upload date</option><option value="name">Name</option><option value="type">File type</option>
          </select>
        </label>
        <span className="file-result-count">{visibleFiles.length} of {files.length} files</span>
      </div>
      {error && <div className="error-banner" role="alert">{error}</div>}
      {notice && <div className="success-banner" role="status">{notice}</div>}
      {visibleFiles.length ? (
        <div className="managed-file-list" aria-label="Imported files">
          {visibleFiles.map(file => (
            <article className="managed-file-row" key={file.id}>
              <button type="button" className="managed-file-open" onClick={() => void openFile(file)}
                disabled={!file.available || previewBusy} title={file.is_spreadsheet ? "Open in spreadsheet workspace" : "Preview file"}>
                <span className={`managed-file-icon ${file.file_type}`}><FileIcon file={file} /></span>
                <span className="managed-file-details"><strong>{file.filename}</strong>
                  <small>{file.file_type.toUpperCase()} · {formatSize(file.file_size)} · Uploaded {new Date(file.uploaded_at).toLocaleDateString()}</small>
                  {!file.available && <small className="file-unavailable">Stored file is missing</small>}
                </span>
              </button>
              <div className="managed-file-actions">
                <button type="button" aria-label={`Download ${file.filename}`} title="Download"
                  disabled={!file.available || busy} onClick={() => void download(file)}>
                  <ArrowDownToLine size={17} aria-hidden="true" />
                </button>
                <button type="button" aria-label={`Rename ${file.filename}`} title="Rename"
                  disabled={!file.available || busy} onClick={() => {
                    setRenameTarget(file);
                    setRenameValue(file.filename);
                    setError("");
                  }}>
                  <Pencil size={16} aria-hidden="true" />
                </button>
                <button type="button" className="danger-icon" aria-label={`Delete ${file.filename}`} title="Delete"
                  disabled={busy} onClick={() => { setDeleteTarget(file); setError(""); }}>
                  <Trash2 size={16} aria-hidden="true" />
                </button>
              </div>
            </article>
          ))}
        </div>
      ) : (
        <div className="file-empty-state">
          <span className="empty-icon"><FileSpreadsheet size={24} aria-hidden="true" /></span>
          <h3>{query ? "No files match your search" : "No files imported yet"}</h3>
          <p>{query ? "Try another filename or clear the search." : "Import an Excel, CSV, PDF, or DOCX file to begin."}</p>
        </div>
      )}

      {renameTarget && <div className="modal-backdrop" onMouseDown={event => {
        if (event.target === event.currentTarget && !busy) setRenameTarget(undefined);
      }}><section className="modal file-dialog" role="dialog" aria-modal="true" aria-labelledby="rename-title">
        <header><h3 id="rename-title">Rename file</h3><button type="button" aria-label="Close rename dialog"
          onClick={() => setRenameTarget(undefined)} disabled={busy}><X size={18} /></button></header>
        <label>Filename<input autoFocus value={renameValue} maxLength={255}
          onChange={event => setRenameValue(event.target.value)} onKeyDown={event => {
            if (event.key === "Enter") void rename();
          }} /></label>
        <p className="settings-note">Keep the file extension unchanged.</p>
        <div className="file-dialog-actions"><button type="button" onClick={() => setRenameTarget(undefined)} disabled={busy}>Cancel</button>
          <button type="button" className="primary" onClick={() => void rename()} disabled={busy || !renameValue.trim()}>Save name</button></div>
      </section></div>}

      {deleteTarget && <div className="modal-backdrop" onMouseDown={event => {
        if (event.target === event.currentTarget && !busy) setDeleteTarget(undefined);
      }}><section className="modal file-dialog" role="alertdialog" aria-modal="true" aria-labelledby="delete-title"
        aria-describedby="delete-description">
        <header><h3 id="delete-title">Delete file?</h3><button type="button" aria-label="Close delete dialog"
          onClick={() => setDeleteTarget(undefined)} disabled={busy}><X size={18} /></button></header>
        <p id="delete-description">This permanently removes <strong>{deleteTarget.filename}</strong> from managed storage and deletes its library record. This cannot be undone.</p>
        <div className="file-dialog-actions"><button type="button" onClick={() => setDeleteTarget(undefined)} disabled={busy}>Cancel</button>
          <button type="button" className="danger-button" onClick={() => void remove()} disabled={busy}>Delete file</button></div>
      </section></div>}

      {preview && <div className="modal-backdrop" onMouseDown={event => {
        if (event.target === event.currentTarget) setPreview(undefined);
      }}><section className="modal file-preview-dialog" role="dialog" aria-modal="true"
        aria-labelledby="file-preview-title">
        <header><div><h3 id="file-preview-title">{preview.filename}</h3>
          <p>{preview.file_type.toUpperCase()} preview{preview.page_count ? ` · ${preview.page_count} pages` : ""}</p></div>
          <button type="button" aria-label="Close preview" onClick={() => setPreview(undefined)}><X size={18} /></button></header>
        {preview.file_type === "pdf" && pdfUrl && <iframe className="pdf-preview-frame" title={`Preview of ${preview.filename}`} src={pdfUrl} />}
        {preview.scanned_or_empty && <div className="error-banner">No selectable text was extracted. Scanned PDFs require OCR, which is not included.</div>}
        {preview.text && <pre className="document-text-preview">{preview.text}</pre>}
        {preview.truncated && <p className="settings-note">Preview is limited to the first extracted content for responsiveness.</p>}
      </section></div>}
    </section>
  );
}
