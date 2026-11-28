from pathlib import Path
from io import BytesIO

import pandas as pd
import pytest
from conftest import TestClient, UnauthenticatedTestClient

from backend.app.main import app
from backend.app.services.excel_engine import ExcelEngine, ExcelError


@pytest.fixture
def workbook(tmp_path: Path) -> Path:
    path = tmp_path / "sample.xlsx"
    pd.DataFrame({
        "Name": ["Alice", "Bob", "Alice", ""],
        "Sales": [100, 250, 100, 50],
        "Region": ["East", "West", "East", "North"],
    }).to_excel(path, index=False, sheet_name="Data")
    return path


def test_read_workbook_and_worksheet(workbook: Path):
    assert ExcelEngine.worksheet_names(workbook) == ["Data"]
    data = ExcelEngine.read_sheet(workbook, "Data")
    assert data["row_count"] == 4
    assert data["column_count"] == 3


def test_large_workbook_read_and_save_round_trip(tmp_path: Path):
    row_count = 5000
    path = tmp_path / "large.xlsx"
    pd.DataFrame({
        "ID": range(row_count),
        "Amount": [index * 1.25 for index in range(row_count)],
        "Category": [f"group-{index % 25}" for index in range(row_count)],
    }).to_excel(path, index=False, sheet_name="Data")

    data = ExcelEngine.read_sheet(path, "Data")
    assert data["row_count"] == row_count
    assert data["rows"][-1]["ID"] == row_count - 1
    assert ExcelEngine.save_sheet(path, "Data", data["rows"])["saved"] == row_count
    assert ExcelEngine.read_sheet(path, "Data")["rows"][-1]["Amount"] == (row_count - 1) * 1.25


def test_edit_save_duplicate_and_missing(workbook: Path):
    duplicates = ExcelEngine.remove_duplicates(workbook, "Data")
    assert duplicates["removed"] == 1
    result = ExcelEngine.update_cells(workbook, "Data", [{"cell": "B2", "value": 125}])
    assert result["updated"] == 1
    missing = ExcelEngine.missing_values(workbook, "Data")
    assert missing["total_missing"] == 1


def test_clean_empty_rows_and_standardize(workbook: Path):
    result = ExcelEngine.empty_rows(workbook, "Data")
    assert result["remaining_rows"] >= 0
    result = ExcelEngine.standardize(workbook, "Data")
    assert "name" in result["columns"]


def test_compare_workbooks(tmp_path: Path):
    left = tmp_path / "left.xlsx"
    right = tmp_path / "right.xlsx"
    pd.DataFrame({"ID": [1, 2], "Value": ["A", "B"]}).to_excel(left, index=False)
    pd.DataFrame({"ID": [2, 3], "Value": ["B", "C"]}).to_excel(right, index=False)
    result = ExcelEngine.compare(left, "Sheet1", right, "Sheet1", ["ID"])
    assert result["added"] == 1
    assert result["removed"] == 1


def test_formula_validation():
    from backend.app.services.ai_orchestrator import AIOrchestrator
    assert AIOrchestrator.validate_formula("=SUM(A1:A10)") == (True, None)
    assert AIOrchestrator.validate_formula("=BAD(A1)") != (True, None)


def test_report_generation(tmp_path: Path):
    from backend.app.services.report_generator import ReportGenerator
    excel = ReportGenerator.generate_excel("Test", "sample.xlsx", {"Rows": 2}, [{"A": 1}], tmp_path / "report.xlsx")
    pdf = ReportGenerator.generate_pdf("Test", "sample.xlsx", {"Rows": 2}, [{"A": 1}], tmp_path / "report.pdf")
    assert excel.is_file()
    assert pdf.is_file()


def test_invalid_file_handling(tmp_path: Path):
    invalid = tmp_path / "bad.txt"
    invalid.write_text("not an excel file")
    with pytest.raises(ExcelError):
        ExcelEngine.validate_path(invalid)


def test_worksheet_management_and_data_structure_edits(workbook: Path):
    assert ExcelEngine.create_sheet(workbook, "Archive")["sheet_name"] == "Archive"
    assert ExcelEngine.rename_sheet(workbook, "Archive", "History")["sheet_name"] == "History"
    ExcelEngine.delete_rows(workbook, "Data", [3])
    assert ExcelEngine.read_sheet(workbook, "Data")["row_count"] == 3
    ExcelEngine.delete_column(workbook, "Data", "Region")
    assert "Region" not in ExcelEngine.read_sheet(workbook, "Data")["columns"]
    assert ExcelEngine.delete_sheet(workbook, "History")["deleted"] == "History"


