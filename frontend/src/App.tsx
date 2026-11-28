import { useEffect, useMemo, useRef, useState } from "react";
import { Download, FileText, LogOut, Moon, Plus, Save, Sun, Upload, Wand2, Trash2, Sheet, FileSpreadsheet } from "lucide-react";
import Sidebar from "./components/Sidebar";
import SpreadsheetGrid from "./components/SpreadsheetGrid";
import CleaningToolbar, { type CleaningAction } from "./components/CleaningToolbar";
import ChartPanel from "./components/ChartPanel";
import AIChatPanel from "./components/AIChatPanel";
import FormulaModal from "./components/FormulaModal";
import CompareModal from "./components/CompareModal";
import SettingsModal from "./components/SettingsModal";
import SpreadsheetToolbar from "./components/SpreadsheetToolbar";
import FileManagement from "./components/FileManagement";
import DocumentAssistant from "./components/DocumentAssistant";
import UserManagement from "./components/UserManagement";
import AccountSecurity from "./components/AccountSecurity";
import { useAuth } from "./components/AuthGate";
import api from "./services/api";
import type { ManagedFile, Project, SheetData, Workbook } from "./types";

type ChartType = "bar" | "line" | "pie" | "area" | "donut";
type PendingCleaning = { action: CleaningAction; strategy: string };
type CleaningPreview = {
  rowsBefore: number;
  rowsAfter: number;
  columnsBefore: number;
  columnsAfter: number;
  affectedRows: number;
  affectedCells: number;
  affectedColumns: string[];
  examples: string[];
};

function isBlank(value: unknown): boolean {
  return value === null || value === undefined ||
    (typeof value === "string" && value.trim() === "") ||
    (typeof value === "number" && Number.isNaN(value));
}

function standardizedColumnName(column: string): string {
  return column.trim().toLowerCase().replace(" ", "_").replace("-", "_");
}

function createCleaningPreview(sheet: SheetData, action: CleaningAction, strategy: string): CleaningPreview {
  const rows = sheet.rows;
  const blankRows = rows.filter(row => sheet.columns.every(column => isBlank(row[column])));
  const missingRows = rows.filter(row => sheet.columns.some(column => isBlank(row[column])));
  const missingCells = rows.reduce((count, row) =>
    count + sheet.columns.filter(column => isBlank(row[column])).length, 0);
  const emptyColumns = sheet.columns.filter(column => rows.every(row => isBlank(row[column])));
  let affectedRows = 0;
  let affectedCells = 0;
  let affectedColumns: string[] = [];
  let examples: string[] = [];

  if (action === "duplicates") {
    const seen = new Set<string>();
    const duplicates = rows.filter(row => {
      const signature = JSON.stringify(sheet.columns.map(column => row[column] ?? null));
      if (seen.has(signature)) return true;
      seen.add(signature);
      return false;
    });
    affectedRows = duplicates.length;
    examples = duplicates.slice(0, 4).map(row => `Row ${String(row.__row ?? "")}`);
  } else if (action === "missing") {
    affectedRows = missingRows.length;
    affectedCells = missingCells;
    examples = missingRows.slice(0, 4).map(row => `Row ${String(row.__row ?? "")}`);
  } else if (action === "empty") {
    affectedRows = blankRows.length;
    examples = blankRows.slice(0, 4).map(row => `Row ${String(row.__row ?? "")}`);
  } else if (action === "empty_columns") {
    affectedColumns = emptyColumns;
    examples = emptyColumns.slice(0, 4);
  } else {
    const trimmed = rows.map(row => sheet.columns.some(column =>
      typeof row[column] === "string" && row[column] !== row[column].trim()));
    affectedRows = trimmed.filter(Boolean).length;
    affectedCells = rows.reduce((count, row) => count + sheet.columns.filter(column =>
      typeof row[column] === "string" && row[column] !== row[column].trim()).length, 0);
    affectedColumns = sheet.columns.filter(column => column !== standardizedColumnName(column));
    examples = affectedColumns.slice(0, 4).map(column =>
      `${column} → ${standardizedColumnName(column)}`);
  }

  const removedRows = action === "duplicates" || action === "empty" ||
    (action === "missing" && strategy === "drop_rows") ? affectedRows : 0;
  const removedColumns = action === "empty_columns" ? affectedColumns.length : 0;
  return {
    rowsBefore: rows.length,
    rowsAfter: rows.length - removedRows,
    columnsBefore: sheet.columns.length,
    columnsAfter: sheet.columns.length - removedColumns,
    affectedRows,
    affectedCells,
    affectedColumns,
    examples,
  };
}

function cleaningTitle(action: CleaningAction): string {
  return {
    duplicates: "Remove duplicate rows",
    missing: "Handle missing values",
    empty: "Remove empty rows",
    empty_columns: "Remove empty columns",
    standardize: "Standardize worksheet",
  }[action];
}

function cleaningDescription(action: CleaningAction, strategy: string): string {
  if (action === "duplicates") return "Keep the first occurrence of each identical row.";
  if (action === "missing") {
    const labels: Record<string, string> = {
      fill: "Fill blank cells with an empty value",
      drop_rows: "Delete rows that contain one or more blank cells",
      ffill: "Fill blank cells from the preceding row",
      bfill: "Fill blank cells from the following row",
      mean: "Fill numeric blanks with the column mean",
      median: "Fill numeric blanks with the column median",
      mode: "Fill blanks with the most common value",
      zero: "Fill blank cells with zero",
    };
    return labels[strategy] || "Apply the selected missing-value strategy.";
  }
  if (action === "empty") return "Delete rows where every worksheet cell is blank.";
  if (action === "empty_columns") return "Delete columns where every worksheet cell is blank.";
  return "Trim surrounding cell whitespace and normalize column names.";
}

