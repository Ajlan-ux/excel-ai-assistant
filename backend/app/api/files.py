from __future__ import annotations

import io
import logging
import mimetypes
import os
import time
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.database import get_db
from ..core.security import record_audit
from ..models.project import Workbook
from ..services.ai_orchestrator import AIOrchestrator, AIProviderError
from ..services.document_processing import (
    MAX_EXTRACTED_PDF_PAGES,
    DocumentError,
    corrected_copy,
    csv_download,
    document_segments,
    file_kind,
    prepare_upload,
    preview_file,
    pdf_page_count,
    safe_display_filename,
    validate_upload,
)
from ..services.excel_engine import ExcelError, ExcelEngine

logger = logging.getLogger(__name__)
files_router = APIRouter(prefix="/api")
_fix_previews: dict[str, tuple[int, float, bytes, str, str]] = {}
_fix_preview_lock = RLock()
_FIX_PREVIEW_TTL_SECONDS = 10 * 60
_MAX_FIX_PREVIEW_COUNT = 5


class RenameFileRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)


class DocumentAnalysisRequest(BaseModel):
    question: str = Field(default="", max_length=1000)


class Replacement(BaseModel):
    index: int = Field(ge=0)
    source: str = Field(max_length=4000)
    replacement: str = Field(min_length=1, max_length=4000)


class FixPreviewRequest(BaseModel):
    replacements: list[Replacement] = Field(min_length=1, max_length=100)


def managed_path(item: Workbook) -> Path:
    stored_path = Path(item.file_path)
    if not stored_path.is_absolute():
        stored_path = settings.storage_path / stored_path
    resolved = stored_path.resolve()
    upload_root = (settings.storage_path / "uploads").resolve()
    if settings.auth_mode == "accounts":
        if item.owner_id is None:
            raise HTTPException(status_code=409, detail="The file has no account owner.")
        upload_root = upload_root / str(item.owner_id)
    try:
        resolved.relative_to(upload_root)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="The stored file is outside managed upload storage.") from exc
    return resolved


def _file_record(db: Session, file_id: int) -> Workbook:
    query = db.query(Workbook).filter(Workbook.id == file_id)
    if settings.auth_mode == "accounts":
        owner_id = db.info.get("user_id")
        if not isinstance(owner_id, int):
            raise HTTPException(status_code=401, detail="Sign in to access this file.")
        query = query.filter(Workbook.owner_id == owner_id)
    item = query.first()
    if item is None:
        raise HTTPException(status_code=404, detail="File not found.")
    return item


def file_metadata(item: Workbook) -> dict[str, Any]:
    path = managed_path(item)
    kind = file_kind(item.filename)
    worksheets: list[str] = []
    if path.is_file() and kind in {"excel", "csv"}:
        try:
            worksheets = ExcelEngine.worksheet_names(path)
        except ExcelError:
            worksheets = []
    return {
        "id": item.id,
        "filename": item.filename,
        "file_size": item.file_size,
        "uploaded_at": item.uploaded_at,
        "file_type": kind,
        "is_spreadsheet": kind in {"excel", "csv"},
        "worksheet_names": worksheets,
        "available": path.is_file(),
    }


def safe_delete_record(db: Session, item: Workbook) -> dict[str, Any]:
    record_id = item.id
    path = managed_path(item)
    if path.exists() and not path.is_file():
        raise HTTPException(status_code=409, detail="The stored path is not a regular file.")
    quarantine: Path | None = None
    file_missing = not path.is_file()
    if path.is_file():
        quarantine = path.with_name(f".{uuid4().hex}.deleting")
        try:
            os.replace(path, quarantine)
        except OSError as exc:
            raise HTTPException(status_code=500, detail="The file could not be moved for safe deletion.") from exc

    record_audit(
        db,
        db.info.get("user_id") if isinstance(db.info.get("user_id"), int) else None,
        "file.delete",
        target=str(record_id),
    )
    db.delete(item)
    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        if quarantine and quarantine.exists():
            os.replace(quarantine, path)
        raise HTTPException(status_code=500, detail="The file record could not be deleted.") from exc

    if quarantine:
        try:
            quarantine.unlink()
        except OSError as exc:
            logger.exception("Could not remove quarantined file after deleting record %s.", record_id)
            raise HTTPException(
                status_code=500,
                detail="The file record was removed, but the stored file could not be fully cleaned up.",
            ) from exc
    return {"deleted": record_id, "file_missing": file_missing}