def test_safe_formula_calculation_and_excel_formula_persistence(workbook: Path):
    from backend.app.services.formula_engine import FormulaEngine

    results = {
        "sum": FormulaEngine.evaluate("=SUM(B2:B5)", __import__("openpyxl").load_workbook(workbook)["Data"]),
        "if": FormulaEngine.evaluate("=IF(B2>50,B2*2,0)", __import__("openpyxl").load_workbook(workbook)["Data"]),
        "countif": FormulaEngine.evaluate('=COUNTIF(A2:A5,"Alice")', __import__("openpyxl").load_workbook(workbook)["Data"]),
        "sumif": FormulaEngine.evaluate('=SUMIF(A2:A5,"Alice",B2:B5)', __import__("openpyxl").load_workbook(workbook)["Data"]),
        "iferror": FormulaEngine.evaluate("=IFERROR(1/0,77)", __import__("openpyxl").load_workbook(workbook)["Data"]),
        "lookup": FormulaEngine.evaluate('=VLOOKUP("Bob",A2:B5,2,FALSE)', __import__("openpyxl").load_workbook(workbook)["Data"]),
        "xlookup": FormulaEngine.evaluate('=XLOOKUP("Bob",A2:A5,B2:B5,"missing")', __import__("openpyxl").load_workbook(workbook)["Data"]),
    }
    assert results == {"sum": 500, "if": 200, "countif": 2, "sumif": 200,
                       "iferror": 77, "lookup": 250, "xlookup": 250}
    sheet = __import__("openpyxl").load_workbook(workbook)["Data"]
    assert FormulaEngine.evaluate("=AVERAGE(B2:B5)", sheet) == 125
    assert FormulaEngine.evaluate("=COUNT(B2:B5)", sheet) == 4
    assert FormulaEngine.evaluate("=COUNTA(A2:A5)", sheet) == 3
    assert FormulaEngine.evaluate("=MAX(B2:B5)", sheet) == 250
    assert FormulaEngine.evaluate("=MIN(B2:B5)", sheet) == 50
    assert FormulaEngine.evaluate('=CONCAT(A2," ",A3)', sheet) == "Alice Bob"
    applied = ExcelEngine.apply_formula(workbook, "Data", "D2", "=SUM(B2:B5)")
    assert applied["result"] == 500
    assert __import__("openpyxl").load_workbook(workbook, data_only=False)["Data"]["D2"].value == "=SUM(B2:B5)"
    assert ExcelEngine.apply_formula(workbook, "Data", "C3", "=D2*2")["result"] == 1000
    assert ExcelEngine.read_sheet(workbook, "Data")["rows"][1]["Region"] == 1000


def test_formula_rejects_unsupported_python_expression(workbook: Path):
    from backend.app.services.formula_engine import FormulaEngine

    sheet = __import__("openpyxl").load_workbook(workbook)["Data"]
    with pytest.raises(ExcelError):
        FormulaEngine.evaluate("=__import__('os').system('whoami')", sheet)


def test_formatting_dimension_and_save_preserve_cell_style(workbook: Path):
    from openpyxl import load_workbook

    ExcelEngine.format_cells(workbook, "Data", "A1:B1", {
        "bold": True, "italic": True, "font_size": 14, "font_color": "#FFFFFF",
        "background_color": "#1F6F43", "alignment": "center", "border": "thin",
    })
    ExcelEngine.set_dimension(workbook, "Data", "C", 25)
    ExcelEngine.save_sheet(workbook, "Data", ExcelEngine.read_sheet(workbook, "Data")["rows"])
    sheet = load_workbook(workbook)["Data"]
    assert sheet["A1"].font.bold is True
    assert sheet["B1"].fill.fgColor.rgb.endswith("1F6F43")
    assert sheet.column_dimensions["C"].width == 25


