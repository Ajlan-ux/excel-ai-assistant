import { useEffect, useMemo, useState } from "react";
import { Bot, Check, Clipboard, RotateCcw, Send, Sparkles, Trash2 } from "lucide-react";
import api from "../services/api";
import type { SheetData } from "../types";

type ChartRecommendation = {
  chart_type: "bar" | "line" | "pie" | "area" | "donut";
  x_axis: string;
  y_axis: string;
  reason: string;
};

type SpreadsheetAction = {
  kind: "remove_duplicates" | "remove_empty_columns" | "sort_by" | "calculate_total" | "find_missing" | "fill_missing" | "create_chart";
  column?: string;
  columns?: string[];
  ascending?: boolean;
  missing_strategy?: "drop_rows" | "fill" | "ffill" | "bfill" | "mean" | "median" | "mode" | "zero";
  fill_value?: string | number;
  x_axis?: string;
  y_axis?: string;
  chart_type?: ChartRecommendation["chart_type"];
};

type Suggestion = {
  action: SpreadsheetAction | null;
  description: string;
  destructive: boolean;
  examples?: unknown;
};

type ChatMessage = {
  role: "user" | "assistant";
  text: string;
  provider?: string;
  action?: SpreadsheetAction;
  preview?: Record<string, unknown>;
  chart?: ChartRecommendation;
  verifiedData?: unknown;
  recoveryToken?: string;
};

function getError(error: unknown, fallback: string): string {
  if (error && typeof error === "object" && "response" in error) {
    const detail = (error as { response?: { data?: { detail?: string } } }).response?.data?.detail;
    if (detail) return String(detail);
  }
  return fallback;
}

function isNetworkUnavailable(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;
  if ("code" in error && (error.code === "ERR_NETWORK" || error.code === "ECONNABORTED")) return true;
  return !("response" in error) || !(error as { response?: unknown }).response;
}

function greeting(workbookName?: string, sheetName?: string): ChatMessage {
  return {
    role: "assistant",
    text: workbookName && sheetName
      ? `I’m ready to help with ${workbookName} → ${sheetName}. I calculate spreadsheet facts from the workbook; external AI sharing is controlled in Settings.`
      : "Open a workbook to ask questions about its actual spreadsheet data.",
  };
}

