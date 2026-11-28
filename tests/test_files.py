import asyncio
from io import BytesIO
from pathlib import Path

from conftest import TestClient
from docx import Document
import pypdfium2 as pdfium
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.project import Workbook
from backend.app.services.ai_orchestrator import AIOrchestrator


def create_docx(content: str = "This is teh sentence with 42 records.") -> bytes:
    document = Document()
    document.add_paragraph(content)
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def create_pdf() -> bytes:
    output = BytesIO()
    document = SimpleDocTemplate(output)
    document.build([Paragraph("Quarterly report with 42 records.", getSampleStyleSheet()["BodyText"])])
    return output.getvalue()


def create_multi_page_pdf(page_count: int) -> bytes:
    output = BytesIO()
    document = SimpleDocTemplate(output)
    story = []
    for index in range(page_count):
        story.append(Paragraph(f"Page {index + 1} contains safe test content.", getSampleStyleSheet()["BodyText"]))
        if index < page_count - 1:
            story.append(PageBreak())
    document.build(story)
    return output.getvalue()


def upload(client: TestClient, filename: str, content: bytes, content_type: str):
    return client.post("/api/files/upload", files={"file": (filename, content, content_type)})


def test_csv_upload_preview_download_rename_and_safe_delete():
    client = TestClient(app)
    response = upload(client, "sales.csv", b"Name,Amount\nA,10\nB,20\n", "text/csv")
    assert response.status_code == 200
    metadata = response.json()
    assert metadata["file_type"] == "csv"
    assert metadata["is_spreadsheet"] is True
    file_id = metadata["id"]

    preview = client.get(f"/api/files/{file_id}/preview")
    assert preview.status_code == 200
    assert preview.json()["rows"][0]["Name"] == "A"
    downloaded = client.get(f"/api/files/{file_id}/download")
    assert downloaded.status_code == 200
    assert b"Name,Amount" in downloaded.content

    renamed = client.patch(f"/api/files/{file_id}", json={"filename": "renamed.csv"})
    assert renamed.status_code == 200
    assert renamed.json()["filename"] == "renamed.csv"
    assert client.patch(f"/api/files/{file_id}", json={"filename": "renamed.pdf"}).status_code == 422

    with SessionLocal() as db:
        stored_path = Path(db.get(Workbook, file_id).file_path)
    assert stored_path.is_file()
    deleted = client.delete(f"/api/files/{file_id}")
    assert deleted.status_code == 200
    assert deleted.json()["file_missing"] is False
    assert not stored_path.exists()
    assert client.get(f"/api/files/{file_id}/preview").status_code == 404