def test_advanced_cleaning_inspection_and_group_summary(tmp_path: Path):
    path = tmp_path / "clean.xlsx"
    pd.DataFrame({
        "Group": ["A", "A", "B", "B", "B"],
        "Amount": [10, 10, None, None, "invalid"],
        "Unused": [None, None, None, None, None],
        "When": ["2024-01-01", "01/02/2024", "bad-date", "bad-date", None],
    }).to_excel(path, index=False, sheet_name="Data")
    report = ExcelEngine.inspect_data(path, "Data")
    assert report["duplicate_rows"] == 1
    assert "Unused" in report["empty_columns"]
    assert "When" in report["inconsistent_dates"]
    assert "Amount" in report["invalid_values"]
    grouped = ExcelEngine.group_data(path, "Data", "Group", "Amount", "sum")
    assert grouped["data"][0]["value"] == 20
    with pytest.raises(ExcelError, match="Grouping and analysis columns must be different"):
        ExcelEngine.group_data(path, "Data", "Group", "Group", "count")
    cleaned = ExcelEngine.clean_missing(path, "Data", "zero", columns=["Amount"])
    assert cleaned["strategy"] == "zero"
    assert ExcelEngine.remove_empty_columns(path, "Data")["removed"] == ["Unused"]


def test_api_health_and_upload():
    client = TestClient(app)
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_api_requires_local_password_token():
    client = UnauthenticatedTestClient(app)
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/workbooks").status_code == 401
    assert client.post("/api/auth/login", json={"password": "wrong-password"}).status_code == 401
    login = client.post("/api/auth/login", json={"password": "test-only-password-not-for-use"})
    assert login.status_code == 200
    authorized = client.get("/api/workbooks", headers={
        "Authorization": f"Bearer {login.json()['access_token']}",
    })
    assert authorized.status_code == 200


def test_protected_api_fails_closed_without_app_password(monkeypatch):
    from backend.app.core.config import settings

    client = UnauthenticatedTestClient(app)
    monkeypatch.setattr(settings, "app_password", "")
    assert client.get("/api/auth/status").json()["configured"] is False
    response = client.get("/api/workbooks")
    assert response.status_code == 503


def test_api_rejects_non_loopback_clients():
    client = UnauthenticatedTestClient(app, client=("192.0.2.10", 50000))
    response = client.get("/api/health")
    assert response.status_code == 403


def test_tauri_webview_origin_is_allowed_by_cors():
    client = TestClient(app)
    response = client.options("/api/health", headers={
        "Origin": "http://tauri.localhost",
        "Access-Control-Request-Method": "GET",
    })
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://tauri.localhost"