def _clean_fix_previews(now: float) -> None:
    expired = [token for token, value in _fix_previews.items() if value[1] <= now]
    for token in expired:
        _fix_previews.pop(token, None)


@files_router.get("/files")
def list_files(db: Session = Depends(get_db)):
    query = db.query(Workbook)
    if settings.auth_mode == "accounts":
        owner_id = db.info.get("user_id")
        if not isinstance(owner_id, int):
            raise HTTPException(status_code=401, detail="Sign in to access files.")
        query = query.filter(Workbook.owner_id == owner_id)
    items = query.order_by(Workbook.uploaded_at.desc(), Workbook.id.desc()).all()
    return [file_metadata(item) for item in items]


@files_router.post("/files/upload")
async def upload_file(file: UploadFile = File(...), db: Session = Depends(get_db)):
    owner_id = db.info.get("user_id") if settings.auth_mode == "accounts" else None
    if settings.auth_mode == "accounts" and not isinstance(owner_id, int):
        raise HTTPException(status_code=401, detail="Sign in before importing files.")
    if not file.filename:
        raise HTTPException(status_code=400, detail="Choose a file to upload.")
    try:
        display_name = safe_display_filename(file.filename)
    except DocumentError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    upload_dir = settings.storage_path / "uploads"
    if owner_id is not None:
        upload_dir = upload_dir / str(owner_id)
    upload_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(display_name).suffix
    target = upload_dir / f"{uuid4().hex}_{Path(display_name).stem[:80]}{suffix}"
    size = 0
    try:
        with target.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    raise HTTPException(status_code=413, detail="The file exceeds the configured size limit.")
                output.write(chunk)
        csv_encoding = validate_upload(target, suffix)
        prepared_path, display_name = prepare_upload(target, display_name, csv_encoding)
        worksheets = ExcelEngine.worksheet_names(prepared_path) if file_kind(display_name) in {"excel", "csv"} else []
        if not prepared_path.is_file():
            raise DocumentError("The uploaded file could not be stored.")
    except HTTPException:
        target.unlink(missing_ok=True)
        target.with_suffix(".xlsx").unlink(missing_ok=True)
        raise
    except (DocumentError, ExcelError) as exc:
        target.unlink(missing_ok=True)
        target.with_suffix(".xlsx").unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        target.unlink(missing_ok=True)
        target.with_suffix(".xlsx").unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="The uploaded file could not be written to storage.") from exc
    finally:
        await file.close()

    item = Workbook(
        owner_id=owner_id,
        filename=display_name,
        file_path=str(prepared_path.resolve()),
        file_size=prepared_path.stat().st_size,
    )
    db.add(item)
    try:
        db.commit()
        db.refresh(item)
    except Exception as exc:
        db.rollback()
        prepared_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="The uploaded file metadata could not be saved.") from exc
    record_audit(db, owner_id, "file.upload", target=str(item.id))
    db.commit()
    return {**file_metadata(item), "worksheet_names": worksheets}


@files_router.patch("/files/{file_id}")
def rename_file(file_id: int, payload: RenameFileRequest, db: Session = Depends(get_db)):
    item = _file_record(db, file_id)
    path = managed_path(item)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found in storage.")
    try:
        filename = safe_display_filename(payload.filename)
    except DocumentError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if Path(filename).suffix.lower() != Path(item.filename).suffix.lower():
        raise HTTPException(status_code=422, detail="Keep the existing file extension when renaming.")
    item.filename = filename
    db.commit()
    db.refresh(item)
    record_audit(db, db.info.get("user_id") if isinstance(db.info.get("user_id"), int) else None,
                 "file.rename", target=str(item.id))
    db.commit()
    return file_metadata(item)


@files_router.delete("/files/{file_id}")
def delete_file(file_id: int, db: Session = Depends(get_db)):
    return safe_delete_record(db, _file_record(db, file_id))


