from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import pandas as pd
import pypdfium2 as pdfium
from docx import Document
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from .excel_engine import ExcelEngine, ExcelError

MAX_ARCHIVE_BYTES = 200 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 5000
MAX_PDF_PAGES = 500
MAX_EXTRACTED_PDF_PAGES = 40
MAX_PREVIEW_CHARS = 30000
MAX_AI_CHARS = 12000
SUPPORTED_SUFFIXES = {".xlsx", ".xls", ".csv", ".pdf", ".docx"}
_NUMBER_PATTERN = re.compile(r"(?<![\w.])[+-]?\d[\d,]*(?:\.\d+)?%?(?![\w.])")


class DocumentError(ValueError):
    pass


def safe_display_filename(filename: str) -> str:
    value = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    value = re.sub(r"[\x00-\x1f<>:\"|?*]", "_", value)
    suffix = Path(value).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise DocumentError("Supported file types are .xlsx, .xls, .csv, .pdf, and .docx.")
    stem = Path(value).stem.strip(" .")
    if not stem:
        stem = "uploaded-file"
    return f"{stem[:220]}{suffix}"


def _validate_zip(path: Path, expected_entry: str) -> None:
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ARCHIVE_ENTRIES:
                raise DocumentError("The document contains too many internal entries.")
            if sum(entry.file_size for entry in entries) > MAX_ARCHIVE_BYTES:
                raise DocumentError("The expanded document exceeds the safe processing limit.")
            if expected_entry not in archive.namelist():
                raise DocumentError("The file contents do not match its extension.")
    except zipfile.BadZipFile as exc:
        raise DocumentError("The file is not a valid Office document.") from exc


def _csv_encoding(path: Path) -> str:
    try:
        pd.read_csv(path, nrows=5, encoding="utf-8-sig", on_bad_lines="error")
        return "utf-8-sig"
    except UnicodeDecodeError:
        try:
            pd.read_csv(path, nrows=5, encoding="cp1252", on_bad_lines="error")
            return "cp1252"
        except (UnicodeDecodeError, pd.errors.ParserError) as exc:
            raise DocumentError("The CSV is not valid UTF-8 or Windows-1252 text.") from exc
    except pd.errors.ParserError as exc:
        raise DocumentError("The CSV could not be parsed.") from exc


def pdf_page_count(path: Path) -> int:
    document = None
    try:
        document = pdfium.PdfDocument(str(path))
        return len(document)
    except Exception as exc:
        raise DocumentError("The PDF could not be opened or is encrypted.") from exc
    finally:
        if document is not None:
            document.close()


def _read_pdf_pages(path: Path, max_pages: int = MAX_EXTRACTED_PDF_PAGES) -> tuple[list[tuple[int, str]], int]:
    document = None
    try:
        document = pdfium.PdfDocument(str(path))
        page_count = len(document)
        if page_count > MAX_PDF_PAGES:
            raise DocumentError(f"PDFs are limited to {MAX_PDF_PAGES} pages.")
        pages: list[tuple[int, str]] = []
        for page_index in range(min(page_count, max_pages)):
            page = document[page_index]
            text_page = None
            try:
                text_page = page.get_textpage()
                pages.append((page_index, text_page.get_text_range() or ""))
            finally:
                if text_page is not None:
                    text_page.close()
                page.close()
        return pages, page_count
    except DocumentError:
        raise
    except Exception as exc:
        raise DocumentError("The PDF could not be opened or is encrypted.") from exc
    finally:
        if document is not None:
            document.close()


def _table_rows(lines: list[str]) -> list[list[str]]:
    rows = []
    for line in lines:
        if "\t" in line or "|" in line or re.search(r"\s{2,}", line):
            cells = [cell.strip() for cell in re.split(r"\t+|\s*\|\s*|\s{2,}", line.strip()) if cell.strip()]
            if len(cells) > 1:
                rows.append(cells)
    return rows