def test_api_cleaning_analytics_comparison_and_reports():
    client = TestClient(app)
    sample = BytesIO()
    with pd.ExcelWriter(sample, engine="openpyxl") as writer:
        pd.DataFrame({
            "Group": [" A ", " A ", None, "B"],
            "Amount": [10, 10, None, None],
            "Text": [" x ", " x ", None, " z "],
            "Unused": [None, None, None, None],
        }).to_excel(writer, index=False, sheet_name="Data")
        pd.DataFrame({"Code": [1, 2], "Label": ["First", "Second"]}).to_excel(
            writer, index=False, sheet_name="Lookup",
        )
    sample.seek(0)
    uploaded = client.post("/api/workbooks/upload", files={
        "file": ("integration.xlsx", sample.getvalue(),
                 "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    })
    assert uploaded.status_code == 200
    workbook_id = uploaded.json()["id"]
    try:
        workbook = client.get(f"/api/workbooks/{workbook_id}")
        assert workbook.status_code == 200
        assert workbook.json()["worksheet_names"] == ["Data", "Lookup"]
        lookup = client.get(f"/api/workbooks/{workbook_id}/sheets/Lookup")
        assert lookup.status_code == 200
        assert lookup.json()["row_count"] == 2
        from backend.app.core.database import engine
        engine.dispose()
        assert client.get(f"/api/workbooks/{workbook_id}").status_code == 200
        assert client.get(f"/api/workbooks/{workbook_id}/sheets/Missing").status_code == 404

        payload = {"workbook_id": workbook_id, "sheet_name": "Data"}
        inspection = client.post("/api/clean/inspect", json=payload)
        assert inspection.status_code == 200
        assert inspection.json()["duplicate_rows"] == 1

        summary = client.post("/api/analytics/summary", json=payload)
        assert summary.status_code == 200
        assert summary.json()["row_count"] == 4
        grouped = client.post("/api/analytics/group", json={
            **payload, "group_by": "Group", "value_column": "Amount", "operation": "sum",
        })
        assert grouped.status_code == 200
        assert next(row["value"] for row in grouped.json()["data"] if row["group"] == " A ") == 20
        invalid_group = client.post("/api/analytics/group", json={
            **payload, "group_by": "Group", "value_column": "Group", "operation": "count",
        })
        assert invalid_group.status_code == 400
        assert invalid_group.json()["detail"] == "Grouping and analysis columns must be different."
        chart = client.post("/api/analytics/chart-data", json={
            **payload, "x_axis": "Group", "y_axis": "Amount",
        })
        assert chart.status_code == 200
        assert chart.json()["data"]

        duplicates = client.post("/api/clean/duplicates", json=payload)
        assert duplicates.status_code == 200
        assert duplicates.json()["removed"] == 1
        empty_rows = client.post("/api/clean/empty-rows", json=payload)
        assert empty_rows.status_code == 200
        assert empty_rows.json()["removed"] == 1
        missing = client.post("/api/clean/missing-values", json={
            **payload, "strategy": "zero", "fill_value": 0, "columns": ["Amount"],
        })
        assert missing.status_code == 200
        empty_columns = client.post("/api/clean/empty-columns", json=payload)
        assert empty_columns.status_code == 200
        assert "Unused" in empty_columns.json()["removed"]
        standardized = client.post("/api/clean/standardize", json={
            **payload, "operations": ["trim", "column_names"],
        })
        assert standardized.status_code == 200
        cleaned_sheet = client.get(f"/api/workbooks/{workbook_id}/sheets/Data")
        assert cleaned_sheet.status_code == 200
        assert "group" in cleaned_sheet.json()["columns"]
        assert cleaned_sheet.json()["rows"][0]["text"] == "x"

        report = client.post("/api/reports/generate", json={
            "workbook_id": workbook_id, "sheet_name": "Data", "report_type": "pdf",
        })
        assert report.status_code == 200
        download = client.get(report.json()["download_url"])
        assert download.status_code == 200
        assert download.content.startswith(b"%PDF")
        assert any(item["filename"] == report.json()["filename"]
                   for item in client.get("/api/reports").json())
        excel_report = client.post("/api/reports/generate", json={
            "workbook_id": workbook_id, "sheet_name": "Data", "report_type": "excel",
        })
        assert excel_report.status_code == 200
        excel_download = client.get(excel_report.json()["download_url"])
        assert excel_download.status_code == 200
        from openpyxl import load_workbook
        report_workbook = load_workbook(BytesIO(excel_download.content), read_only=True)
        assert report_workbook.active.max_row > 0
        report_workbook.close()

        left = BytesIO()
        right = BytesIO()
        pd.DataFrame({"ID": [1, 2], "Value": ["A", "B"]}).to_excel(
            left, index=False, sheet_name="Data",
        )
        pd.DataFrame({"ID": [2, 3], "Value": ["B", "C"]}).to_excel(
            right, index=False, sheet_name="Data",
        )
        compared = client.post(
            "/api/compare?left_sheet=Data&right_sheet=Data&key_columns=ID",
            files={
                "left": ("left.xlsx", left.getvalue(),
                         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                "right": ("right.xlsx", right.getvalue(),
                          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            },
        )
        assert compared.status_code == 200
        assert compared.json()["added"] == 1
        assert compared.json()["removed"] == 1
    finally:
        assert client.delete(f"/api/workbooks/{workbook_id}").status_code == 200


def test_api_missing_workbook_record_and_file_returns_not_found():
    from backend.app.core.config import settings

    client = TestClient(app)
    invalid_upload = client.post("/api/workbooks/upload", files={
        "file": ("not-a-workbook.txt", b"not an Excel workbook", "text/plain"),
    })
    assert invalid_upload.status_code == 400
    assert client.get("/api/workbooks/999999").status_code == 404
    sample = BytesIO()
    pd.DataFrame({"Value": [1]}).to_excel(sample, index=False, sheet_name="Data")
    sample.seek(0)
    upload_dir = settings.storage_path / "uploads"
    previous_files = set(upload_dir.glob("*"))
    uploaded = client.post("/api/workbooks/upload", files={
        "file": ("missing-file-test.xlsx", sample.getvalue(),
                 "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    })
    assert uploaded.status_code == 200
    workbook_id = uploaded.json()["id"]
    stored_files = set(upload_dir.glob("*")) - previous_files
    assert len(stored_files) == 1
    stored_file = stored_files.pop()
    try:
        stored_file.unlink()
        assert client.get(f"/api/workbooks/{workbook_id}").status_code == 404
        assert client.get(f"/api/workbooks/{workbook_id}/sheets").status_code == 404
        assert client.get(f"/api/workbooks/{workbook_id}/sheets/Data").status_code == 404
    finally:
        assert client.delete(f"/api/workbooks/{workbook_id}").status_code == 200


def test_export_path_and_download_name_ignore_unsafe_display_filename():
    from backend.app.core.config import settings
    from backend.app.core.database import SessionLocal
    from backend.app.models.project import Workbook

    client = TestClient(app)
    sample = BytesIO()
    pd.DataFrame({"Value": [1]}).to_excel(sample, index=False, sheet_name="Data")
    sample.seek(0)
    uploaded = client.post("/api/workbooks/upload", files={
        "file": ("safe.xlsx", sample.getvalue(),
                 "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    })
    assert uploaded.status_code == 200
    workbook_id = uploaded.json()["id"]
    db = SessionLocal()
    try:
        item = db.get(Workbook, workbook_id)
        assert item is not None
        item.filename = r"..\..\outside.xlsx"
        db.commit()
    finally:
        db.close()
    try:
        exported = client.get(f"/api/workbooks/{workbook_id}/export")
        assert exported.status_code == 200
        disposition = exported.headers["content-disposition"]
        assert "outside.xlsx" in disposition
        assert ".." not in disposition
        export_dir = settings.storage_path / "exports"
        assert all(path.resolve().parent == export_dir.resolve() for path in export_dir.iterdir())
    finally:
        assert client.delete(f"/api/workbooks/{workbook_id}").status_code == 200


def test_api_workbook_management_formula_format_save_and_export():
    client = TestClient(app)
    sample = BytesIO()
    pd.DataFrame({"Name": ["A", "B"], "Sales": [100, 250], "Region": ["East", "West"]}).to_excel(
        sample, index=False, sheet_name="Data"
    )
    sample.seek(0)
    uploaded = client.post("/api/workbooks/upload", files={
        "file": ("stage2.xlsx", sample.getvalue(),
                 "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    })
    assert uploaded.status_code == 200
    workbook_id = uploaded.json()["id"]
    try:
        sheet_url = f"/api/workbooks/{workbook_id}/sheets/Data"
        formula = client.post(f"{sheet_url}/formulas", json={"cell": "C2", "formula": "=SUM(B2:B3)"})
        assert formula.status_code == 200
        assert formula.json()["result"] == 350
        assert client.get(sheet_url).json()["rows"][0]["Region"] == 350

        assert client.post(f"{sheet_url}/format", json={
            "range": "A2", "formatting": {"bold": True, "background_color": "#1F6F43"}
        }).status_code == 200
        assert client.post(f"/api/workbooks/{workbook_id}/sheets/Data/dimension",
                           json={"type": "column", "index": "A", "size": 20}).status_code == 200

        created = client.post(f"/api/workbooks/{workbook_id}/sheets", json={"sheet_name": "Scratch"})
        assert created.status_code == 200
        renamed = client.patch(f"/api/workbooks/{workbook_id}/sheets/Scratch", json={"new_name": "History"})
        assert renamed.status_code == 200
        assert client.delete(f"/api/workbooks/{workbook_id}/sheets/History").status_code == 200

        sheet_data = client.get(sheet_url).json()
        assert client.post(f"/api/workbooks/{workbook_id}/save?sheet_name=Data",
                           json=sheet_data["rows"]).status_code == 200
        assert client.post(f"/api/workbooks/{workbook_id}/sheets/Data/rows",
                           json={"rows": [3]}).json()["deleted"] == 1
        exported = client.get(f"/api/workbooks/{workbook_id}/export")
        assert exported.status_code == 200
        from openpyxl import load_workbook
        exported_workbook = load_workbook(BytesIO(exported.content), data_only=False)
        assert exported_workbook["Data"]["C2"].value == "=SUM(B2:B3)"
        exported_workbook.close()
    finally:
        client.delete(f"/api/workbooks/{workbook_id}")