@files_router.get("/files/{file_id}/preview")
def preview_managed_file(file_id: int, db: Session = Depends(get_db)):
    item = _file_record(db, file_id)
    path = managed_path(item)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found in storage.")
    try:
        return {**file_metadata(item), **preview_file(path, item.filename)}
    except (DocumentError, ExcelError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Could not preview managed file %s.", file_id)
        raise HTTPException(status_code=400, detail="The file could not be previewed.") from exc


@files_router.get("/files/{file_id}/content")
def file_content(file_id: int, db: Session = Depends(get_db)):
    item = _file_record(db, file_id)
    if file_kind(item.filename) != "pdf":
        raise HTTPException(status_code=415, detail="Inline content is available for PDF files only.")
    path = managed_path(item)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found in storage.")
    return FileResponse(
        path,
        media_type="application/pdf",
        headers={"Content-Disposition": "inline", "X-Content-Type-Options": "nosniff"},
    )


@files_router.get("/files/{file_id}/download")
def download_file(file_id: int, db: Session = Depends(get_db)):
    item = _file_record(db, file_id)
    path = managed_path(item)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found in storage.")
    record_audit(db, db.info.get("user_id") if isinstance(db.info.get("user_id"), int) else None,
                 "file.download", target=str(item.id))
    db.commit()
    if file_kind(item.filename) == "csv":
        try:
            data = csv_download(path)
        except DocumentError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return StreamingResponse(
            io.BytesIO(data),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{Path(item.filename).name}"'},
        )
    media_type = mimetypes.guess_type(item.filename)[0] or "application/octet-stream"
    return FileResponse(path, filename=Path(item.filename).name, media_type=media_type)


@files_router.post("/files/{file_id}/analyze")
async def analyze_managed_file(
    file_id: int, payload: DocumentAnalysisRequest, db: Session = Depends(get_db),
):
    item = _file_record(db, file_id)
    kind = file_kind(item.filename)
    if kind not in {"pdf", "docx"}:
        raise HTTPException(status_code=415, detail="Use the spreadsheet AI assistant for Excel and CSV files.")
    path = managed_path(item)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found in storage.")
    try:
        segments, tables = document_segments(path, kind)
        return await AIOrchestrator.analyze_document(
            item.filename, kind, segments, tables, payload.question,
            source_truncated=kind == "pdf" and pdf_page_count(path) > MAX_EXTRACTED_PDF_PAGES,
        )
    except AIProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except DocumentError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@files_router.post("/files/{file_id}/fix-preview")
def preview_document_fixes(
    file_id: int, payload: FixPreviewRequest, db: Session = Depends(get_db),
):
    item = _file_record(db, file_id)
    kind = file_kind(item.filename)
    if kind not in {"pdf", "docx"}:
        raise HTTPException(status_code=415, detail="Use the spreadsheet AI assistant for Excel and CSV files.")
    path = managed_path(item)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found in storage.")
    if kind == "pdf" and pdf_page_count(path) > MAX_EXTRACTED_PDF_PAGES:
        raise HTTPException(
            status_code=413,
            detail=f"Corrected PDF copies are limited to {MAX_EXTRACTED_PDF_PAGES} pages to avoid an incomplete export.",
        )
    try:
        replacements = [change.model_dump() for change in payload.replacements]
        content, preview_text, changed = corrected_copy(path, kind, replacements)
    except DocumentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if len(content) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="The corrected copy exceeds the configured file-size limit.")
    if not changed:
        raise HTTPException(status_code=422, detail="Select at least one changed suggestion.")
    token = uuid4().hex
    output_name = f"{Path(item.filename).stem}_corrected{Path(item.filename).suffix}"
    now = time.monotonic()
    with _fix_preview_lock:
        _clean_fix_previews(now)
        used_bytes = sum(len(value[2]) for value in _fix_previews.values())
        if len(_fix_previews) >= _MAX_FIX_PREVIEW_COUNT or used_bytes + len(content) > settings.max_upload_bytes:
            raise HTTPException(status_code=429, detail="Temporary correction previews are full. Download one or wait for expiry.")
        _fix_previews[token] = (file_id, now + _FIX_PREVIEW_TTL_SECONDS, content, output_name, preview_text)
    return {
        "preview_token": token,
        "preview_text": preview_text,
        "changed": changed,
        "download_filename": output_name,
        "expires_in": _FIX_PREVIEW_TTL_SECONDS,
        "original_unchanged": True,
    }


@files_router.get("/files/{file_id}/fix-download/{token}")
def download_document_fixes(file_id: int, token: str, db: Session = Depends(get_db)):
    _file_record(db, file_id)
    with _fix_preview_lock:
        _clean_fix_previews(time.monotonic())
        preview = _fix_previews.get(token)
        if preview is None or preview[0] != file_id:
            raise HTTPException(status_code=404, detail="The correction preview expired or was not found.")
        _fix_previews.pop(token, None)
    _, _, content, filename, _ = preview
    media_type = "application/pdf" if filename.lower().endswith(".pdf") else (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    return StreamingResponse(
        io.BytesIO(content),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