def validate_upload(path: Path, suffix: str) -> str | None:
    suffix = suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise DocumentError("Supported file types are .xlsx, .xls, .csv, .pdf, and .docx.")
    if not path.is_file() or path.stat().st_size == 0:
        raise DocumentError("The uploaded file is empty.")

    if suffix == ".pdf":
        with path.open("rb") as source:
            signature = source.read(5)
        if signature != b"%PDF-":
            raise DocumentError("The file contents do not match the .pdf extension.")
        page_count = pdf_page_count(path)
        if not page_count:
            raise DocumentError("The PDF contains no readable pages.")
        if page_count > MAX_PDF_PAGES:
            raise DocumentError(f"PDFs are limited to {MAX_PDF_PAGES} pages.")
        _read_pdf_pages(path, max_pages=1)
        return None

    if suffix == ".docx":
        _validate_zip(path, "word/document.xml")
        try:
            Document(path)
        except Exception as exc:
            raise DocumentError("The DOCX document could not be opened.") from exc
        return None

    if suffix == ".xlsx":
        _validate_zip(path, "xl/workbook.xml")
        try:
            ExcelEngine.worksheet_names(path)
        except ExcelError as exc:
            raise DocumentError("The Excel workbook could not be opened.") from exc
        return None

    if suffix == ".xls":
        with path.open("rb") as source:
            if source.read(8) != bytes.fromhex("D0CF11E0A1B11AE1"):
                raise DocumentError("The file contents do not match the .xls extension.")
        try:
            pd.ExcelFile(path)
        except Exception as exc:
            raise DocumentError("The Excel workbook could not be opened.") from exc
        return None

    return _csv_encoding(path)


def prepare_upload(path: Path, display_name: str, csv_encoding: str | None) -> tuple[Path, str]:
    suffix = Path(display_name).suffix.lower()
    if suffix not in {".xls", ".csv"}:
        return path, display_name

    converted_path = path.with_suffix(".xlsx")
    try:
        if suffix == ".csv":
            dataframe = pd.read_csv(path, encoding=csv_encoding or "utf-8-sig", on_bad_lines="error")
            with pd.ExcelWriter(converted_path, engine="openpyxl") as writer:
                dataframe.to_excel(writer, sheet_name="Data", index=False)
            final_name = display_name
        else:
            source = pd.ExcelFile(path)
            with pd.ExcelWriter(converted_path, engine="openpyxl") as writer:
                for sheet_name in source.sheet_names:
                    dataframe = pd.read_excel(source, sheet_name=sheet_name)
                    dataframe.to_excel(writer, sheet_name=sheet_name[:31], index=False)
            final_name = str(Path(display_name).with_suffix(".xlsx"))
    except Exception as exc:
        converted_path.unlink(missing_ok=True)
        raise DocumentError(f"The {suffix} file could not be converted to an editable workbook.") from exc
    path.unlink(missing_ok=True)
    return converted_path, final_name


