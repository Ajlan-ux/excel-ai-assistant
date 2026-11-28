import { useEffect, useState } from "react";
import {
  AlignCenter, AlignLeft, AlignRight, Bold, Italic, Redo2, Search, Undo2,
} from "lucide-react";
import type { SheetData } from "../types";

type Format = {
  bold?: boolean;
  italic?: boolean;
  font_size?: number;
  font_color?: string;
  background_color?: string;
  alignment?: string;
  number_format?: string;
  border?: string;
};

export default function SpreadsheetToolbar({
  sheet, selectedCell, selectedColumn, selectionAddress, canUndo, canRedo, onSearch, onUndo, onRedo, onApplyFormula, onApplyValue,
  onFormat, onDimension,
}: {
  sheet: SheetData;
  selectedCell: string;
  selectedColumn: string;
  selectionAddress: string;
  canUndo: boolean;
  canRedo: boolean;
  onSearch: (value: string) => void;
  onUndo: () => void;
  onRedo: () => void;
  onApplyFormula: (formula: string) => void;
  onApplyValue: (value: string) => void;
  onFormat: (format: Format) => void;
  onDimension: (type: "row" | "column", size: number) => void;
}) {
  const [formula, setFormula] = useState("");
  const [fontSize, setFontSize] = useState(11);
  const [numberFormat, setNumberFormat] = useState("General");
  const selectedRowData = sheet.rows.find(row => Number(row.__row) === Number(selectedCell.replace(/\D/g, "")));
  const formulas = selectedRowData?.__formulas;
  const selectedFormula = formulas && typeof formulas === "object"
    ? (formulas as Record<string, unknown>)[selectedColumn]
    : undefined;
  const selectedValue = selectedFormula ?? selectedRowData?.[selectedColumn];
  const selectedRow = Number(selectedCell.replace(/\D/g, "")) || 1;
  useEffect(() => {
    setFormula(selectedValue === null || selectedValue === undefined ? "" : String(selectedValue));
  }, [selectedCell, selectedColumn, selectionAddress, selectedValue]);

  function applyEntry() {
    if (!selectedCell || !formula.trim()) return;
    if (formula.startsWith("=")) onApplyFormula(formula);
    else onApplyValue(formula);
  }

  return (
    <div className="excel-toolbar">
      <div className="toolbar-strip">
        <button type="button" title="Undo" aria-label="Undo" disabled={!canUndo} onClick={onUndo}><Undo2 size={16} /></button>
        <button type="button" title="Redo" aria-label="Redo" disabled={!canRedo} onClick={onRedo}><Redo2 size={16} /></button>
        <span className="toolbar-divider" />
        <output className="cell-address" aria-label={selectionAddress ? `Selected range ${selectionAddress}` : `Selected cell ${selectedCell || "none"}`}>
          {selectionAddress || selectedCell || "Select a cell"}
        </output>
        <input className="formula-input" aria-label="Formula or selected-cell value" value={formula} disabled={!selectedCell}
          onChange={event => setFormula(event.target.value)} onKeyDown={event => {
            if (event.key === "Enter") applyEntry();
          }} placeholder={selectedCell ? "Enter formula or value" : "Select a cell to edit"} />
        <button type="button" className="apply-formula" disabled={!formula.trim() || !selectedCell}
          onClick={applyEntry}>{formula.startsWith("=") ? "Apply formula" : "Apply value"}</button>
      </div>
      <div className="toolbar-strip format-strip">
        <button type="button" title="Bold" aria-label="Bold" disabled={!selectedCell} onClick={() => onFormat({ bold: true })}><Bold size={16} /></button>
        <button type="button" title="Italic" aria-label="Italic" disabled={!selectedCell} onClick={() => onFormat({ italic: true })}><Italic size={16} /></button>
        <label className="format-input">Font <input aria-label="Font size" type="number" min="6" max="72"
          value={fontSize} onChange={event => setFontSize(Number(event.target.value))}
          onBlur={() => selectedCell && onFormat({ font_size: fontSize })} disabled={!selectedCell} /></label>
        <label className="color-control" title="Font color">A<input type="color" aria-label="Font color" disabled={!selectedCell}
          onChange={event => onFormat({ font_color: event.target.value })} /></label>
        <label className="color-control fill-control" title="Cell background">▰<input type="color" aria-label="Cell background color" disabled={!selectedCell}
          onChange={event => onFormat({ background_color: event.target.value })} /></label>
        <button type="button" title="Align left" aria-label="Align left" disabled={!selectedCell} onClick={() => onFormat({ alignment: "left" })}><AlignLeft size={16} /></button>
        <button type="button" title="Align center" aria-label="Align center" disabled={!selectedCell} onClick={() => onFormat({ alignment: "center" })}><AlignCenter size={16} /></button>
        <button type="button" title="Align right" aria-label="Align right" disabled={!selectedCell} onClick={() => onFormat({ alignment: "right" })}><AlignRight size={16} /></button>
        <select aria-label="Number format" value={numberFormat} onChange={event => {
          setNumberFormat(event.target.value);
          onFormat({ number_format: event.target.value });
        }} disabled={!selectedCell}>
          <option value="General">General</option>
          <option value="#,##0.00">Number</option>
          <option value="$#,##0.00">Currency</option>
          <option value="0.00%">Percentage</option>
          <option value="yyyy-mm-dd">Date</option>
        </select>
        <select aria-label="Cell border" defaultValue="" onChange={event => {
          if (event.target.value) onFormat({ border: event.target.value });
        }} disabled={!selectedCell}>
          <option value="">Border</option><option value="thin">Thin</option>
          <option value="medium">Medium</option><option value="double">Double</option>
        </select>
        <button type="button" disabled={!selectedCell} onClick={() => onDimension("column", 18)} title={`Set ${selectedColumn || "selected column"} width`}>Column width</button>
        <button type="button" disabled={!selectedCell} onClick={() => onDimension("row", 24)} title={`Set row ${selectedRow} height`}>Row height</button>
      </div>
      <div className="toolbar-strip search-strip">
        <Search size={15} />
        <input aria-label="Search worksheet" onChange={event => onSearch(event.target.value)}
          placeholder={`Search ${sheet.row_count} rows...`} />
      </div>
    </div>
  );
}
