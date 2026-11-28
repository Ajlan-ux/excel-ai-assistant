from pathlib import Path
from contextlib import contextmanager
from copy import copy
from datetime import date, datetime
import re
from typing import Any

import pandas as pd
from openpyxl import load_workbook, Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import coordinate_to_tuple


class ExcelError(ValueError):
    pass


class ExcelEngine:
    @staticmethod
    @contextmanager
    def _open_workbook(path: Path):
        workbook = load_workbook(path)
        try:
            yield workbook
        finally:
            workbook.close()

    @staticmethod
    def validate_path(path: Path) -> Path:
        if path.suffix.lower() not in {".xlsx", ".xls"}:
            raise ExcelError("Unsupported Excel file. Use .xlsx or .xls.")
        if not path.is_file():
            raise ExcelError("Workbook could not be opened.")
        return path

    @staticmethod
    def worksheet_names(path: Path) -> list[str]:
        ExcelEngine.validate_path(path)
        try:
            if path.suffix.lower() == ".xls":
                with pd.ExcelFile(path) as workbook:
                    return workbook.sheet_names
            workbook = load_workbook(path, read_only=True, data_only=False)
            try:
                return workbook.sheetnames
            finally:
                workbook.close()
        except Exception as exc:
            raise ExcelError("Workbook could not be opened.") from exc

    @staticmethod
    def read_sheet(path: Path, sheet_name: str) -> dict[str, Any]:
        ExcelEngine.validate_path(path)
        try:
            df = pd.read_excel(path, sheet_name=sheet_name, dtype=object)
        except Exception as exc:
            raise ExcelError("Worksheet not found or the workbook could not be read.") from exc
        df = df.where(pd.notna(df), "")
        columns = [str(column) for column in df.columns]
        workbook = load_workbook(path, data_only=False)
        try:
            worksheet = workbook[sheet_name]
            rows = []
            formulas_not_calculated = []
            for index, values in df.iterrows():
                row = {"__row": int(index) + 2}
                row_formulas = {}
                for column_index, (key, value) in enumerate(values.items(), start=1):
                    cell_value = "" if pd.isna(value) else value.item() if hasattr(value, "item") else value
                    excel_value = worksheet.cell(row=int(index) + 2, column=column_index).value
                    if isinstance(excel_value, str) and excel_value.startswith("="):
                        row_formulas[str(key)] = excel_value
                        try:
                            from .formula_engine import FormulaEngine
                            cell_value = FormulaEngine.evaluate(excel_value, worksheet)
                        except ExcelError:
                            cell_value = excel_value
                            formulas_not_calculated.append(worksheet.cell(row=int(index) + 2, column=column_index).coordinate)
                    row[str(key)] = cell_value
                if row_formulas:
                    row["__formulas"] = row_formulas
                rows.append(row)
        finally:
            workbook.close()
        return {
            "sheet_name": sheet_name,
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "column_count": len(columns),
            "formulas_not_calculated": formulas_not_calculated,
        }

    @staticmethod
    def read_dataframe(path: Path, sheet_name: str) -> pd.DataFrame:
        ExcelEngine.validate_path(path)
        try:
            return pd.read_excel(path, sheet_name=sheet_name)
        except Exception as exc:
            raise ExcelError("Worksheet not found or the workbook could not be read.") from exc

    @staticmethod
    def read_computed_dataframe(path: Path, sheet_name: str) -> pd.DataFrame:
        data = ExcelEngine.read_sheet(path, sheet_name)
        records = [
            {column: row.get(column) for column in data["columns"]}
            for row in data["rows"]
        ]
        return pd.DataFrame(records, columns=data["columns"])

    @staticmethod
    def update_cells(path: Path, sheet_name: str, updates: list[dict[str, Any]]) -> dict[str, Any]:
        ExcelEngine.validate_path(path)
        with ExcelEngine._open_workbook(path) as wb:
            if sheet_name not in wb.sheetnames:
                raise ExcelError("Worksheet not found.")
            ws = wb[sheet_name]
            for update in updates:
                cell = str(update.get("cell", ""))
                if not re.fullmatch(r"\$?[A-Za-z]{1,3}\$?[1-9]\d*", cell):
                    raise ExcelError("Invalid cell reference.")
                value = update.get("value")
                if isinstance(value, str) and value.startswith("="):
                    from .formula_engine import FormulaEngine
                    FormulaEngine.evaluate(value, ws)
                ws[cell.replace("$", "").upper()] = value
            wb.save(path)
        return {"updated": len(updates)}

    @staticmethod
    def save_sheet(path: Path, sheet_name: str, records: list[dict[str, Any]]) -> dict[str, Any]:
        ExcelEngine.validate_path(path)
        with ExcelEngine._open_workbook(path) as wb:
            if sheet_name not in wb.sheetnames:
                raise ExcelError("Worksheet not found.")
            ws = wb[sheet_name]
            if not records:
                for row in ws.iter_rows():
                    for cell in row:
                        cell.value = None
                wb.save(path)
                return {"saved": 0}
            columns = [str(key) for key in records[0].keys() if not str(key).startswith("__")]
            from .formula_engine import FormulaEngine
            for record in records:
                formulas = record.get("__formulas", {})
                for column in columns:
                    value = formulas.get(column, record.get(column, ""))
                    if isinstance(value, str) and value.startswith("="):
                        FormulaEngine.evaluate(value, ws)
            old_max_row = ws.max_row
            old_max_column = ws.max_column
            for row in range(1, max(old_max_row, len(records) + 1) + 1):
                for column in range(1, max(old_max_column, len(columns)) + 1):
                    ws.cell(row, column).value = None
            for column, value in enumerate(columns, start=1):
                ws.cell(1, column, value)
            for row_index, record in enumerate(records, start=2):
                for column_index, column in enumerate(columns, start=1):
                    value = record.get("__formulas", {}).get(column, record.get(column, ""))
                    ws.cell(row_index, column_index, value)
            wb.save(path)
        return {"saved": len(records)}

    @staticmethod
    def create_sheet(path: Path, sheet_name: str) -> dict[str, str]:
        ExcelEngine.validate_path(path)
        name = sheet_name.strip()
        if not name or len(name) > 31 or re.search(r"[\\/*?:\[\]]", name):
            raise ExcelError("Worksheet name must be 1–31 characters and cannot contain \\ / * ? : [ ].")
        with ExcelEngine._open_workbook(path) as workbook:
            if name in workbook.sheetnames:
                raise ExcelError("A worksheet with that name already exists.")
            workbook.create_sheet(name)
            workbook.save(path)
        return {"sheet_name": name}

    @staticmethod
    def rename_sheet(path: Path, current_name: str, new_name: str) -> dict[str, str]:
        ExcelEngine.validate_path(path)
        name = new_name.strip()
        if not name or len(name) > 31 or re.search(r"[\\/*?:\[\]]", name):
            raise ExcelError("Worksheet name must be 1–31 characters and cannot contain \\ / * ? : [ ].")
        with ExcelEngine._open_workbook(path) as workbook:
            if current_name not in workbook.sheetnames:
                raise ExcelError("Worksheet not found.")
            if name != current_name and name in workbook.sheetnames:
                raise ExcelError("A worksheet with that name already exists.")
            workbook[current_name].title = name
            workbook.save(path)
        return {"old_name": current_name, "sheet_name": name}

    @staticmethod
    def delete_sheet(path: Path, sheet_name: str) -> dict[str, str]:
        ExcelEngine.validate_path(path)
        with ExcelEngine._open_workbook(path) as workbook:
            if sheet_name not in workbook.sheetnames:
                raise ExcelError("Worksheet not found.")
            if len(workbook.sheetnames) == 1:
                raise ExcelError("A workbook must contain at least one worksheet.")
            del workbook[sheet_name]
            workbook.save(path)
        return {"deleted": sheet_name}

    @staticmethod
    def delete_rows(path: Path, sheet_name: str, row_numbers: list[int]) -> dict[str, int]:
        ExcelEngine.validate_path(path)
        with ExcelEngine._open_workbook(path) as workbook:
            if sheet_name not in workbook.sheetnames:
                raise ExcelError("Worksheet not found.")
            sheet = workbook[sheet_name]
            rows = sorted(set(row_numbers), reverse=True)
            if any(row < 2 or row > sheet.max_row for row in rows):
                raise ExcelError("Rows must reference existing data rows (row 2 or later).")
            for row in rows:
                sheet.delete_rows(row, 1)
            workbook.save(path)
        return {"deleted": len(rows)}

    @staticmethod
    def delete_column(path: Path, sheet_name: str, column_name: str) -> dict[str, str]:
        ExcelEngine.validate_path(path)
        with ExcelEngine._open_workbook(path) as workbook:
            if sheet_name not in workbook.sheetnames:
                raise ExcelError("Worksheet not found.")
            sheet = workbook[sheet_name]
            headers = [str(sheet.cell(1, column).value or "") for column in range(1, sheet.max_column + 1)]
            if column_name not in headers:
                raise ExcelError("Column not found.")
            index = headers.index(column_name) + 1
            if len([header for header in headers if header]) <= 1:
                raise ExcelError("A worksheet must keep at least one data column.")
            sheet.delete_cols(index, 1)
            workbook.save(path)
        return {"deleted": column_name}

    @staticmethod
    def apply_formula(path: Path, sheet_name: str, cell: str, formula: str) -> dict[str, Any]:
        ExcelEngine.validate_path(path)
        if not re.fullmatch(r"\$?[A-Za-z]{1,3}\$?[1-9]\d*", cell):
            raise ExcelError("Invalid cell reference.")
        from .formula_engine import FormulaEngine
        return FormulaEngine.apply(path, sheet_name, cell.replace("$", "").upper(), formula)

    @staticmethod
    def format_cells(path: Path, sheet_name: str, cell_range: str,
                     formatting: dict[str, Any]) -> dict[str, Any]:
        ExcelEngine.validate_path(path)
        with ExcelEngine._open_workbook(path) as workbook:
            if sheet_name not in workbook.sheetnames:
                raise ExcelError("Worksheet not found.")
            sheet = workbook[sheet_name]
            try:
                cells = sheet[cell_range]
            except (ValueError, KeyError) as exc:
                raise ExcelError("Invalid cell or range reference.") from exc
            if not isinstance(cells, tuple):
                cells = ((cells,),)
            elif cells and not isinstance(cells[0], tuple):
                cells = (cells,)
            allowed_alignment = {"left", "center", "right", "justify", "general"}
            allowed_border = {"thin", "medium", "thick", "dashed", "dotted", "double", "hair"}
            for row in cells:
                for cell in row:
                    if "bold" in formatting or "italic" in formatting or "font_size" in formatting or "font_color" in formatting:
                        font = copy(cell.font)
                        if "bold" in formatting:
                            font.bold = bool(formatting["bold"])
                        if "italic" in formatting:
                            font.italic = bool(formatting["italic"])
                        if "font_size" in formatting:
                            size = float(formatting["font_size"])
                            if not 6 <= size <= 72:
                                raise ExcelError("Font size must be between 6 and 72.")
                            font.sz = size
                        if "font_color" in formatting:
                            font.color = ExcelEngine._color(formatting["font_color"])
                        cell.font = font
                    if "background_color" in formatting:
                        cell.fill = PatternFill(fill_type="solid", fgColor=ExcelEngine._color(formatting["background_color"]))
                    if "alignment" in formatting:
                        alignment = str(formatting["alignment"]).lower()
                        if alignment not in allowed_alignment:
                            raise ExcelError("Unsupported text alignment.")
                        cell.alignment = Alignment(horizontal=alignment, vertical=cell.alignment.vertical)
                    if "number_format" in formatting:
                        number_format = str(formatting["number_format"])
                        if len(number_format) > 80:
                            raise ExcelError("Number format is too long.")
                        cell.number_format = number_format
                    if "border" in formatting:
                        border_style = str(formatting["border"]).lower()
                        if border_style not in allowed_border:
                            raise ExcelError("Unsupported border style.")
                        side = Side(style=border_style, color="A6B8AC")
                        cell.border = Border(left=side, right=side, top=side, bottom=side)
            workbook.save(path)
        return {"formatted": cell_range}

    @staticmethod
    def set_dimension(path: Path, sheet_name: str, dimension: str,
                      size: float) -> dict[str, Any]:
        ExcelEngine.validate_path(path)
        if not 3 <= size <= 255:
            raise ExcelError("Dimension size must be between 3 and 255.")
        with ExcelEngine._open_workbook(path) as workbook:
            if sheet_name not in workbook.sheetnames:
                raise ExcelError("Worksheet not found.")
            sheet = workbook[sheet_name]
            if dimension.upper().startswith(("ROW:", "ROWS:")):
                row = int(re.sub(r"\D", "", dimension.split(":", 1)[1]) or "0")
                if row < 1:
                    raise ExcelError("Provide a row number in the dimension field (for example ROW:3).")
                sheet.row_dimensions[row].height = size
                result = {"row": row, "height": size}
            else:
                column = dimension.split(":", 1)[-1].upper()
                if not re.fullmatch(r"[A-Z]{1,3}", column):
                    raise ExcelError("Provide a column letter in the dimension field (for example C).")
                sheet.column_dimensions[column].width = size
                result = {"column": column, "width": size}
            workbook.save(path)
        return result

    @staticmethod
    def export_copy(path: Path, destination: Path) -> Path:
        ExcelEngine.validate_path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.suffix.lower() not in {".xlsx", ".xls"}:
            destination = destination.with_suffix(".xlsx")
        if path == destination:
            return path
        import shutil
        shutil.copy2(path, destination)
        return destination

    @staticmethod
    def remove_duplicates(path: Path, sheet_name: str, subset: list[str] | None = None) -> dict[str, Any]:
        df = ExcelEngine.read_computed_dataframe(path, sheet_name)
        if subset and not set(subset).issubset(set(df.columns)):
            raise ExcelError("One or more duplicate-check columns are not in this worksheet.")
        original = len(df)
        duplicate_rows = [int(index) + 2 for index in df.index[df.duplicated(subset=subset)]]
        if duplicate_rows:
            ExcelEngine.delete_rows(path, sheet_name, duplicate_rows)
        return {"original_rows": original, "removed": len(duplicate_rows),
                "remaining_rows": original - len(duplicate_rows)}

    @staticmethod
    def sort_rows(path: Path, sheet_name: str, column_name: str, ascending: bool = True) -> dict[str, Any]:
        ExcelEngine.validate_path(path)
        with ExcelEngine._open_workbook(path) as workbook:
            if sheet_name not in workbook.sheetnames:
                raise ExcelError("Worksheet not found.")
            sheet = workbook[sheet_name]
            headers = [str(sheet.cell(1, column).value or "") for column in range(1, sheet.max_column + 1)]
            if column_name not in headers:
                raise ExcelError("The requested sort column is not in this worksheet.")
            sort_column = headers.index(column_name) + 1
            start_row, end_row = 2, sheet.max_row
            if end_row < start_row:
                return {"sorted": True, "column": column_name, "rows": 0}
            if any(isinstance(sheet.cell(row, column).value, str) and
                   sheet.cell(row, column).value.startswith("=")
                   for row in range(start_row, end_row + 1)
                   for column in range(1, sheet.max_column + 1)):
                raise ExcelError("Sorting is unavailable for worksheets containing formulas.")
            if any(
                not (merged.max_row < start_row or merged.min_row > end_row)
                for merged in sheet.merged_cells.ranges
            ):
                raise ExcelError("Sorting is unavailable when merged cells overlap the data rows.")

            snapshots = []
            for row in range(start_row, end_row + 1):
                snapshots.append({
                    "values": [sheet.cell(row, column).value for column in range(1, sheet.max_column + 1)],
                    "styles": [copy(sheet.cell(row, column)._style)
                               for column in range(1, sheet.max_column + 1)],
                    "hyperlinks": [copy(sheet.cell(row, column).hyperlink)
                                   for column in range(1, sheet.max_column + 1)],
                    "comments": [copy(sheet.cell(row, column).comment)
                                 for column in range(1, sheet.max_column + 1)],
                    "height": sheet.row_dimensions[row].height,
                })

            def sort_key(record: dict[str, Any]) -> tuple[int, Any]:
                value = record["values"][sort_column - 1]
                if value is None or value == "":
                    return (3, "")
                if isinstance(value, bool):
                    return (0, int(value))
                if isinstance(value, (int, float)):
                    return (0, float(value))
                if isinstance(value, (date, datetime)):
                    return (1, value.isoformat())
                return (2, str(value).casefold())

            snapshots.sort(key=sort_key, reverse=not ascending)
            for row_offset, record in enumerate(snapshots):
                destination_row = start_row + row_offset
                sheet.row_dimensions[destination_row].height = record["height"]
                for column_offset, value in enumerate(record["values"], start=1):
                    cell = sheet.cell(destination_row, column_offset)
                    cell.value = value
                    cell._style = copy(record["styles"][column_offset - 1])
                    cell.hyperlink = copy(record["hyperlinks"][column_offset - 1])
                    cell.comment = copy(record["comments"][column_offset - 1])
            workbook.save(path)
        return {"sorted": True, "column": column_name, "ascending": ascending,
                "rows": len(snapshots)}

    @staticmethod
    def missing_values(path: Path, sheet_name: str) -> dict[str, Any]:
        df = ExcelEngine.read_dataframe(path, sheet_name)
        missing = df.isna().sum()
        return {
            "total_missing": int(missing.sum()),
            "by_column": {str(key): int(value) for key, value in missing.items()},
            "rows": [int(index) + 2 for index in df[df.isna().any(axis=1)].index],
        }

    @staticmethod
    def clean_missing(path: Path, sheet_name: str, strategy: str = "drop_rows",
                      fill_value: Any = None, columns: list[str] | None = None) -> dict[str, Any]:
        df = ExcelEngine.read_computed_dataframe(path, sheet_name)
        targets = columns or list(df.columns)
        if not set(targets).issubset(set(df.columns)):
            raise ExcelError("One or more missing-value columns are not in this worksheet.")
        if strategy not in {"drop_rows", "fill", "fill_value", "ffill", "bfill",
                            "mean", "median", "mode", "zero"}:
            raise ExcelError("Unsupported missing-value strategy.")
        missing_mask = df[targets].isna() | df[targets].astype(str).apply(lambda col: col.str.strip().eq(""))
        if strategy == "drop_rows":
            rows_to_delete = [
                int(index) + 2 for index in df.index[missing_mask.any(axis=1)]
            ]
            if rows_to_delete:
                ExcelEngine.delete_rows(path, sheet_name, rows_to_delete)
            return {"before": len(df), "after": len(df) - len(rows_to_delete),
                    "affected_rows": len(rows_to_delete), "strategy": strategy}

        updates: list[dict[str, Any]] = []
        workbook = load_workbook(path, data_only=False)
        try:
            if sheet_name not in workbook.sheetnames:
                raise ExcelError("Worksheet not found.")
            sheet = workbook[sheet_name]
            headers = [str(sheet.cell(1, column).value or "") for column in range(1, sheet.max_column + 1)]
            for column in targets:
                values = df[column]
                if strategy in {"fill", "fill_value"}:
                    replacement = fill_value if fill_value is not None else ""
                    filled = values.where(~missing_mask[column], replacement)
                elif strategy in {"ffill", "bfill"}:
                    filled = values.replace(r"^\s*$", pd.NA, regex=True)
                    filled = filled.ffill() if strategy == "ffill" else filled.bfill()
                elif strategy in {"mean", "median", "mode", "zero"}:
                    if strategy == "mean":
                        numeric = pd.to_numeric(values, errors="coerce")
                        replacement = numeric.mean()
                    elif strategy == "median":
                        numeric = pd.to_numeric(values, errors="coerce")
                        replacement = numeric.median()
                    elif strategy == "mode":
                        modes = values[~missing_mask[column]].mode(dropna=True)
                        replacement = modes.iloc[0] if not modes.empty else None
                    else:
                        replacement = 0
                    if replacement is None or pd.isna(replacement):
                        raise ExcelError(f"No valid {strategy} replacement exists for {column}.")
                    filled = values.where(~missing_mask[column], replacement)
                else:
                    raise ExcelError("Unsupported missing-value strategy.")

                if str(column) not in headers:
                    raise ExcelError("One or more missing-value columns are not in this worksheet.")
                column_index = headers.index(str(column)) + 1
                for row_index, value in filled.items():
                    if missing_mask.at[row_index, column]:
                        if pd.isna(value):
                            value = ""
                        if hasattr(value, "item"):
                            value = value.item()
                        updates.append({
                            "cell": f"{get_column_letter(column_index)}{int(row_index) + 2}",
                            "value": value,
                        })
            for update in updates:
                sheet[update["cell"]] = update["value"]
            if updates:
                workbook.save(path)
        finally:
            workbook.close()
        return {"before": len(df), "after": len(df), "affected_cells": len(updates),
                "strategy": strategy}

    @staticmethod
    def empty_rows(path: Path, sheet_name: str) -> dict[str, Any]:
        df = ExcelEngine.read_dataframe(path, sheet_name)
        before = len(df)
        df = df.dropna(how="all")
        df = df.loc[~(df.astype(str).apply(lambda row: row.str.strip().eq("").all(), axis=1))]
        ExcelEngine._write_dataframe(path, sheet_name, df)
        return {"removed": before - len(df), "remaining_rows": len(df)}

    @staticmethod
    def standardize(path: Path, sheet_name: str, operations: list[str] | None = None) -> dict[str, Any]:
        df = ExcelEngine.read_dataframe(path, sheet_name)
        operations = operations or ["trim", "column_names"]
        if "trim" in operations:
            df = df.apply(lambda column: column.map(lambda value: value.strip() if isinstance(value, str) else value))
        if "column_names" in operations:
            df.columns = [
                str(column).strip().lower().replace(" ", "_").replace("-", "_")
                for column in df.columns
            ]
        ExcelEngine._write_dataframe(path, sheet_name, df)
        return {"operations": operations, "columns": list(df.columns), "row_count": len(df)}

    @staticmethod
    def remove_empty_columns(path: Path, sheet_name: str) -> dict[str, Any]:
        df = ExcelEngine.read_computed_dataframe(path, sheet_name)
        empty = [column for column in df.columns if df[column].isna().all() or
                 df[column].astype(str).str.strip().eq("").all()]
        if empty:
            workbook = load_workbook(path)
            try:
                if sheet_name not in workbook.sheetnames:
                    raise ExcelError("Worksheet not found.")
                sheet = workbook[sheet_name]
                headers = [str(sheet.cell(1, column).value or "") for column in range(1, sheet.max_column + 1)]
                indexes = sorted(
                    (headers.index(str(column)) + 1 for column in empty if str(column) in headers),
                    reverse=True,
                )
                if len(indexes) >= len([header for header in headers if header]):
                    raise ExcelError("A worksheet must keep at least one data column.")
                for index in indexes:
                    sheet.delete_cols(index, 1)
                workbook.save(path)
            finally:
                workbook.close()
        return {"removed": [str(column) for column in empty],
                "remaining_columns": len(df.columns) - len(empty)}

    @staticmethod
    def inspect_data(path: Path, sheet_name: str) -> dict[str, Any]:
        df = ExcelEngine.read_dataframe(path, sheet_name)
        return ExcelEngine.inspect_data_from_dataframe(df)

    @staticmethod
    def inspect_data_from_dataframe(df: pd.DataFrame) -> dict[str, Any]:
        blank_by_column = {}
        for column in df.columns:
            blank_by_column[str(column)] = int(
                (df[column].isna() | df[column].astype(str).str.strip().eq("")).sum()
            )
        empty_columns = [
            str(column) for column in df.columns
            if blank_by_column[str(column)] == len(df)
        ]
        inconsistent_dates = {}
        invalid_values = {}
        for column in df.columns:
            non_empty = df[column].dropna()
            non_empty = non_empty[non_empty.astype(str).str.strip().ne("")]
            if not len(non_empty):
                continue
            date_candidates = non_empty.astype(str).str.contains(r"[/.-]", regex=True)
            if date_candidates.sum() >= 2 and date_candidates.mean() > 0.6:
                parsed = pd.to_datetime(non_empty, errors="coerce", format="mixed")
                invalid_dates = [int(index) + 2 for index in non_empty.index[parsed.isna()]]
                formats = set()
                for value in non_empty.astype(str):
                    match = re.match(r"^\d{1,4}([/.-])\d{1,2}\1\d{1,4}$", value)
                    if match:
                        formats.add("separator:" + match.group(1))
                if invalid_dates or len(formats) > 1:
                    inconsistent_dates[str(column)] = {
                        "invalid_rows": invalid_dates,
                        "formats_detected": sorted(formats),
                    }
            numeric = pd.to_numeric(non_empty, errors="coerce")
            if numeric.notna().sum() and numeric.isna().any():
                invalid_values[str(column)] = [
                    int(index) + 2 for index in non_empty.index[numeric.isna()]
                ]
        return {
            "duplicate_rows": int(df.duplicated().sum()),
            "blank_cells": int(sum(blank_by_column.values())),
            "blank_by_column": blank_by_column,
            "empty_columns": empty_columns,
            "empty_rows": [
                int(index) + 2 for index, row in df.iterrows()
                if all(pd.isna(value) or str(value).strip() == "" for value in row)
            ],
            "inconsistent_dates": inconsistent_dates,
            "invalid_values": invalid_values,
        }

    @staticmethod
    def group_data(path: Path, sheet_name: str, group_by: str, value_column: str,
                   operation: str = "sum") -> dict[str, Any]:
        df = ExcelEngine.read_dataframe(path, sheet_name)
        if group_by not in df.columns or value_column not in df.columns:
            raise ExcelError("Selected analysis columns are not available.")
        if group_by == value_column:
            raise ExcelError("Grouping and analysis columns must be different.")
        if operation not in {"sum", "mean", "count", "min", "max"}:
            raise ExcelError("Unsupported grouping operation.")
        working = df[[group_by, value_column]].copy()
        invalid_values = 0
        if operation != "count":
            numeric_values = pd.to_numeric(working[value_column], errors="coerce")
            invalid_values = int((working[value_column].notna() & numeric_values.isna()).sum())
            working[value_column] = numeric_values
        grouped = getattr(working.groupby(group_by, dropna=False)[value_column], operation)()
        return {"group_by": group_by, "value_column": value_column, "operation": operation,
                "invalid_values_excluded": invalid_values,
                "data": [{"group": str(key),
                          "value": (int(value) if operation == "count" else
                                    float(value) if pd.notna(value) else None)}
                         for key, value in grouped.items()]}

    @staticmethod
    def summary(path: Path, sheet_name: str) -> dict[str, Any]:
        df = ExcelEngine.read_dataframe(path, sheet_name)
        numeric = df.select_dtypes(include="number")
        stats = {}
        for column in numeric.columns:
            series = numeric[column].dropna()
            stats[str(column)] = {
                "count": int(series.count()),
                "sum": float(series.sum()),
                "average": float(series.mean()) if len(series) else 0,
                "min": float(series.min()) if len(series) else 0,
                "max": float(series.max()) if len(series) else 0,
            }
        return {
            "row_count": len(df),
            "column_count": len(df.columns),
            "missing_values": int(df.isna().sum().sum()),
            "numeric": stats,
            "columns": list(df.columns),
        }

    @staticmethod
    def chart_data(path: Path, sheet_name: str, x_axis: str, y_axis: str) -> dict[str, Any]:
        df = ExcelEngine.read_dataframe(path, sheet_name)
        if x_axis not in df.columns or y_axis not in df.columns:
            raise ExcelError("Selected chart columns are not available.")
        result = df[[x_axis, y_axis]].dropna()
        return {
            "data": [
                {str(x_axis): row[x_axis].item() if hasattr(row[x_axis], "item") else row[x_axis],
                 str(y_axis): row[y_axis].item() if hasattr(row[y_axis], "item") else row[y_axis]}
                for _, row in result.iterrows()
            ],
            "x_axis": x_axis,
            "y_axis": y_axis,
        }

    @staticmethod
    def compare(path_a: Path, sheet_a: str, path_b: Path, sheet_b: str,
                key_columns: list[str] | None = None) -> dict[str, Any]:
        left = ExcelEngine.read_dataframe(path_a, sheet_a)
        right = ExcelEngine.read_dataframe(path_b, sheet_b)
        left_columns = set(str(column) for column in left.columns)
        right_columns = set(str(column) for column in right.columns)
        keys = key_columns or []
        added = removed = modified = matching = 0
        if len(keys) == 1 and keys[0] in left.columns and keys[0] in right.columns:
            key = keys[0]
            left_keys = set(left[key].astype(str).tolist())
            right_keys = set(right[key].astype(str).tolist())
            added = len(right_keys - left_keys)
            removed = len(left_keys - right_keys)
            overlap = left_keys & right_keys
            matching = len(overlap)
            modified = sum(
                1 for value in overlap
                if not left[left[key].astype(str) == value].iloc[0].equals(
                    right[right[key].astype(str) == value].iloc[0]
                )
            )
            matching -= modified
        else:
            left_records = left.astype(str).drop_duplicates()
            right_records = right.astype(str).drop_duplicates()
            matching = len(left_records.merge(right_records, how="inner"))
        return {
            "left_rows": len(left),
            "right_rows": len(right),
            "added": added,
            "removed": removed,
            "modified": modified,
            "matching": matching,
            "missing_values": int(left.isna().sum().sum()) + int(right.isna().sum().sum()),
            "left_only_columns": sorted(right_columns - left_columns),
            "right_only_columns": sorted(left_columns - right_columns),
        }

    @staticmethod
    def _write_dataframe(path: Path, sheet_name: str, df: pd.DataFrame) -> None:
        with ExcelEngine._open_workbook(path) as wb:
            if sheet_name not in wb.sheetnames:
                raise ExcelError("Worksheet not found.")
            ws = wb[sheet_name]
            old_rows, old_columns = ws.max_row, ws.max_column
            for row in range(1, max(old_rows, len(df) + 1) + 1):
                for column in range(1, max(old_columns, len(df.columns)) + 1):
                    ws.cell(row, column).value = None
            for column, name in enumerate(df.columns, start=1):
                ws.cell(1, column, str(name))
            for row_index, row in enumerate(df.itertuples(index=False, name=None), start=2):
                for column_index, value in enumerate(row, start=1):
                    ws.cell(row_index, column_index, "" if pd.isna(value) else value)
            wb.save(path)

    @staticmethod
    def _color(value: Any) -> str:
        color = str(value).replace("#", "").upper()
        if not re.fullmatch(r"[0-9A-F]{6}", color):
            raise ExcelError("Colors must be six-digit hexadecimal values.")
        return color