def test_pdf_and_docx_upload_previews_and_content_validation():
    client = TestClient(app)
    pdf_response = upload(client, "report.pdf", create_pdf(), "application/pdf")
    assert pdf_response.status_code == 200
    pdf_id = pdf_response.json()["id"]
    pdf_preview = client.get(f"/api/files/{pdf_id}/preview").json()
    assert pdf_preview["file_type"] == "pdf"
    assert pdf_preview["page_count"] == 1
    assert "Quarterly report" in pdf_preview["text"]
    assert client.get(f"/api/files/{pdf_id}/content").headers["content-type"] == "application/pdf"

    docx_response = upload(
        client,
        "review.docx",
        create_docx(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    assert docx_response.status_code == 200
    docx_preview = client.get(f"/api/files/{docx_response.json()['id']}/preview").json()
    assert docx_preview["file_type"] == "docx"
    assert "This is teh sentence" in docx_preview["text"]

    invalid = upload(client, "fake.pdf", b"not a pdf", "application/pdf")
    assert invalid.status_code == 400


def test_document_ai_is_privacy_gated_and_corrected_copy_keeps_original(monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(AIOrchestrator, "_runtime", {
        "enabled": True,
        "provider": "openai-compatible",
        "api_base_url": "http://localhost:9000/v1",
        "model": "test-model",
        "api_key": "",
        "key_storage": "none",
        "share_workbook_context": False,
    })
    original = "This is teh sentence with 42 records."
    uploaded = upload(
        client,
        "review.docx",
        create_docx(original),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    assert uploaded.status_code == 200
    file_id = uploaded.json()["id"]
    with SessionLocal() as db:
        original_path = Path(db.get(Workbook, file_id).file_path)

    called = {"count": 0}

    async def mocked_request_json(cls, system_message, user_data):
        called["count"] += 1
        segment = user_data["segments"][0]
        return {
            "summary": "A short document with one wording issue.",
            "issues": [{"title": "Typo", "reason": "Correct the spelling.", "segment_index": 0}],
            "suggestions": [{
                "segment_index": 0,
                "source": segment["text"],
                "replacement": "This is the sentence with 42 records.",
                "reason": "Correct the spelling typo.",
            }],
        }

    monkeypatch.setattr(AIOrchestrator, "_request_json", classmethod(mocked_request_json))
    local = client.post(f"/api/files/{file_id}/analyze", json={})
    assert local.status_code == 200
    assert local.json()["provider"] == "local"
    assert called["count"] == 0

    AIOrchestrator._runtime["share_workbook_context"] = True
    AIOrchestrator._runtime["api_key"] = "mock-key"
    analyzed = client.post(f"/api/files/{file_id}/analyze", json={})
    assert analyzed.status_code == 200
    suggestion = analyzed.json()["suggestions"][0]
    assert suggestion["replacement"] == "This is the sentence with 42 records."
    assert called["count"] == 1

    preview = client.post(f"/api/files/{file_id}/fix-preview", json={
        "replacements": [{
            "index": suggestion["index"],
            "source": suggestion["source"],
            "replacement": suggestion["replacement"],
        }],
    })
    assert preview.status_code == 200
    assert preview.json()["original_unchanged"] is True
    output = client.get(
        f"/api/files/{file_id}/fix-download/{preview.json()['preview_token']}",
    )
    assert output.status_code == 200
    corrected = Document(BytesIO(output.content))
    assert corrected.paragraphs[0].text == "This is the sentence with 42 records."
    assert original_path.is_file()
    current = client.get(f"/api/files/{file_id}/preview").json()
    assert original in current["text"]

    changed_figure = client.post(f"/api/files/{file_id}/fix-preview", json={
        "replacements": [{
            "index": suggestion["index"],
            "source": suggestion["source"],
            "replacement": "This is the sentence with 24 records.",
        }],
    })
    assert changed_figure.status_code == 422


def test_pdf_correction_download_is_a_separate_reflowed_copy(tmp_path: Path, monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(AIOrchestrator, "_runtime", {
        "enabled": True,
        "provider": "openai-compatible",
        "api_base_url": "http://localhost:9000/v1",
        "model": "test-model",
        "api_key": "mock-key",
        "key_storage": "memory",
        "share_workbook_context": True,
    })
    source_text = "Quarterly report with 42 records."
    uploaded = upload(client, "quarterly.pdf", create_pdf(), "application/pdf")
    assert uploaded.status_code == 200
    file_id = uploaded.json()["id"]
    with SessionLocal() as db:
        original_path = Path(db.get(Workbook, file_id).file_path)

    async def mocked_request_json(cls, system_message, user_data):
        segment = user_data["segments"][0]
        return {
            "summary": "A short report excerpt.",
            "issues": [],
            "suggestions": [{
                "segment_index": segment["index"],
                "source": segment["text"],
                "replacement": "Quarterly report containing 42 records.",
                "reason": "Improve sentence wording.",
            }],
        }

    monkeypatch.setattr(AIOrchestrator, "_request_json", classmethod(mocked_request_json))
    analysis = client.post(f"/api/files/{file_id}/analyze", json={})
    assert analysis.status_code == 200
    suggestion = analysis.json()["suggestions"][0]
    preview = client.post(f"/api/files/{file_id}/fix-preview", json={
        "replacements": [{
            "index": suggestion["index"],
            "source": suggestion["source"],
            "replacement": suggestion["replacement"],
        }],
    })
    assert preview.status_code == 200
    download = client.get(f"/api/files/{file_id}/fix-download/{preview.json()['preview_token']}")
    assert download.status_code == 200
    corrected_path = tmp_path / "corrected.pdf"
    corrected_path.write_bytes(download.content)
    corrected = pdfium.PdfDocument(str(corrected_path))
    try:
        text_page = corrected[0].get_textpage()
        try:
            assert "containing 42 records" in text_page.get_text_range()
        finally:
            text_page.close()
    finally:
        corrected.close()

    assert original_path.is_file()
    original = pdfium.PdfDocument(str(original_path))
    try:
        text_page = original[0].get_textpage()
        try:
            assert source_text in text_page.get_text_range()
        finally:
            text_page.close()
    finally:
        original.close()


def test_pdf_extraction_truncates_and_blocks_incomplete_corrected_copy():
    client = TestClient(app)
    uploaded = upload(client, "long-report.pdf", create_multi_page_pdf(41), "application/pdf")
    assert uploaded.status_code == 200
    file_id = uploaded.json()["id"]
    preview = client.get(f"/api/files/{file_id}/preview")
    assert preview.status_code == 200
    assert preview.json()["page_count"] == 41
    assert preview.json()["truncated"] is True
    fix_preview = client.post(f"/api/files/{file_id}/fix-preview", json={
        "replacements": [{"index": 0, "source": "not-used", "replacement": "not-used"}],
    })
    assert fix_preview.status_code == 413


def test_document_ai_context_budget_includes_table_content(monkeypatch):
    monkeypatch.setattr(AIOrchestrator, "_runtime", {
        "enabled": True,
        "provider": "openai-compatible",
        "api_base_url": "http://localhost:9000/v1",
        "model": "test-model",
        "api_key": "mock-key",
        "key_storage": "memory",
        "share_workbook_context": True,
    })
    sent = {}

    async def mocked_request_json(cls, system_message, user_data):
        sent.update(user_data)
        return {"summary": "Bounded content.", "issues": [], "suggestions": []}

    monkeypatch.setattr(AIOrchestrator, "_request_json", classmethod(mocked_request_json))
    segments = [{"index": index, "text": "a" * 1900, "location": f"Paragraph {index + 1}"} for index in range(6)]
    tables = [[["table-cell-" + "b" * 2000]]]
    result = asyncio.run(AIOrchestrator.analyze_document("review.docx", "docx", segments, tables))
    sent_text_size = sum(len(segment["text"]) for segment in sent["segments"])
    sent_table_size = sum(len(cell) for table in sent["tables"] for row in table for cell in row)
    assert sent_text_size + sent_table_size <= AIOrchestrator.MAX_DOCUMENT_CHARS
    assert result["truncated"] is True


def test_delete_refuses_paths_outside_managed_uploads(tmp_path: Path):
    client = TestClient(app)
    outside = tmp_path / "do-not-delete.txt"
    outside.write_text("test-only sentinel", encoding="utf-8")
    with SessionLocal() as db:
        item = Workbook(filename="sentinel.xlsx", file_path=str(outside), file_size=outside.stat().st_size)
        db.add(item)
        db.commit()
        db.refresh(item)
        file_id = item.id

    response = client.delete(f"/api/files/{file_id}")
    assert response.status_code == 409
    assert outside.read_text(encoding="utf-8") == "test-only sentinel"
    with SessionLocal() as db:
        record = db.get(Workbook, file_id)
        assert record is not None
        db.delete(record)
        db.commit()