export default function App() {
  const { user, logout } = useAuth();
  const [active, setActive] = useState("Dashboard");
  const [workbooks, setWorkbooks] = useState<Workbook[]>([]);
  const [files, setFiles] = useState<ManagedFile[]>([]);
  const [recentFileIds, setRecentFileIds] = useState<number[]>(() => {
    try {
      const recent = JSON.parse(localStorage.getItem("excel-ai-recent-files") || "[]");
      return Array.isArray(recent) ? recent.filter((id): id is number => Number.isInteger(id)).slice(0, 20) : [];
    } catch {
      return [];
    }
  });
  const [assistantFileId, setAssistantFileId] = useState<number>();
  const [assistantWorkbookId, setAssistantWorkbookId] = useState<number>();
  const [projects, setProjects] = useState<Project[]>([]);
  const [workbookId, setWorkbookId] = useState<number>();
  const [sheetName, setSheetName] = useState("");
  const [sheet, setSheet] = useState<SheetData>();
  const [pastSheets, setPastSheets] = useState<SheetData[]>([]);
  const [futureSheets, setFutureSheets] = useState<SheetData[]>([]);
  const [selectedCell, setSelectedCell] = useState("");
  const [selectedRange, setSelectedRange] = useState("");
  const [selectedColumn, setSelectedColumn] = useState("");
  const [selectedRows, setSelectedRows] = useState<number[]>([]);
  const [quickFilterText, setQuickFilterText] = useState("");
  const [inspection, setInspection] = useState<Record<string, unknown>>();
  const [hasUnsavedChanges, setHasUnsavedChanges] = useState(false);
  const [pendingCleaning, setPendingCleaning] = useState<PendingCleaning>();
  const [analytics, setAnalytics] = useState<Record<string, unknown>>();
  const [groupColumn, setGroupColumn] = useState("");
  const [measureColumn, setMeasureColumn] = useState("");
  const [groupOperation, setGroupOperation] = useState("sum");
  const [groupResult, setGroupResult] = useState<{ group: string; value: number }[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [statusMessage, setStatusMessage] = useState("");
  const [dark, setDark] = useState(() => localStorage.getItem("excel-ai-theme") === "dark");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [formulaOpen, setFormulaOpen] = useState(false);
  const [compareOpen, setCompareOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [chartType, setChartType] = useState<ChartType>("bar");
  const [xAxis, setXAxis] = useState("");
  const [yAxis, setYAxis] = useState("");
  const [chartData, setChartData] = useState<Record<string, unknown>[]>([]);
  const [reports, setReports] = useState<{ filename: string; download_url: string; size: number }[]>([]);
  const loadSheetRequest = useRef(0);

  async function loadWorkbooks() {
    try {
      const response = await api.get<Workbook[]>("/api/workbooks");
      setWorkbooks(response.data);
      if (workbookId && !response.data.some(item => item.id === workbookId)) {
        setWorkbookId(undefined);
        setSheet(undefined);
        setSheetName("");
        setHasUnsavedChanges(false);
        setAssistantWorkbookId(undefined);
      } else if (!workbookId && response.data[0]) {
        await openWorkbook(response.data[0]);
      }
    } catch (err) {
      setError(getApiError(err, import.meta.env.DEV
        ? "FastAPI backend is unavailable. Start the local backend and try again."
        : "The configured backend is unavailable. Check its URL and service status."));
    }
  }

  async function loadProjects() {
    try {
      const response = await api.get<Project[]>("/api/projects");
      setProjects(response.data);
    } catch (err) {
      setError(getApiError(err, import.meta.env.DEV
        ? "FastAPI backend is unavailable. Start the local backend and try again."
        : "The configured backend is unavailable. Check its URL and service status."));
    }
  }

  async function loadFiles() {
    try {
      const response = await api.get<ManagedFile[]>("/api/files");
      setFiles(response.data);
    } catch (err) {
      setError(getApiError(err, "The file library could not be loaded."));
    }
  }

  async function refreshFileLibrary() {
    await Promise.all([loadFiles(), loadWorkbooks()]);
  }

  function recordFileActivity(fileId: number) {
    setRecentFileIds(previous => [fileId, ...previous.filter(id => id !== fileId)].slice(0, 20));
  }

  useEffect(() => {
    localStorage.setItem("excel-ai-recent-files", JSON.stringify(recentFileIds));
  }, [recentFileIds]);

  useEffect(() => { void loadWorkbooks(); void loadFiles(); void loadProjects(); void loadReports(); }, []);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    localStorage.setItem("excel-ai-theme", dark ? "dark" : "light");
  }, [dark]);

  async function openWorkbook(workbook: Workbook) {
    setWorkbookId(workbook.id);
    recordFileActivity(workbook.id);
    const selected = workbook.worksheet_names[0] || "Sheet1";
    setSheetName(selected);
    await loadSheet(workbook.id, selected);
  }

  async function loadSheet(id: number, name: string) {
    const requestId = ++loadSheetRequest.current;
    setBusy(true);
    setError("");
    setStatusMessage("");
    try {
      const response = await api.get<SheetData>(`/api/workbooks/${id}/sheets/${encodeURIComponent(name)}`);
      if (requestId !== loadSheetRequest.current) return;
      setSheet(response.data);
      setHasUnsavedChanges(false);
      setPendingCleaning(undefined);
      setPastSheets([]);
      setFutureSheets([]);
      setSelectedCell("");
      setSelectedRange("");
      setSelectedColumn("");
      setSelectedRows([]);
      setInspection(undefined);
      setAnalytics(undefined);
      setSheetName(name);
      const numericColumns = response.data.columns.filter(column =>
        response.data.rows.some(row => typeof row[column] === "number"),
      );
      const categoryColumn = response.data.columns.find(column => !numericColumns.includes(column))
        || response.data.columns[0] || "";
      setXAxis(categoryColumn);
      setYAxis(numericColumns.find(column => column !== categoryColumn) || "");
      setChartData([]);
    } catch (err) {
      if (requestId === loadSheetRequest.current) setError("The worksheet could not be opened.");
    } finally {
      if (requestId === loadSheetRequest.current) setBusy(false);
    }
  }

  async function upload(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setBusy(true);
    setError("");
    const form = new FormData();
    form.append("file", file);
    try {
      const response = await api.post<ManagedFile>("/api/files/upload", form);
      await refreshFileLibrary();
      recordFileActivity(response.data.id);
      if (response.data.is_spreadsheet) {
        setActive("My Workbooks");
        setAssistantWorkbookId(response.data.id);
        await openWorkbook(response.data);
      } else {
        setAssistantFileId(response.data.id);
        setActive("AI Assistant");
      }
      setStatusMessage(`${response.data.filename} was imported successfully.`);
    } catch (err: unknown) {
      const detail = err && typeof err === "object" && "response" in err
        ? String((err as { response?: { data?: { detail?: string } } }).response?.data?.detail || "Upload failed.")
        : "Upload failed.";
      setError(detail);
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!sheet || !workbookId) return;
    setBusy(true);
    setError("");
    try {
      await api.post(`/api/workbooks/${workbookId}/save?sheet_name=${encodeURIComponent(sheetName)}`, sheet.rows);
      setHasUnsavedChanges(false);
      await loadWorkbooks();
    } catch (err) {
      setError("Failed to save workbook.");
    } finally {
      setBusy(false);
    }
  }

  function requestCleaning(action: CleaningAction, strategy = "fill") {
    if (!sheet) {
      setError("Open a worksheet before cleaning data.");
      return;
    }
    setPendingCleaning({ action, strategy });
    setError("");
  }

  function cleaningResultMessage(action: CleaningAction, result: Record<string, unknown>, preview: CleaningPreview) {
    const format = (value: unknown, fallback: number) =>
      Number(value ?? fallback).toLocaleString();
    if (action === "duplicates") {
      return `Removed ${format(result.removed, preview.affectedRows)} duplicate rows; ${format(result.remaining_rows, preview.rowsAfter)} rows remain.`;
    }
    if (action === "empty") {
      return `Removed ${format(result.removed, preview.affectedRows)} empty rows; ${format(result.remaining_rows, preview.rowsAfter)} rows remain.`;
    }
    if (action === "empty_columns") {
      const removed = Array.isArray(result.removed) ? result.removed.length : preview.affectedColumns.length;
      return `Removed ${removed.toLocaleString()} empty columns; ${format(result.remaining_columns, preview.columnsAfter)} columns remain.`;
    }
    if (action === "missing") {
      const affected = result.affected_cells ?? result.affected_rows ?? preview.affectedCells;
      return `Handled ${format(affected, 0)} missing ${result.affected_cells === undefined ? "row(s)" : "cell(s)"}; rows ${format(result.before, preview.rowsBefore)} → ${format(result.after, preview.rowsAfter)}.`;
    }
    return `Standardized worksheet values in ${format(result.row_count, preview.rowsBefore)} rows; ${preview.affectedCells.toLocaleString()} cell value(s) and ${preview.affectedColumns.length.toLocaleString()} header(s) were identified for cleanup.`;
  }

  async function applyCleaning() {
    if (!workbookId || !sheetName || !sheet || !pendingCleaning) return;
    const { action, strategy } = pendingCleaning;
    const preview = createCleaningPreview(sheet, action, strategy);
    setBusy(true);
    setError("");
    setStatusMessage("");
    try {
      if (hasUnsavedChanges) {
        await api.post(`/api/workbooks/${workbookId}/save?sheet_name=${encodeURIComponent(sheetName)}`, sheet.rows);
        setHasUnsavedChanges(false);
      }
      let result: Record<string, unknown>;
      switch (action) {
        case "duplicates":
          result = (await api.post("/api/clean/duplicates", { workbook_id: workbookId, sheet_name: sheetName })).data;
          break;
        case "missing":
          result = (await api.post("/api/clean/missing-values", { workbook_id: workbookId, sheet_name: sheetName, strategy, fill_value: "" })).data;
          break;
        case "empty":
          result = (await api.post("/api/clean/empty-rows", { workbook_id: workbookId, sheet_name: sheetName })).data;
          break;
        case "empty_columns":
          result = (await api.post("/api/clean/empty-columns", { workbook_id: workbookId, sheet_name: sheetName })).data;
          break;
        case "standardize":
          result = (await api.post("/api/clean/standardize", { workbook_id: workbookId, sheet_name: sheetName, operations: ["trim", "column_names"] })).data;
          break;
      }
      await loadSheet(workbookId, sheetName);
      await loadWorkbooks();
      setPendingCleaning(undefined);
      setStatusMessage(cleaningResultMessage(action, result, preview));
    } catch (err) {
      setError(getApiError(err, "The cleaning operation could not be completed."));
    } finally {
      setBusy(false);
    }
  }

  function renderCleaningPreview() {
    if (!pendingCleaning || !sheet) return null;
    const preview = createCleaningPreview(sheet, pendingCleaning.action, pendingCleaning.strategy);
    const removableRows = pendingCleaning.action === "duplicates" || pendingCleaning.action === "empty" ||
      (pendingCleaning.action === "missing" && pendingCleaning.strategy === "drop_rows");
    const impactLabel = pendingCleaning.action === "empty_columns"
      ? "Columns to remove"
      : pendingCleaning.action === "missing" ? "Missing cells"
        : pendingCleaning.action === "standardize" ? "Cell values to trim"
          : "Rows to remove";
    const impactCount = pendingCleaning.action === "empty_columns"
      ? preview.affectedColumns.length
      : pendingCleaning.action === "missing" || pendingCleaning.action === "standardize"
        ? preview.affectedCells : preview.affectedRows;
    return (
      <section className="cleaning-preview" aria-labelledby="cleaning-preview-title">
        <header><div><h3 id="cleaning-preview-title">Review before applying</h3><span>{cleaningTitle(pendingCleaning.action)}</span></div>
          <button type="button" className="icon-button" aria-label="Close cleaning preview" onClick={() => setPendingCleaning(undefined)}>×</button>
        </header>
        <p>{cleaningDescription(pendingCleaning.action, pendingCleaning.strategy)}</p>
        <div className="cleaning-preview-stats">
          <div><span>Rows</span><strong>{preview.rowsBefore.toLocaleString()} → {preview.rowsAfter.toLocaleString()}</strong></div>
          <div><span>Columns</span><strong>{preview.columnsBefore.toLocaleString()} → {preview.columnsAfter.toLocaleString()}</strong></div>
          <div><span>{impactLabel}</span><strong>{impactCount.toLocaleString()}</strong></div>
          {removableRows && <div><span>Rows affected</span><strong>{preview.affectedRows.toLocaleString()}</strong></div>}
          {pendingCleaning.action === "missing" && pendingCleaning.strategy !== "drop_rows" &&
            <div><span>Rows with blanks</span><strong>{preview.affectedRows.toLocaleString()}</strong></div>}
          {pendingCleaning.action === "standardize" &&
            <div><span>Column names to update</span><strong>{preview.affectedColumns.length.toLocaleString()}</strong></div>}
        </div>
        {preview.examples.length > 0 && <p className="cleaning-preview-examples">
          Examples: {preview.examples.join(", ")}
        </p>}
        {hasUnsavedChanges && <p className="cleaning-preview-note">
          Your current worksheet edits will be saved before this operation is applied.
        </p>}
        {preview.columnsAfter < 1 && <p className="error-text">A worksheet must keep at least one data column.</p>}
        <footer>
          <button type="button" onClick={() => setPendingCleaning(undefined)}>Cancel</button>
          <button type="button" className="primary" onClick={() => void applyCleaning()}
            disabled={busy || preview.columnsAfter < 1}>
            {busy ? "Applying…" : hasUnsavedChanges ? "Save and apply" : "Apply changes"}
          </button>
        </footer>
      </section>
    );
  }

  async function inspectSheet() {
    if (!workbookId || !sheetName) return;
    setBusy(true);
    setError("");
    try {
      const response = await api.post("/api/clean/inspect", { workbook_id: workbookId, sheet_name: sheetName });
      setInspection(response.data);
    } catch (err) {
      setError("Worksheet inspection failed.");
    } finally {
      setBusy(false);
    }
  }

  async function refreshAnalytics() {
    if (!workbookId || !sheetName) return;
    setBusy(true);
    setError("");
    try {
      const response = await api.post("/api/analytics/summary", { workbook_id: workbookId, sheet_name: sheetName });
      setAnalytics(response.data);
    } catch (err) {
      setError("Worksheet analysis failed.");
    }
    finally {
      setBusy(false);
    }
  }

  async function groupRecords() {
    if (!workbookId || !sheetName || !groupColumn || !measureColumn) return;
    if (groupColumn === measureColumn) {
      setError("Choose different columns for grouping and analysis.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const response = await api.post("/api/analytics/group", {
        workbook_id: workbookId, sheet_name: sheetName, group_by: groupColumn,
        value_column: measureColumn, operation: groupOperation,
      });
      setGroupResult(response.data.data);
    } catch (err) {
      setError(getApiError(err, "Could not group worksheet data."));
    } finally {
      setBusy(false);
    }
  }

  function changeCell(rowIndex: number, field: string, value: unknown) {
    if (!sheet) return;
    commitSheet({
      ...sheet,
      rows: sheet.rows.map(row => {
        if (row.__row !== rowIndex) return row;
        const updated = { ...row, [field]: value };
        if (updated.__formulas && typeof updated.__formulas === "object") {
          const formulas = { ...(updated.__formulas as Record<string, string>) };
          delete formulas[field];
          updated.__formulas = formulas;
        }
        return updated;
      }),
    });
  }

  function pasteCells(updates: { row: number; field: string; value: string }[]) {
    if (!sheet || !updates.length) return;
    const updateMap = new Map(updates.map(update => [`${update.row}:${update.field}`, update.value]));
    commitSheet({
      ...sheet,
      rows: sheet.rows.map(row => {
        const next = { ...row };
        for (const column of sheet.columns) {
          const value = updateMap.get(`${row.__row}:${column}`);
          if (value !== undefined) {
            next[column] = value;
            if (next.__formulas && typeof next.__formulas === "object") {
              const formulas = { ...(next.__formulas as Record<string, string>) };
              delete formulas[column];
              next.__formulas = formulas;
            }
          }
        }
        return next;
      }),
    });
  }

  function commitSheet(next: SheetData) {
    if (sheet) setPastSheets(previous => [...previous.slice(-49), sheet]);
    setFutureSheets([]);
    setSheet(next);
    setHasUnsavedChanges(true);
  }

  function undo() {
    if (!sheet || !pastSheets.length) return;
    setFutureSheets(previous => [sheet, ...previous]);
    setSheet(pastSheets[pastSheets.length - 1]);
    setPastSheets(previous => previous.slice(0, -1));
    setHasUnsavedChanges(true);
  }

  function redo() {
    if (!sheet || !futureSheets.length) return;
    setPastSheets(previous => [...previous, sheet]);
    setSheet(futureSheets[0]);
    setFutureSheets(previous => previous.slice(1));
    setHasUnsavedChanges(true);
  }

  function addRow() {
    if (!sheet) return;
    const row: Record<string, unknown> = { __row: sheet.rows.length + 2 };
    sheet.columns.forEach(column => { row[column] = ""; });
    commitSheet({ ...sheet, rows: [...sheet.rows, row], row_count: sheet.row_count + 1 });
  }

  function addColumn() {
    if (!sheet) return;
    let number = sheet.column_count + 1;
    let name = `Column${number}`;
    while (sheet.columns.includes(name)) name = `Column${++number}`;
    commitSheet({
      ...sheet,
      columns: [...sheet.columns, name],
      column_count: sheet.column_count + 1,
      rows: sheet.rows.map(row => ({ ...row, [name]: "" })),
    });
  }

  async function deleteSelectedRows() {
    if (!workbookId || !sheet || !selectedRows.length) return;
    if (!window.confirm(`Delete ${selectedRows.length} selected row(s) from the workbook?`)) return;
    setBusy(true);
    try {
      await api.post(`/api/workbooks/${workbookId}/sheets/${encodeURIComponent(sheetName)}/rows`, { rows: selectedRows });
      await loadSheet(workbookId, sheetName);
    } catch (err) {
      setError("Selected rows could not be deleted.");
    } finally {
      setBusy(false);
    }
  }

  async function deleteSelectedColumn() {
    if (!workbookId || !sheet || !selectedColumn) return;
    if (!window.confirm(`Delete column "${selectedColumn}" and its values?`)) return;
    setBusy(true);
    try {
      await api.delete(`/api/workbooks/${workbookId}/sheets/${encodeURIComponent(sheetName)}/columns/${encodeURIComponent(selectedColumn)}`);
      await loadSheet(workbookId, sheetName);
    } catch (err) {
      setError("The selected column could not be deleted.");
    } finally {
      setBusy(false);
    }
  }

  async function createWorksheet() {
    if (!workbookId) return;
    const name = window.prompt("New worksheet name");
    if (!name) return;
    setBusy(true);
    try {
      const response = await api.post(`/api/workbooks/${workbookId}/sheets`, { sheet_name: name });
      await loadWorkbooks();
      await loadSheet(workbookId, response.data.sheet_name);
    } catch (err: unknown) {
      setError(getApiError(err, "Could not create worksheet."));
    } finally {
      setBusy(false);
    }
  }

  async function renameWorksheet() {
    if (!workbookId || !sheetName) return;
    const name = window.prompt("Rename worksheet", sheetName);
    if (!name || name === sheetName) return;
    setBusy(true);
    try {
      const response = await api.patch(`/api/workbooks/${workbookId}/sheets/${encodeURIComponent(sheetName)}`, { new_name: name });
      await loadWorkbooks();
      await loadSheet(workbookId, response.data.sheet_name);
    } catch (err: unknown) {
      setError(getApiError(err, "Could not rename worksheet."));
    } finally {
      setBusy(false);
    }
  }

  async function deleteWorksheet() {
    if (!workbookId || !sheetName) return;
    if (!window.confirm(`Delete worksheet "${sheetName}"? This cannot be undone.`)) return;
    setBusy(true);
    try {
      const response = await api.delete(`/api/workbooks/${workbookId}/sheets/${encodeURIComponent(sheetName)}`);
      await loadWorkbooks();
      await loadSheet(workbookId, response.data.worksheet_names[0]);
    } catch (err: unknown) {
      setError(getApiError(err, "Could not delete worksheet."));
    } finally {
      setBusy(false);
    }
  }

  async function applyFormula(formula: string, targetCell = selectedCell): Promise<boolean> {
    if (!workbookId || !sheetName || !targetCell) {
      setError("Select a worksheet cell before applying a formula.");
      return false;
    }
    setBusy(true);
    setError("");
    try {
      const response = await api.post(
        `/api/workbooks/${workbookId}/sheets/${encodeURIComponent(sheetName)}/formulas`,
        { cell: targetCell, formula },
      );
      await loadSheet(workbookId, sheetName);
      setSelectedCell(response.data.cell);
      setSelectedRange(response.data.cell);
      setStatusMessage(`Calculated ${response.data.cell}: ${String(response.data.result)}`);
      return true;
    } catch (err: unknown) {
      setError(getApiError(err, "Formula could not be calculated."));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function refreshAfterAIAction() {
    if (workbookId && sheetName) await loadSheet(workbookId, sheetName);
    await loadWorkbooks();
  }

  async function showRecommendedChart(chart: {
    chart_type: ChartType; x_axis: string; y_axis: string;
  }) {
    if (!workbookId || !sheetName) return;
    if (chart.x_axis === chart.y_axis) {
      setError("Choose two different worksheet columns for a chart.");
      return;
    }
    if (!sheet?.columns.includes(chart.x_axis) || !chartValueColumns.includes(chart.y_axis)) {
      setError("The chart recommendation needs a category column and a numeric value column from this worksheet.");
      return;
    }
    setChartType(chart.chart_type);
    setXAxis(chart.x_axis);
    setYAxis(chart.y_axis);
    setActive("Charts & Analytics");
    setBusy(true);
    setError("");
    setChartData([]);
    try {
      const response = await api.post("/api/analytics/chart-data", {
        workbook_id: workbookId, sheet_name: sheetName,
        x_axis: chart.x_axis, y_axis: chart.y_axis,
      });
      setChartData(response.data.data);
    } catch (err: unknown) {
      setError(getApiError(err, "Could not create the recommended chart."));
    } finally {
      setBusy(false);
    }
  }

  async function applyFormat(formatting: Record<string, unknown>) {
    if (!workbookId || !sheetName || !selectedCell) {
      setError("Select a cell before applying formatting.");
      return;
    }
    try {
      await api.post(`/api/workbooks/${workbookId}/sheets/${encodeURIComponent(sheetName)}/format`, {
        range: selectedRange || selectedCell, formatting,
      });
    } catch (err: unknown) {
      setError(getApiError(err, "Formatting could not be applied."));
    }
  }

  async function setDimension(type: "row" | "column", size: number) {
    if (!workbookId || !sheetName || !selectedCell) {
      setError("Select a cell before changing row height or column width.");
      return;
    }
    const index = type === "row"
      ? selectedCell.replace(/\D/g, "")
      : selectedCell.replace(/[0-9]/g, "");
    try {
      await api.post(`/api/workbooks/${workbookId}/sheets/${encodeURIComponent(sheetName)}/dimension`, {
        type, index, size,
      });
    } catch (err: unknown) {
      setError(getApiError(err, "Row or column sizing failed."));
    }
  }

  function getApiError(error: unknown, fallback: string): string {
    if (error && typeof error === "object" && "response" in error) {
      const detail = (error as { response?: { data?: { detail?: string } } }).response?.data?.detail;
      if (detail) return String(detail);
    }
    return fallback;
  }

  async function generateChart() {
    if (!workbookId || !sheetName) return;
    if (!xAxis || !yAxis || xAxis === yAxis) {
      setError("Choose two different worksheet columns for a chart.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const response = await api.post("/api/analytics/chart-data", {
        workbook_id: workbookId, sheet_name: sheetName, x_axis: xAxis, y_axis: yAxis,
      });
      setChartData(response.data.data);
    } catch (err) {
      setError(getApiError(err, "Could not generate chart data."));
    } finally {
      setBusy(false);
    }
  }

  async function loadReports() {
    try {
      const response = await api.get("/api/reports");
      setReports(response.data);
    } catch {
      setReports([]);
    }
  }

  async function generateReport(format: "pdf" | "excel") {
    if (!workbookId) return;
    setBusy(true);
    setError("");
    try {
      await api.post("/api/reports/generate", {
        workbook_id: workbookId, sheet_name: sheetName, report_type: format,
        title: "Excel Workbook Analysis",
      });
      await loadReports();
    } catch (err) {
      setError("Report generation failed.");
    } finally {
      setBusy(false);
    }
  }

  async function downloadFile(url: string, filename: string) {
    setBusy(true);
    setError("");
    try {
      const response = await api.get<Blob>(url, { responseType: "blob" });
      const objectUrl = URL.createObjectURL(response.data);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = filename.replace(/[\\/]/g, "_") || "download";
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    } catch (err) {
      setError(getApiError(err, `Could not download ${filename}.`));
    } finally {
      setBusy(false);
    }
  }

  function exportWorkbook() {
    if (!workbookId) return;
    const name = selectedWorkbook?.filename || `workbook-${workbookId}.xlsx`;
    const xlsxName = name.toLowerCase().endsWith(".csv") ? `${name.slice(0, -4)}.xlsx` : name;
    void downloadFile(`/api/workbooks/${workbookId}/export`, xlsxName);
  }

  const totalRecords = useMemo(() => sheet?.row_count || 0, [sheet]);
  const totalWorksheets = useMemo(
    () => workbooks.reduce((count, workbook) => count + workbook.worksheet_names.length, 0),
    [workbooks],
  );
  const chartValueColumns = useMemo(
    () => sheet?.columns.filter(column => sheet.rows.some(row => typeof row[column] === "number")) || [],
    [sheet],
  );
  const recentWorkbooks = useMemo(
    () => [...workbooks].sort((a, b) => Date.parse(b.uploaded_at) - Date.parse(a.uploaded_at)),
    [workbooks],
  );
  const recentFiles = useMemo(() => recentFileIds
    .map(id => files.find(file => file.id === id))
    .filter((file): file is ManagedFile => Boolean(file)),
  [files, recentFileIds]);
  const selectedWorkbook = workbooks.find(workbook => workbook.id === workbookId);

  function openManagedFile(file: ManagedFile) {
    recordFileActivity(file.id);
    if (file.is_spreadsheet) {
      setAssistantWorkbookId(file.id);
      setActive("My Workbooks");
      void openWorkbook(file);
    } else {
      setAssistantWorkbookId(undefined);
      setAssistantFileId(file.id);
      setActive("AI Assistant");
    }
  }

  return (
    <div className={sidebarCollapsed ? "app-shell sidebar-collapsed" : "app-shell"}>
      <Sidebar active={active} onNavigate={setActive} collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed(value => !value)} />
      <main className="main-area">
        <header className="topbar">
          <div className="page-heading">
            <h1>{active}</h1>
            <p>{selectedWorkbook ? selectedWorkbook.filename : "Your spreadsheet workspace"}</p>
          </div>
          <div className="top-actions">
            {user.email && <span className="top-user" title={user.email}>{user.email}</span>}
            <label className="upload-button"><Upload size={16} aria-hidden="true" /> Import file
              <input aria-label="Import Excel, PDF, or Word file" type="file" accept=".xlsx,.xls,.csv,.pdf,.docx"
                onChange={upload} disabled={busy} /></label>
            <button type="button" aria-label="Open formula assistant" title="Formula assistant" onClick={() => setFormulaOpen(true)}>
              <Wand2 size={16} aria-hidden="true" /> Formula</button>
            <button type="button" className="icon-button" aria-label={dark ? "Switch to light mode" : "Switch to dark mode"}
              title={dark ? "Switch to light mode" : "Switch to dark mode"} onClick={() => setDark(value => !value)}>
              {dark ? <Sun size={18} /> : <Moon size={18} />}
            </button>
            <button type="button" className="icon-button" aria-label="Sign out" title="Sign out"
              onClick={logout}>
              <LogOut size={17} aria-hidden="true" />
            </button>
          </div>
        </header>

        {error && <div className="error-banner" role="alert">{error}</div>}
        {statusMessage && <div className="success-banner" role="status">{statusMessage}</div>}

        {(active === "Dashboard" || active === "My Workbooks") && (
          <>
            <section className="stats-grid">
              <article><span>Imported files</span><strong>{files.length}</strong><small>Stored in this workspace</small></article>
              <article><span>Worksheets</span><strong>{totalWorksheets}</strong><small>Across all workbooks</small></article>
              <article><span>Documents</span><strong>{files.filter(file => file.file_type === "pdf" || file.file_type === "docx").length}</strong>
                <small>PDF and DOCX files</small></article>
              <article><span>Rows in active sheet</span><strong>{sheet ? totalRecords.toLocaleString() : "—"}</strong>
                <small>{sheet ? sheetName : "Open a workbook to see row counts"}</small></article>
            </section>
            <section className="workbench">
              <div className="spreadsheet-card">
                <div className="sheet-header">
                  <div className="sheet-tabs">
                    {(selectedWorkbook?.worksheet_names || []).map(name => (
                      <button type="button" key={name} aria-current={name === sheetName ? "page" : undefined}
                        className={name === sheetName ? "active" : ""}
                        onClick={() => workbookId && void loadSheet(workbookId, name)}>{name}</button>
                    ))}
                  </div>
                  {hasUnsavedChanges && <span className="unsaved-indicator" role="status">Unsaved changes</span>}
                  <div className="grid-actions">
                    <button onClick={addRow} title="Add row"><Plus size={15} /> Row</button>
                    <button onClick={addColumn} title="Add column"><Plus size={15} /> Column</button>
                    <button onClick={deleteSelectedRows} disabled={!selectedRows.length || busy}><Trash2 size={15} /> Delete selected rows</button>
                    <button onClick={deleteSelectedColumn} disabled={!selectedColumn || busy}>Delete selected column</button>
                    <button onClick={() => void createWorksheet()} disabled={busy}><Sheet size={15} /> New sheet</button>
                    <button onClick={() => void renameWorksheet()} disabled={busy}>Rename sheet</button>
                    <button onClick={() => void deleteWorksheet()} disabled={busy}>Delete sheet</button>
                    <button onClick={() => void save()} disabled={busy}><Save size={15} /> Save</button>
                    <button onClick={() => void exportWorkbook()}><Download size={15} /> Export</button>
                  </div>
                </div>
                {sheet && <SpreadsheetToolbar
                  sheet={sheet}
                  selectedCell={selectedCell}
                  selectedColumn={selectedColumn}
                  selectionAddress={selectedRange}
                  canUndo={pastSheets.length > 0}
                  canRedo={futureSheets.length > 0}
                  onSearch={setQuickFilterText}
                  onUndo={undo}
                  onRedo={redo}
                  onApplyFormula={formula => void applyFormula(formula)}
                  onApplyValue={value => {
                    const row = Number(selectedCell.replace(/\D/g, ""));
                    if (row && selectedColumn) changeCell(row, selectedColumn, value);
                  }}
                  onFormat={formatting => void applyFormat(formatting)}
                  onDimension={(type, size) => void setDimension(type, size)}
                />}
                <CleaningToolbar onAction={requestCleaning}
                  onInspect={() => void inspectSheet()} busy={busy} />
                {renderCleaningPreview()}
                {sheet ? <SpreadsheetGrid sheet={sheet} onCellChange={changeCell}
                  onCellFocus={(cell, column) => { setSelectedCell(cell); setSelectedRange(cell); setSelectedColumn(column); }}
                  onCellRangeFocus={setSelectedRange}
                  onPasteCells={pasteCells}
                  onSelectedRows={setSelectedRows} quickFilterText={quickFilterText} /> :
                  <div className="workspace-empty">
                    <span className="empty-icon"><FileSpreadsheet size={25} aria-hidden="true" /></span>
                    <h2>{workbooks.length ? "Open a workbook to get started" : "Your workspace is ready"}</h2>
                    <p>{workbooks.length
                      ? "Choose a workbook from your list or upload another file to work with its sheets."
                      : "Upload an Excel workbook to explore its worksheets, clean data, and ask questions."}</p>
                    <div className="empty-actions">
                      <label className="primary upload-button"><Upload size={16} aria-hidden="true" /> Import workbook
                        <input aria-label="Import workbook" type="file" accept=".xlsx,.xls,.csv" onChange={upload} disabled={busy} /></label>
                      {recentWorkbooks[0] && <button type="button" onClick={() => void openWorkbook(recentWorkbooks[0])}>
                        Open {recentWorkbooks[0].filename}
                      </button>}
                    </div>
                  </div>}
              </div>
              <AIChatPanel key={`${workbookId ?? "none"}:${sheetName}`} workbookId={workbookId}
                workbookName={selectedWorkbook?.filename} sheetName={sheetName} sheet={sheet}
                selectedRows={selectedRows} selectedColumns={selectedColumn ? [selectedColumn] : []}
                onChartRecommendation={showRecommendedChart} onActionCompleted={refreshAfterAIAction} />
            </section>
          </>
        )}
        {(active === "Dashboard" || active === "My Workbooks") && (
          <section className="workbook-list">
            <header><div><h2>{active === "Dashboard" ? "Recent workbooks" : "My workbooks"}</h2>
              <p>Excel and CSV workbooks from your library</p></div><span>{workbooks.length} total</span></header>
            {recentWorkbooks.length === 0 && <div className="workbook-empty">
              <p>No workbooks uploaded yet. Import an .xlsx, .xls, or .csv file to begin.</p>
            </div>}
            {(active === "Dashboard" ? recentWorkbooks.slice(0, 5) : recentWorkbooks).map(workbook => (
              <button key={workbook.id} className={workbook.id === workbookId ? "workbook-row selected" : "workbook-row"}
                onClick={() => void openWorkbook(workbook)}>
                <span className="workbook-identity"><span className="workbook-file-icon"><FileSpreadsheet size={18} aria-hidden="true" /></span>
                  <span><strong>{workbook.filename}</strong><small>{workbook.worksheet_names.length} worksheets · {Math.ceil(workbook.file_size / 1024).toLocaleString()} KB</small></span>
                </span>
                <span className="workbook-date">{new Date(workbook.uploaded_at).toLocaleDateString()}</span>
              </button>
            ))}
          </section>
        )}
        {active === "Dashboard" && (
          <section className="project-list">
            <header><div><h2>Projects</h2><p>Project records linked to your workspace</p></div><span>{projects.length} total</span></header>
            {projects.length ? projects.map(project => (
              <article className="project-row" key={project.id}>
                <span><strong>{project.name}</strong>
                  {project.description && <small>{project.description}</small>}
                </span>
                <span className="project-meta">{project.workbook_count} workbooks · Updated {new Date(project.updated_at).toLocaleDateString()}</span>
              </article>
            )) : <div className="workbook-empty"><p>No projects have been created in this workspace.</p></div>}
          </section>
        )}

        {active === "Recent Files" && <section className="workbook-list recent-files-page">
          <header><div><h2>Recently opened</h2><p>Activity recorded in this browser on this computer</p></div>
            <span>{recentFiles.length} recent</span></header>
          {recentFiles.length ? recentFiles.map(file => (
            <button key={file.id} className="workbook-row" type="button" onClick={() => openManagedFile(file)}>
              <span className="workbook-identity"><span className="workbook-file-icon">
                {file.is_spreadsheet ? <FileSpreadsheet size={18} aria-hidden="true" /> : <FileText size={18} aria-hidden="true" />}
              </span>
                <span><strong>{file.filename}</strong><small>{file.file_type.toUpperCase()} · {Math.ceil(file.file_size / 1024).toLocaleString()} KB</small></span>
              </span><span className="workbook-date">{new Date(file.uploaded_at).toLocaleDateString()}</span>
            </button>
          )) : <div className="file-empty-state"><h3>No recently opened files</h3>
            <p>Files you open from this browser will appear here. No sample activity is shown.</p></div>}
        </section>}

        {active === "Data Cleaning" && sheet && (
          <section className="panel-page"><h2>Data cleaning</h2><CleaningToolbar onAction={requestCleaning}
            onInspect={() => void inspectSheet()} busy={busy} />
            {renderCleaningPreview()}
            <div className="summary-card">
            <b>{sheet.row_count}</b> rows, <b>{sheet.column_count}</b> columns, <b>{sheet.rows.reduce((count, row) => count + sheet.columns.filter(column => row[column] === "" || row[column] == null).length, 0)}</b> missing cells.
          </div>
            {inspection && <div className="inspection-grid">
              {Object.entries(inspection).map(([key, value]) => <article key={key}>
                <b>{key.split("_").join(" ")}</b>
                <span>{typeof value === "object" ? JSON.stringify(value) : String(value)}</span>
              </article>)}
            </div>}
          </section>
        )}
        {active === "Data Cleaning" && !sheet && <section className="panel-page route-empty">
          <h2>Data cleaning</h2><div className="workspace-empty">
            <span className="empty-icon"><FileSpreadsheet size={25} aria-hidden="true" /></span>
            <h2>Open a workbook to clean data</h2><p>Cleaning tools are available when a worksheet is open.</p>
            <label className="primary upload-button"><Upload size={16} aria-hidden="true" /> Upload workbook
              <input aria-label="Upload workbook" type="file" accept=".xlsx,.xls" onChange={upload} disabled={busy} /></label>
          </div>
        </section>}

        {active === "File Management" && <FileManagement files={files} onFilesChanged={refreshFileLibrary}
          onRecordActivity={recordFileActivity} onOpenSpreadsheet={file => {
            setAssistantWorkbookId(undefined);
            setActive("My Workbooks");
            void openWorkbook(file);
          }} />}

        {active === "AI Assistant" && <>
          <DocumentAssistant files={files} initialFileId={assistantFileId} onFilesChanged={refreshFileLibrary}
            onRecordActivity={recordFileActivity} onOpenSpreadsheet={file => {
              if (!file) {
                setAssistantWorkbookId(undefined);
                return;
              }
              setAssistantWorkbookId(file.id);
              void openWorkbook(file);
            }} />
          {assistantWorkbookId && <AIChatPanel key={`assistant:${assistantWorkbookId}:${sheetName}`}
            workbookId={assistantWorkbookId} workbookName={workbooks.find(item => item.id === assistantWorkbookId)?.filename}
            sheetName={sheetName} sheet={sheet} selectedRows={selectedRows}
            selectedColumns={selectedColumn ? [selectedColumn] : []}
            onChartRecommendation={showRecommendedChart} onActionCompleted={refreshAfterAIAction} />}
        </>}

        {active === "Charts & Analytics" && sheet && (
          <section className="panel-page">
            <h2>Charts & analytics</h2>
            <div className="chart-controls">
              <select aria-label="Chart type" value={chartType} onChange={event => setChartType(event.target.value as ChartType)}>
                <option value="bar">Bar</option><option value="line">Line</option><option value="pie">Pie</option>
                <option value="area">Area</option><option value="donut">Donut</option>
              </select>
              <select aria-label="Chart category column" value={xAxis} onChange={event => {
                const nextColumn = event.target.value;
                setXAxis(nextColumn);
                if (yAxis === nextColumn) setYAxis(chartValueColumns.find(column => column !== nextColumn) || "");
                setChartData([]);
              }}>{sheet.columns.map(column => <option key={column} value={column}>{column}</option>)}</select>
              <select aria-label="Chart value column" value={yAxis} onChange={event => {
                setYAxis(event.target.value);
                setChartData([]);
              }}>
                {!chartValueColumns.some(column => column !== xAxis) &&
                  <option value="">No numeric value column available</option>}
                {chartValueColumns.filter(column => column !== xAxis).map(column => <option key={column} value={column}>{column}</option>)}
              </select>
              <button className="primary" onClick={() => void generateChart()}
                disabled={busy || !xAxis || !yAxis || xAxis === yAxis || !chartValueColumns.includes(yAxis)}>Generate chart</button>
            </div>
            <p className="chart-help">{chartValueColumns.length
              ? "Choose a category and a numeric value column. Charts use data from the active worksheet."
              : "This worksheet has no numeric columns to use as chart values."}</p>
            <div className="analysis-controls">
              <button onClick={() => void refreshAnalytics()} disabled={busy}>Analyze columns</button>
              <select aria-label="Group by column" value={groupColumn} onChange={event => {
                const nextColumn = event.target.value;
                setGroupColumn(nextColumn);
                if (nextColumn === measureColumn) setMeasureColumn("");
              }}>
                <option value="">Group by...</option>{sheet.columns.map(column => <option key={column}>{column}</option>)}
              </select>
              <select aria-label="Analysis column" value={measureColumn} onChange={event => setMeasureColumn(event.target.value)}>
                <option value="">Measure...</option>
                {sheet.columns.filter(column => column !== groupColumn).map(column => <option key={column}>{column}</option>)}
              </select>
              <select aria-label="Group operation" value={groupOperation} onChange={event => setGroupOperation(event.target.value)}>
                <option value="sum">Sum</option><option value="mean">Average</option>
                <option value="count">Count</option><option value="min">Minimum</option><option value="max">Maximum</option>
              </select>
              <button onClick={() => void groupRecords()}
                disabled={busy || !groupColumn || !measureColumn || groupColumn === measureColumn}>Group data</button>
            </div>
            {analytics && <div className="analysis-summary">
              <b>{String(analytics.row_count)} records</b><span>{String(analytics.column_count)} columns</span>
              <span>{String(analytics.missing_values)} missing cells</span>
              {Object.entries(analytics.numeric as Record<string, Record<string, unknown>> || {}).map(([column, values]) =>
                <span key={column}>{column}: total {String(values.sum)}, average {String(values.average)}, min {String(values.min)}, max {String(values.max)}</span>)}
            </div>}
            {groupResult.length > 0 && <div className="group-results">{groupResult.map(row =>
              <div key={row.group}><strong>{row.group}</strong><span>{row.value}</span></div>)}</div>}
            <div className="chart-panel">
              <header><h3>{yAxis && xAxis ? `${yAxis} by ${xAxis}` : "Worksheet chart"}</h3>
                <span>{chartData.length.toLocaleString()} rows</span></header>
              <ChartPanel data={chartData} xAxis={xAxis} yAxis={yAxis} type={chartType} />
            </div>
          </section>
        )}
        {active === "Charts & Analytics" && !sheet && <section className="panel-page route-empty">
          <h2>Charts & analytics</h2><div className="workspace-empty">
            <span className="empty-icon"><FileSpreadsheet size={25} aria-hidden="true" /></span>
            <h2>Open a workbook to explore its data</h2><p>Charts and summaries are generated from the active worksheet.</p>
            <label className="primary upload-button"><Upload size={16} aria-hidden="true" /> Upload workbook
              <input aria-label="Upload workbook" type="file" accept=".xlsx,.xls" onChange={upload} disabled={busy} /></label>
          </div>
        </section>}

        {active === "Compare Workbooks" && <section className="panel-page"><h2>Workbook comparison</h2><button className="primary" onClick={() => setCompareOpen(true)}>Compare two workbooks</button></section>}

        {active === "Reports" && (
          <section className="panel-page">
            <h2>Reports</h2>
            <div className="report-actions"><button className="primary" onClick={() => void generateReport("pdf")} disabled={!workbookId}>Generate PDF</button><button className="primary" onClick={() => void generateReport("excel")} disabled={!workbookId}>Generate Excel report</button></div>
            <div className="report-list">{reports.map(report => <a key={report.filename}
              href={`${api.defaults.baseURL}${report.download_url}`}
              onClick={event => { event.preventDefault(); void downloadFile(report.download_url, report.filename); }}>
              <strong>{report.filename}</strong><span>{Math.ceil(report.size / 1024).toLocaleString()} KB</span></a>)}</div>
            {!reports.length && <div className="workbook-empty"><p>{workbookId
              ? "No generated reports yet. Create a PDF or Excel report from the active workbook."
              : "Open a workbook before generating a report."}</p></div>}
          </section>
        )}

        {active === "Settings" && <section className="panel-page settings-page">
          <h2>Settings</h2>
          <article className="settings-card"><div><h3>Appearance</h3><p>Choose the local theme for this browser.</p></div>
            <button type="button" onClick={() => setDark(value => !value)}>{dark ? "Use light mode" : "Use dark mode"}</button></article>
          <article className="settings-card"><div><h3>AI provider and privacy</h3>
            <p>Configure provider credentials and explicitly control whether file context may be shared.</p></div>
            {user.auth_mode === "single" || user.is_admin
              ? <button type="button" className="primary" onClick={() => setSettingsOpen(true)}>Configure AI</button>
              : <span className="settings-note">Managed by an administrator</span>}</article>
          <article className="settings-card"><div><h3>{user.auth_mode === "accounts" ? "Signed-in account" : "Local access"}</h3>
            <p>{user.auth_mode === "accounts"
              ? `${user.email || "Account"} · ${user.is_admin ? "Administrator" : "User"}`
              : "This single-user app is restricted to this computer. The password is configured as APP_PASSWORD in the project .env file."}</p></div>
            <button type="button" onClick={logout}>Sign out</button></article>
          <AccountSecurity authMode={user.auth_mode} />
          {user.auth_mode === "accounts" && user.is_admin && user.id !== undefined
            && <UserManagement currentUserId={user.id} />}
        </section>}
      </main>

      <FormulaModal open={formulaOpen} onClose={() => setFormulaOpen(false)} workbookId={workbookId}
        sheetName={sheetName} selectedCell={selectedCell || undefined}
        onApply={(formula, targetCell) => applyFormula(formula, targetCell)} />
      <CompareModal open={compareOpen} onClose={() => setCompareOpen(false)} />
      <SettingsModal open={settingsOpen} onClose={() => setSettingsOpen(false)} dark={dark} onDarkChange={setDark} />
    </div>
  );
}