def file_kind(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    return {
        ".xlsx": "excel",
        ".xls": "excel",
        ".csv": "csv",
        ".pdf": "pdf",
        ".docx": "docx",
    }.get(suffix, "unknown")


def document_segments(path: Path, kind: str) -> tuple[list[dict[str, Any]], list[list[list[str]]]]:
    segments: list[dict[str, Any]] = []
    tables: list[list[list[str]]] = []
    if kind == "docx":
        document = Document(path)
        for index, paragraph in enumerate(document.paragraphs):
            if paragraph.text.strip():
                segments.append({"index": index, "text": paragraph.text, "location": f"Paragraph {index + 1}"})
        for table in document.tables[:10]:
            tables.append([
                [cell.text[:500] for cell in row.cells]
                for row in table.rows[:50]
            ])
    elif kind == "pdf":
        pages, _ = _read_pdf_pages(path)
        for page_index, text in pages:
            lines = text.splitlines()
            for line_index, line in enumerate(lines):
                if line.strip():
                    segments.append({
                        "index": len(segments),
                        "text": line,
                        "location": f"Page {page_index + 1}, line {line_index + 1}",
                    })
            rows = _table_rows(lines)
            if rows:
                tables.append([[cell[:500] for cell in row] for row in rows[:50]])
    return segments, tables


def preview_file(path: Path, filename: str) -> dict[str, Any]:
    kind = file_kind(filename)
    if kind in {"excel", "csv"}:
        worksheets = ExcelEngine.worksheet_names(path)
        sheet_data = ExcelEngine.read_sheet(path, worksheets[0]) if worksheets else {
            "columns": [], "rows": [], "row_count": 0, "column_count": 0,
        }
        return {
            "file_type": kind,
            "worksheet_names": worksheets,
            "sheet_name": worksheets[0] if worksheets else "",
            "columns": sheet_data["columns"],
            "rows": sheet_data["rows"][:100],
            "row_count": sheet_data["row_count"],
            "column_count": sheet_data["column_count"],
            "truncated": sheet_data["row_count"] > 100,
        }

    segments, tables = document_segments(path, kind)
    text = "\n".join(segment["text"] for segment in segments)
    content = text[:MAX_PREVIEW_CHARS]
    page_count = pdf_page_count(path) if kind == "pdf" else None
    return {
        "file_type": kind,
        "text": content,
        "segments": segments[:200],
        "tables": tables[:20],
        "page_count": page_count,
        "truncated": (
            len(text) > MAX_PREVIEW_CHARS
            or len(segments) > 200
            or (kind == "pdf" and page_count is not None and page_count > MAX_EXTRACTED_PDF_PAGES)
        ),
        "scanned_or_empty": kind == "pdf" and not text.strip(),
    }


def normalized_number_tokens(value: str) -> list[str]:
    return _NUMBER_PATTERN.findall(value)


def corrected_copy(path: Path, kind: str, replacements: list[dict[str, Any]]) -> tuple[bytes, str, str]:
    validated: dict[int, str] = {}
    for replacement in replacements:
        index = replacement.get("index")
        source = replacement.get("source")
        updated = replacement.get("replacement")
        if not isinstance(index, int) or not isinstance(source, str) or not isinstance(updated, str):
            raise DocumentError("Each selected suggestion must include a paragraph, source, and replacement.")
        if not updated.strip() or len(updated) > 4000:
            raise DocumentError("A replacement must contain between 1 and 4,000 characters.")
        if normalized_number_tokens(source) != normalized_number_tokens(updated):
            raise DocumentError("A selected suggestion changes numeric values; review it manually instead.")
        validated[index] = updated

    if kind == "docx":
        document = Document(path)
        changed: list[str] = []
        source_by_index = {item["index"]: item["source"] for item in replacements}
        for index, replacement in validated.items():
            if index < 0 or index >= len(document.paragraphs):
                raise DocumentError("A selected suggestion refers to a paragraph that no longer exists.")
            paragraph = document.paragraphs[index]
            if paragraph.text != source_by_index.get(index):
                raise DocumentError("The document changed after analysis. Analyze it again before applying fixes.")
            paragraph.text = replacement
            changed.append(f"Paragraph {index + 1}")
        output = io.BytesIO()
        document.save(output)
        corrected_text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        return output.getvalue(), corrected_text[:MAX_PREVIEW_CHARS], ", ".join(changed)

    if kind == "pdf":
        segments, _ = document_segments(path, kind)
        source_by_index = {item["index"]: item["text"] for item in segments}
        lines: list[str] = []
        changed: list[str] = []
        for segment in segments:
            index = segment["index"]
            original = segment["text"]
            if index in validated and source_by_index.get(index) != next(
                item["source"] for item in replacements if item["index"] == index
            ):
                raise DocumentError("The PDF changed after analysis. Analyze it again before applying fixes.")
            replacement = validated.get(index, original)
            if replacement != original:
                changed.append(segment["location"])
            lines.append(replacement)
        output = io.BytesIO()
        document = SimpleDocTemplate(
            output, pagesize=letter, rightMargin=0.75 * inch,
            leftMargin=0.75 * inch, topMargin=0.75 * inch, bottomMargin=0.75 * inch,
        )
        styles = getSampleStyleSheet()
        story = [Paragraph("Reviewed copy — original file unchanged", styles["Title"]), Spacer(1, 0.2 * inch)]
        story.extend(Paragraph(escape(line) or " ", styles["BodyText"]) for line in lines)
        document.build(story)
        return output.getvalue(), "\n".join(lines)[:MAX_PREVIEW_CHARS], ", ".join(changed)

    raise DocumentError("Automatic copy generation is available for PDF and DOCX documents.")


def csv_download(path: Path) -> bytes:
    try:
        sheet = ExcelEngine.worksheet_names(path)[0]
        frame = pd.read_excel(path, sheet_name=sheet)
        return frame.to_csv(index=False).encode("utf-8-sig")
    except (ExcelError, IndexError, OSError) as exc:
        raise DocumentError("The CSV workbook could not be exported.") from exc
