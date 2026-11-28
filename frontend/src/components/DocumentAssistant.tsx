import { useEffect, useMemo, useState, type ChangeEvent } from "react";
import { AlertTriangle, Bot, CheckCircle2, FileText, ShieldCheck, Sparkles, Upload } from "lucide-react";
import api from "../services/api";
import type { ManagedFile } from "../types";

type DocumentSuggestion = {
  index: number;
  source: string;
  replacement: string;
  reason: string;
  location: string;
};

type Analysis = {
  filename: string;
  file_type: string;
  summary: string;
  issues: { title: string; reason: string; segment_index: number | null }[];
  suggestions: DocumentSuggestion[];
  provider: string;
  ai_available: boolean;
  context_sharing_enabled: boolean;
  message: string;
  truncated: boolean;
};

type Preview = {
  file_type: string;
  text?: string;
  tables?: string[][][];
  page_count?: number | null;
  scanned_or_empty?: boolean;
  truncated?: boolean;
};

type FixPreview = {
  preview_token: string;
  preview_text: string;
  changed: string;
  download_filename: string;
  expires_in: number;
  original_unchanged: boolean;
};

function getError(error: unknown, fallback: string): string {
  if (error && typeof error === "object" && "response" in error) {
    const detail = (error as { response?: { data?: { detail?: string } } }).response?.data?.detail;
    if (detail) return String(detail);
  }
  return fallback;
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

export default function DocumentAssistant({
  files, initialFileId, onFilesChanged, onOpenSpreadsheet, onRecordActivity,
}: {
  files: ManagedFile[];
  initialFileId?: number;
  onFilesChanged: () => Promise<void>;
  onOpenSpreadsheet: (file?: ManagedFile) => void;
  onRecordActivity: (fileId: number) => void;
}) {
  const [selectedId, setSelectedId] = useState<number>();
  const [preview, setPreview] = useState<Preview>();
  const [pdfUrl, setPdfUrl] = useState("");
  const [analysis, setAnalysis] = useState<Analysis>();
  const [selectedSuggestions, setSelectedSuggestions] = useState<number[]>([]);
  const [fixPreview, setFixPreview] = useState<FixPreview>();
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const supportedFiles = useMemo(() => files.filter(file =>
    file.file_type === "pdf" || file.file_type === "docx" || file.is_spreadsheet,
  ), [files]);
  const selectedFile = supportedFiles.find(file => file.id === selectedId);

  useEffect(() => {
    if (initialFileId && supportedFiles.some(file => file.id === initialFileId)) {
      setSelectedId(initialFileId);
    }
  }, [initialFileId, supportedFiles]);

  useEffect(() => {
    if (selectedId && !supportedFiles.some(file => file.id === selectedId)) {
      setSelectedId(undefined);
      setPreview(undefined);
      setAnalysis(undefined);
      setFixPreview(undefined);
      onOpenSpreadsheet(undefined);
    }
  }, [selectedId, supportedFiles, onOpenSpreadsheet]);

  useEffect(() => {
    if (!selectedFile || selectedFile.is_spreadsheet) {
      setPreview(undefined);
      setAnalysis(undefined);
      setFixPreview(undefined);
      setPdfUrl("");
      return;
    }
    let active = true;
    let createdUrl = "";
    setBusy(true);
    setError("");
    setAnalysis(undefined);
    setFixPreview(undefined);
    setPdfUrl("");
    void api.get<Preview>(`/api/files/${selectedFile.id}/preview`).then(response => {
      if (active) setPreview(response.data);
    }).catch(reason => {
      if (active) setError(getError(reason, "The document preview could not be loaded."));
    }).finally(() => {
      if (active) setBusy(false);
    });
    if (selectedFile.file_type === "pdf") {
      void api.get<Blob>(`/api/files/${selectedFile.id}/content`, { responseType: "blob" })
        .then(response => {
          if (!active) return;
          createdUrl = URL.createObjectURL(response.data);
          setPdfUrl(createdUrl);
        })
        .catch(reason => {
          if (active) setError(getError(reason, "The PDF page preview could not be loaded."));
        });
    } else {
      setPdfUrl("");
    }
    return () => {
      active = false;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [selectedFile?.id, selectedFile?.file_type, selectedFile?.is_spreadsheet]);

  function chooseFile(id: number | undefined) {
    setSelectedId(id);
    setError("");
    setNotice("");
    setAnalysis(undefined);
    setFixPreview(undefined);
    setSelectedSuggestions([]);
    const file = supportedFiles.find(item => item.id === id);
    if (file?.is_spreadsheet) {
      onRecordActivity(file.id);
      onOpenSpreadsheet(file);
    } else {
      onOpenSpreadsheet(undefined);
      if (file) onRecordActivity(file.id);
    }
  }

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const selected = event.target.files?.[0];
    event.target.value = "";
    if (!selected) return;
    const form = new FormData();
    form.append("file", selected);
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await api.post<ManagedFile>("/api/files/upload", form);
      await onFilesChanged();
      setNotice(`${response.data.filename} was imported. Original file contents are kept locally.`);
      setSelectedId(response.data.id);
      setSelectedSuggestions([]);
      setAnalysis(undefined);
      setFixPreview(undefined);
      onRecordActivity(response.data.id);
      if (response.data.is_spreadsheet) onOpenSpreadsheet(response.data);
      else onOpenSpreadsheet(undefined);
    } catch (reason) {
      setError(getError(reason, "The file could not be imported."));
    } finally {
      setBusy(false);
    }
  }

  async function analyze() {
    if (!selectedFile || selectedFile.is_spreadsheet) return;
    setBusy(true);
    setError("");
    setNotice("");
    setFixPreview(undefined);
    try {
      const response = await api.post<Analysis>(`/api/files/${selectedFile.id}/analyze`, { question });
      setAnalysis(response.data);
      setSelectedSuggestions([]);
      setNotice("Analysis completed. Review each finding before applying selected text changes.");
    } catch (reason) {
      setError(getError(reason, "The document could not be analyzed."));
    } finally {
      setBusy(false);
    }
  }

  async function previewChanges() {
    if (!selectedFile || !analysis || !selectedSuggestions.length) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const replacements = analysis.suggestions
        .filter(suggestion => selectedSuggestions.includes(suggestion.index))
        .map(({ index, source, replacement }) => ({ index, source, replacement }));
      const response = await api.post<FixPreview>(`/api/files/${selectedFile.id}/fix-preview`, { replacements });
      setFixPreview(response.data);
      setNotice("A corrected copy is ready to preview. The imported original has not been changed.");
    } catch (reason) {
      setError(getError(reason, "A corrected copy could not be prepared."));
    } finally {
      setBusy(false);
    }
  }

  async function confirmDownload() {
    if (!selectedFile || !fixPreview) return;
    setBusy(true);
    setError("");
    try {
      const response = await api.get<Blob>(
        `/api/files/${selectedFile.id}/fix-download/${fixPreview.preview_token}`,
        { responseType: "blob" },
      );
      saveBlob(response.data, fixPreview.download_filename);
      setNotice(`Downloaded ${fixPreview.download_filename}. The original remains unchanged.`);
      setFixPreview(undefined);
    } catch (reason) {
      setError(getError(reason, "The corrected copy could not be downloaded. Prepare a new preview and try again."));
    } finally {
      setBusy(false);
    }
  }

  function toggleSuggestion(index: number) {
    setSelectedSuggestions(current => current.includes(index)
      ? current.filter(value => value !== index)
      : [...current, index]);
  }

  return (
    <section className="panel-page document-assistant">
      <header className="file-page-heading">
        <div><h2>AI Assistant</h2><p>Import a workbook or document to preview it, review findings, and create a corrected copy.</p></div>
        <label className="primary upload-button"><Upload size={16} aria-hidden="true" />
          {busy ? "Working..." : "Import file"}
          <input aria-label="Import a file for AI assistance" type="file"
            accept=".xlsx,.xls,.csv,.pdf,.docx" onChange={event => void upload(event)} disabled={busy} />
        </label>
      </header>
      <div className="assistant-file-picker">
        <label htmlFor="assistant-file">Choose an imported file</label>
        <select id="assistant-file" value={selectedId ?? ""} onChange={event => {
          const value = Number(event.target.value);
          chooseFile(Number.isInteger(value) && value > 0 ? value : undefined);
        }}>
          <option value="">Import or select a file first…</option>
          {supportedFiles.map(file => <option key={file.id} value={file.id}>
            {file.filename} · {file.file_type.toUpperCase()}
          </option>)}
        </select>
      </div>
      {error && <div className="error-banner" role="alert">{error}</div>}
      {notice && <div className="success-banner" role="status">{notice}</div>}
      <p className="privacy-note"><ShieldCheck size={17} aria-hidden="true" />
        Document content is sent to the configured AI provider only when AI is enabled and context sharing is opted in under Settings.</p>

      {!selectedFile && <div className="file-empty-state">
        <span className="empty-icon"><Bot size={24} aria-hidden="true" /></span>
        <h3>Import a file to begin</h3>
        <p>Excel and CSV files open in the spreadsheet workspace. PDF and DOCX files get document previews and review tools.</p>
      </div>}

      {selectedFile?.is_spreadsheet && <div className="assistant-spreadsheet-note">
        <FileText size={18} aria-hidden="true" />
        <span><strong>{selectedFile.filename}</strong> is open in the spreadsheet workspace. Use its AI panel below to ask questions about actual worksheet data.</span>
      </div>}

      {selectedFile && !selectedFile.is_spreadsheet && (
        <div className="document-assistant-grid">
          <section className="document-viewer-card">
            <header><h3>Document preview</h3><span>{preview?.file_type.toUpperCase()}
              {preview?.page_count ? ` · ${preview.page_count} pages` : ""}</span></header>
            {busy && !preview && <div className="document-loading"><span className="loading-spinner" /> Loading document…</div>}
            {preview?.scanned_or_empty && <div className="warning-banner"><AlertTriangle size={16} aria-hidden="true" />
              No selectable text was extracted. Scanned PDFs require OCR, which is not included.</div>}
            {preview?.file_type === "pdf" && pdfUrl && <iframe className="pdf-preview-frame" title={`Preview of ${selectedFile.filename}`} src={pdfUrl} />}
            {preview?.text && <pre className="document-text-preview">{preview.text}</pre>}
            {preview?.tables?.length ? <div className="document-table-list">
              <h4>Extracted table content</h4>
              {preview.tables.slice(0, 5).map((table, tableIndex) => <div key={tableIndex} className="document-table-scroll">
                <table><tbody>{table.slice(0, 12).map((row, rowIndex) => <tr key={rowIndex}>
                  {row.slice(0, 8).map((cell, cellIndex) => <td key={cellIndex}>{cell}</td>)}
                </tr>)}</tbody></table>
              </div>)}
            </div> : null}
            {preview?.truncated && <p className="settings-note">Only a bounded preview is shown to keep large documents responsive.</p>}
          </section>

          <section className="document-analysis-card">
            <header><h3><Sparkles size={17} aria-hidden="true" /> Review with AI</h3></header>
            <label className="assistant-question">What should I look for?
              <input value={question} maxLength={1000} onChange={event => setQuestion(event.target.value)}
                placeholder="Optional: summarize, check consistency, or improve wording" />
            </label>
            <button type="button" className="primary" onClick={() => void analyze()}
              disabled={busy || !preview || preview.scanned_or_empty}>
              {busy ? "Analyzing..." : "Analyze document"}
            </button>
            {analysis && <>
              <div className="document-summary"><strong>Summary</strong><p>{analysis.summary}</p>
                <small>{analysis.provider === "local" ? "Local extraction" : `Provider: ${analysis.provider}`}</small>
              </div>
              {analysis.message && <div className="warning-banner"><AlertTriangle size={16} aria-hidden="true" />{analysis.message}</div>}
              {analysis.truncated && <div className="warning-banner"><AlertTriangle size={16} aria-hidden="true" />
                Analysis used a bounded excerpt. Review the full original document before applying changes.</div>}
              {!!analysis.issues.length && <div className="document-issues"><h4>Findings</h4>
                {analysis.issues.map((issue, index) => <article key={`${issue.title}-${index}`}>
                  <strong>{issue.title}</strong><p>{issue.reason}</p>
                </article>)}
              </div>}
              {!!analysis.suggestions.length && <div className="document-suggestions">
                <h4>Review suggestions</h4>
                <div className="suggestion-actions">
                  <button type="button" onClick={() => setSelectedSuggestions([])} disabled={busy}>Review individually</button>
                  <button type="button" onClick={() => setSelectedSuggestions(analysis.suggestions.map(item => item.index))}
                    disabled={busy}>Select all for automatic fix</button>
                </div>
                {analysis.suggestions.map(suggestion => <label className="document-suggestion" key={suggestion.index}>
                  <input type="checkbox" checked={selectedSuggestions.includes(suggestion.index)}
                    onChange={() => toggleSuggestion(suggestion.index)} disabled={busy} />
                  <span><strong>{suggestion.location}: {suggestion.reason}</strong>
                    <span className="suggestion-before">{suggestion.source}</span>
                    <span className="suggestion-after">{suggestion.replacement}</span></span>
                </label>)}
                <button type="button" className="primary" onClick={() => void previewChanges()}
                  disabled={busy || !selectedSuggestions.length}>Preview selected changes</button>
              </div>}
            </>}
          </section>
        </div>
      )}

      {fixPreview && <section className="corrected-preview-card" aria-live="polite">
        <header><div><h3><CheckCircle2 size={18} aria-hidden="true" /> Corrected copy preview</h3>
          <p>Changes: {fixPreview.changed || "none"}</p></div></header>
        {selectedFile?.file_type === "pdf" && <div className="warning-banner">
          The new PDF is a text-first reflowed copy; original page layout, images, and exact table placement are not preserved.
        </div>}
        {selectedFile?.file_type === "docx" && <div className="warning-banner">
          Paragraph styles are retained, but detailed inline run formatting may change. The imported DOCX remains unchanged.
        </div>}
        <pre className="document-text-preview">{fixPreview.preview_text}</pre>
        <button type="button" className="primary" onClick={() => void confirmDownload()} disabled={busy}>
          Confirm &amp; download corrected copy
        </button>
        <small>Preview expires in {Math.ceil(fixPreview.expires_in / 60)} minutes.</small>
      </section>}
    </section>
  );
}
