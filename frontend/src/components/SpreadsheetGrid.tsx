import { useMemo, useRef, useState } from "react";
import { AgGridReact } from "ag-grid-react";
import { AllCommunityModule, ModuleRegistry, themeQuartz } from "ag-grid-community";
import type { ColDef } from "ag-grid-community";
import type { SheetData } from "../types";

ModuleRegistry.registerModules([AllCommunityModule]);

export default function SpreadsheetGrid({
  sheet, onCellChange, onCellFocus, onCellRangeFocus, onPasteCells, onSelectedRows, quickFilterText,
}: {
  sheet: SheetData;
  onCellChange: (excelRow: number, field: string, value: unknown) => void;
  onCellFocus: (cell: string, field: string) => void;
  onCellRangeFocus: (range: string) => void;
  onPasteCells: (updates: { row: number; field: string; value: string }[]) => void;
  onSelectedRows: (rows: number[]) => void;
  quickFilterText: string;
}) {
  const clipboard = useRef("");
  const focusedCell = useRef<{ row: number; field: string } | undefined>(undefined);
  const anchor = useRef<{ row: number; column: number } | undefined>(undefined);
  const [selectedRange, setSelectedRange] = useState<{ minRow: number; maxRow: number; minColumn: number; maxColumn: number }>();
  const columnLetters = (index: number) => {
    let letters = "";
    for (let number = index + 1; number > 0; number = Math.floor((number - 1) / 26)) {
      letters = String.fromCharCode(65 + (number - 1) % 26) + letters;
    }
    return letters;
  };
  const columns = useMemo<ColDef[]>(() => [
    { field: "__row", headerName: "#", width: 68, pinned: "left", editable: false },
    ...sheet.columns.map((column, columnIndex): ColDef => ({
      field: column, headerName: `${columnLetters(columnIndex)}  ${column}`, width: 150, editable: true,
      filter: true, sortable: true, resizable: true,
      cellClassRules: {
        "manual-selected-cell": params => {
          if (!selectedRange) return false;
          const row = Number((params.data as Record<string, unknown>).__row);
          const index = sheet.columns.indexOf(column);
          return row >= selectedRange.minRow && row <= selectedRange.maxRow &&
            index >= selectedRange.minColumn && index <= selectedRange.maxColumn;
        },
      },
      valueFormatter: params => params.value === null || params.value === undefined ? "" : String(params.value),
    })),
  ], [sheet.columns, selectedRange]);

  return (
    <div className="grid-shell ag-theme-quartz" onKeyDown={async event => {
      const target = event.target as HTMLElement;
      if (target.closest("input, textarea")) return;
      if (!(event.ctrlKey || event.metaKey)) return;
      const selected = document.activeElement?.closest(".ag-cell") as HTMLElement | null;
      if (event.key.toLowerCase() === "c" && selected) {
        event.preventDefault();
      const range = selectedRange || (focusedCell.current ? {
        minRow: focusedCell.current.row, maxRow: focusedCell.current.row,
        minColumn: sheet.columns.indexOf(focusedCell.current.field),
        maxColumn: sheet.columns.indexOf(focusedCell.current.field),
      } : undefined);
      const rows = range ? sheet.rows.filter(row => Number(row.__row) >= range.minRow && Number(row.__row) <= range.maxRow) : [];
      clipboard.current = range ? rows.map(row => sheet.columns
        .slice(range.minColumn, range.maxColumn + 1)
        .map(field => String(row[field] ?? "")).join("\t")).join("\n") : selected.innerText;
        try { await navigator.clipboard.writeText(clipboard.current); } catch { /* browser clipboard may be unavailable */ }
      }
      if (event.key.toLowerCase() === "v" && selected) {
        event.preventDefault();
        let value = clipboard.current;
        try { value = await navigator.clipboard.readText() || value; } catch { /* use the in-grid clipboard */ }
      if (focusedCell.current) {
        const rowOffset = focusedCell.current.row;
        const columnOffset = sheet.columns.indexOf(focusedCell.current.field);
        const updates = value.split(/\r?\n/).flatMap((line, rowIndex) =>
          line.split("\t").map((cellValue, columnIndex) => ({
            row: rowOffset + rowIndex,
            field: sheet.columns[columnOffset + columnIndex],
            value: cellValue,
          })).filter(update => Boolean(update.field)),
        );
        onPasteCells(updates);
      }
      }
    }}>
      <AgGridReact
        theme={themeQuartz}
        rowData={sheet.rows}
        columnDefs={columns}
        rowSelection={{ mode: "multiRow", checkboxes: true, headerCheckbox: true, enableClickSelection: true }}
        enableBrowserTooltips
        quickFilterText={quickFilterText}
        onCellValueChanged={event => {
          const row = event.data as Record<string, unknown> | undefined;
          if (row && typeof row.__row === "number") onCellChange(row.__row, event.column.getColId(), event.newValue);
        }}
        onCellFocused={event => {
          if (event.rowIndex === null || event.rowIndex < 0) return;
          const row = event.api.getDisplayedRowAtIndex(event.rowIndex)?.data as Record<string, unknown> | undefined;
          const field = typeof event.column === "string" ? event.column : event.column?.getColId();
          if (!row || !field || field === "__row" || typeof row.__row !== "number") return;
          const columnIndex = sheet.columns.indexOf(field);
          if (columnIndex < 0) return;
          focusedCell.current = { row: row.__row, field };
          onCellFocus(`${columnLetters(columnIndex)}${row.__row}`, field);
        }}
        onCellClicked={event => {
          const row = event.data as Record<string, unknown> | undefined;
          const field = event.column.getColId();
          const column = sheet.columns.indexOf(field);
          if (!row || typeof row.__row !== "number" || column < 0) return;
          const point = { row: row.__row, column };
          if ((event.event as MouseEvent | undefined)?.shiftKey && anchor.current) {
            const range = {
              minRow: Math.min(anchor.current.row, point.row),
              maxRow: Math.max(anchor.current.row, point.row),
              minColumn: Math.min(anchor.current.column, point.column),
              maxColumn: Math.max(anchor.current.column, point.column),
            };
            setSelectedRange(range);
            onCellRangeFocus(`${columnLetters(range.minColumn)}${range.minRow}:${columnLetters(range.maxColumn)}${range.maxRow}`);
          } else {
            anchor.current = point;
            setSelectedRange({ minRow: point.row, maxRow: point.row, minColumn: column, maxColumn: column });
            onCellRangeFocus(`${columnLetters(column)}${point.row}`);
          }
        }}
        onSelectionChanged={event => {
          onSelectedRows(event.api.getSelectedRows().map(row => Number((row as Record<string, unknown>).__row))
            .filter(row => Number.isInteger(row)));
        }}
        defaultColDef={{ minWidth: 100 }}
      />
    </div>
  );
}
