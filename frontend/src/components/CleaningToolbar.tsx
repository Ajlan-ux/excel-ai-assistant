import { useState } from "react";
import { Brush, Copy, Rows3, Space, CircleOff, Columns3, ScanSearch } from "lucide-react";

export type CleaningAction = "duplicates" | "missing" | "empty" | "empty_columns" | "standardize";

export default function CleaningToolbar({ onAction, onInspect, busy }: {
  onAction: (action: CleaningAction, strategy?: string) => void;
  onInspect?: () => void;
  busy: boolean;
}) {
  const [strategy, setStrategy] = useState("fill");
  return (
    <div className="cleaning-toolbar">
      <span className="toolbar-label"><Brush size={16} aria-hidden="true" /> Clean data</span>
      <div className="cleaning-group" role="group" aria-label="Remove empty or duplicate data">
        <button disabled={busy} title="Remove repeated rows from this worksheet" onClick={() => onAction("duplicates")}><Copy size={15} aria-hidden="true" /> Remove duplicates</button>
        <button disabled={busy} title="Remove rows with no values" onClick={() => onAction("empty")}><Rows3 size={15} aria-hidden="true" /> Empty rows</button>
        <button disabled={busy} title="Remove columns with no values" onClick={() => onAction("empty_columns")}><Columns3 size={15} aria-hidden="true" /> Empty columns</button>
      </div>
      <div className="cleaning-group" role="group" aria-label="Handle missing values">
        <select aria-label="Missing value strategy" value={strategy} onChange={event => setStrategy(event.target.value)}>
          <option value="fill">Fill blank</option><option value="drop_rows">Drop rows</option>
          <option value="ffill">Forward fill</option><option value="bfill">Backward fill</option>
          <option value="mean">Mean</option><option value="median">Median</option>
          <option value="mode">Mode</option><option value="zero">Zero</option>
        </select>
        <button disabled={busy} title="Apply the selected missing-value strategy to this worksheet"
          onClick={() => onAction("missing", strategy)}><CircleOff size={15} aria-hidden="true" /> Handle missing</button>
      </div>
      <div className="cleaning-group" role="group" aria-label="Standardize and inspect data">
        <button disabled={busy} title="Trim cell values and standardize column names"
          onClick={() => onAction("standardize")}><Space size={15} aria-hidden="true" /> Standardize</button>
        {onInspect && <button disabled={busy} title="Review worksheet quality and missing values"
          onClick={onInspect}><ScanSearch size={15} aria-hidden="true" /> Inspect</button>}
      </div>
    </div>
  );
}