export default function AIChatPanel({
  workbookId, workbookName, sheetName, sheet, selectedRows = [], selectedColumns = [],
  onChartRecommendation, onActionCompleted,
}: {
  workbookId?: number;
  workbookName?: string;
  sheetName?: string;
  sheet?: SheetData;
  selectedRows?: number[];
  selectedColumns?: string[];
  onChartRecommendation?: (chart: ChartRecommendation) => void;
  onActionCompleted?: () => Promise<void> | void;
}) {
  const storageKey = `excel-ai-chat:${workbookId ?? "none"}:${sheetName ?? "none"}`;
  const [messages, setMessages] = useState<ChatMessage[]>(() => {
    try {
      const saved = sessionStorage.getItem(storageKey);
      return saved ? JSON.parse(saved) as ChatMessage[] : [greeting(workbookName, sheetName)];
    } catch {
      return [greeting(workbookName, sheetName)];
    }
  });
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [disconnected, setDisconnected] = useState(false);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [cleaningBusy, setCleaningBusy] = useState(false);
  const columns = sheet?.columns ?? [];
  const numericColumn = useMemo(() => columns.find(column =>
    sheet?.rows.some(row => typeof row[column] === "number"),
  ), [columns, sheet]);

  useEffect(() => {
    try {
      const saved = sessionStorage.getItem(storageKey);
      setMessages(saved ? JSON.parse(saved) as ChatMessage[] : [greeting(workbookName, sheetName)]);
    } catch {
      setMessages([greeting(workbookName, sheetName)]);
    }
    setSuggestions([]);
    setError("");
  }, [storageKey, workbookName, sheetName]);

  useEffect(() => {
    try {
      sessionStorage.setItem(storageKey, JSON.stringify(messages.slice(-40)));
    } catch {
      setError("Conversation history could not be saved in this browser session.");
    }
  }, [messages, storageKey]);

  async function send(textOverride?: string) {
    const text = (textOverride ?? input).trim();
    if (!text || busy) return;
    const history = messages.slice(-8).map(message => ({ role: message.role, content: message.text }));
    setMessages(previous => [...previous, { role: "user", text }]);
    setInput("");
    setBusy(true);
    setError("");
    try {
      const response = await api.post("/api/ai/chat", {
        workbook_id: workbookId,
        workbook_name: workbookName,
        sheet_name: sheetName,
        message: text,
        selected_rows: selectedRows,
        selected_columns: selectedColumns,
        history,
      });
      setDisconnected(false);
      setMessages(previous => [...previous, {
        role: "assistant",
        text: response.data.message,
        provider: response.data.provider,
        action: response.data.action,
        preview: response.data.action_preview,
        chart: response.data.chart_recommendation,
        verifiedData: response.data.verified_data,
      }]);
    } catch (err) {
      setError(getError(err, "AI service is unavailable. Check Settings or try again."));
      setDisconnected(isNetworkUnavailable(err));
    } finally {
      setBusy(false);
    }
  }

  function newConversation() {
    setMessages([greeting(workbookName, sheetName)]);
    setSuggestions([]);
    setError("");
    setInput("");
  }

  async function copyResponse(text: string) {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      setError("Clipboard access was denied. Select and copy the response manually.");
    }
  }

  async function loadCleaningSuggestions() {
    if (!workbookId || !sheetName) return;
    setCleaningBusy(true);
    setError("");
    try {
      const response = await api.post("/api/ai/clean-suggestions", {
        workbook_id: workbookId, sheet_name: sheetName,
        selected_rows: selectedRows, selected_columns: selectedColumns,
      });
      setSuggestions(response.data.suggestions);
      setDisconnected(false);
    } catch (err) {
      setError(getError(err, "Could not inspect this worksheet."));
      setDisconnected(isNetworkUnavailable(err));
    } finally {
      setCleaningBusy(false);
    }
  }

  async function executeAction(action: SpreadsheetAction, preview?: Record<string, unknown>) {
    if (!workbookId || !sheetName) return;
    if (preview?.will_modify_workbook && !window.confirm("This action changes the workbook. Apply the reviewed action?")) return;
    setBusy(true);
    setError("");
    try {
      const response = await api.post("/api/ai/execute-action", {
        workbook_id: workbookId, sheet_name: sheetName, action, confirmed: true,
      });
      setDisconnected(false);
      const result = response.data as Record<string, unknown>;
      setMessages(previous => [...previous, {
        role: "assistant",
        text: `Action completed: ${JSON.stringify(result, null, 2)}`,
        recoveryToken: typeof result.recovery_token === "string" ? result.recovery_token : undefined,
      }]);
      await onActionCompleted?.();
    } catch (err) {
      setError(getError(err, "The spreadsheet action could not be completed."));
      setDisconnected(isNetworkUnavailable(err));
    } finally {
      setBusy(false);
    }
  }

  async function undoAction(token: string) {
    if (!workbookId) return;
    setBusy(true);
    setError("");
    try {
      await api.post("/api/ai/undo-action", { workbook_id: workbookId, recovery_token: token });
      setDisconnected(false);
      setMessages(previous => [...previous, { role: "assistant", text: "The workbook was restored to its pre-action version." }]);
      await onActionCompleted?.();
    } catch (err) {
      setError(getError(err, "Could not restore the workbook snapshot."));
      setDisconnected(isNetworkUnavailable(err));
    } finally {
      setBusy(false);
    }
  }

  const suggestedQuestions = [
    "Summarize this worksheet",
    numericColumn ? `Calculate total ${numericColumn}` : "Find missing values",
    "Find duplicate records",
  ];

  return (
    <section className="ai-panel">
      <header>
        <Bot size={17} /><span>Excel Assistant</span>
        <small>{workbookName ? `${workbookName} · ${sheetName}` : "No workbook selected"}</small>
        <span className={disconnected ? "chat-connection disconnected" : "chat-connection"} role="status">
          {disconnected ? "Disconnected" : workbookId ? "Ready" : "No workbook"}
        </span>
        <button title="New conversation" aria-label="New conversation" onClick={newConversation}><RotateCcw size={15} /></button>
      </header>
      <div className="ai-context-note">{selectedRows.length > 0
        ? `Using selected rows: ${selectedRows.join(", ")}`
        : workbookId ? `Workbook context: ${sheetName || "worksheet"}` : "Open a workbook to start a data-aware conversation."}</div>
      <div className="chat-messages" role="log" aria-label="Assistant conversation" aria-live="polite" aria-relevant="additions text">
        {messages.map((message, index) => (
          <div key={`${index}-${message.role}`} className={`chat-message ${message.role}`}>
            <div>{message.text}</div>
            {message.role === "assistant" && message.provider && <small className="ai-provider-label">{message.provider} · calculated values are workbook-derived</small>}
            {message.role === "assistant" && message.verifiedData !== undefined && message.verifiedData !== null &&
              <details className="verified-data"><summary>Workbook-calculated details</summary>
                <pre>{JSON.stringify(message.verifiedData, null, 2)}</pre>
              </details>}
            {message.role === "assistant" && message.preview && (
              <details className="action-preview" open>
                <summary>Review action preview</summary>
                <pre>{JSON.stringify(message.preview, null, 2)}</pre>
                {message.action && <button className="primary" onClick={() => void executeAction(message.action!, message.preview)}
                  disabled={busy}>Confirm and apply</button>}
              </details>
            )}
            {message.chart && <div className="chart-recommendation">
              <b>{message.chart.chart_type} chart: {message.chart.y_axis} by {message.chart.x_axis}</b>
              <p>{message.chart.reason}</p>
              <button onClick={() => onChartRecommendation?.(message.chart!)} disabled={!onChartRecommendation}>Open chart</button>
            </div>}
            {message.recoveryToken && <button className="recovery-button" onClick={() => void undoAction(message.recoveryToken!)} disabled={busy}>
              <RotateCcw size={14} /> Undo this workbook change
            </button>}
            {message.role === "assistant" && <button className="copy-response" title="Copy response" aria-label="Copy response"
              onClick={() => void copyResponse(message.text)}><Clipboard size={13} /></button>}
          </div>
        ))}
        {busy && <div className="chat-message assistant" role="status">Thinking…</div>}
        {disconnected && <div className="ai-chat-disconnected" role="status">
          Assistant service is unreachable. Check that the backend is running, then retry your request.
        </div>}
        {error && !disconnected && <div className="ai-chat-error" role="alert">{error}</div>}
        {suggestions.length > 0 && <div className="cleaning-suggestions">
          <b>Cleaning review</b>
          {suggestions.map((suggestion, index) => <article key={index}>
            <span>{suggestion.description}</span>
            {suggestion.examples !== undefined ? <pre>{JSON.stringify(suggestion.examples, null, 2)}</pre> : null}
            {suggestion.action && <button className="primary" disabled={busy}
              onClick={() => void executeAction(suggestion.action!, {
                kind: suggestion.action?.kind, will_modify_workbook: suggestion.destructive,
              })}>Review and apply</button>}
          </article>)}
        </div>}
      </div>
      <div className="chat-tools">
        <button onClick={() => void loadCleaningSuggestions()} disabled={!workbookId || cleaningBusy}>
          <Sparkles size={14} /> {cleaningBusy ? "Inspecting…" : "Cleaning suggestions"}
        </button>
        <button onClick={newConversation}><Trash2 size={14} /> Clear / new</button>
      </div>
      <div className="suggested-questions">
        {suggestedQuestions.map(question => <button key={question} onClick={() => void send(question)} disabled={busy || !workbookId}>{question}</button>)}
      </div>
      <div className="chat-input">
        <input value={input} onChange={event => setInput(event.target.value)}
          onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); void send(); } }}
          placeholder="Ask about this worksheet…" disabled={!workbookId} />
        <button aria-label="Send" onClick={() => void send()} disabled={busy || !input.trim()}><Send size={16} /></button>
      </div>
    </section>
  );
}
