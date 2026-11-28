import asyncio
from io import BytesIO
from pathlib import Path

import httpx
import pandas as pd
import pytest
from conftest import TestClient
from openpyxl import load_workbook
from openpyxl.styles import PatternFill

from backend.app.main import app
from backend.app.schemas.ai import AISettingsUpdate
from backend.app.services.ai_orchestrator import AIOrchestrator, AIProviderError
from backend.app.services.excel_engine import ExcelEngine


@pytest.fixture(autouse=True)
def isolated_ai_runtime(monkeypatch):
    monkeypatch.setattr(AIOrchestrator, "_runtime", {
        "enabled": True,
        "provider": "openai",
        "api_base_url": "",
        "model": "test-model",
        "api_key": "",
        "key_storage": "none",
        "share_workbook_context": False,
    })
    monkeypatch.setattr(AIOrchestrator, "_backups", {})


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def data_workbook(tmp_path: Path) -> Path:
    path = tmp_path / "sales.xlsx"
    pd.DataFrame({
        "Product": ["Widget", "Widgeet", "Widget", "Gizmo"],
        "Sales": [10, 20, 10, 100],
        "Status": ["Done", "Open", "Done", ""],
        "Unused": [None, None, None, None],
    }).to_excel(path, index=False, sheet_name="Data")
    return path


def upload_dataframe(client: TestClient, dataframe: pd.DataFrame) -> int:
    buffer = BytesIO()
    dataframe.to_excel(buffer, index=False, sheet_name="Data")
    response = client.post("/api/workbooks/upload", files={
        "file": ("ai-test.xlsx", buffer.getvalue(),
                 "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    })
    assert response.status_code == 200
    return response.json()["id"]


def configure(client: TestClient, *, share: bool = False, key: str = "test-key") -> None:
    response = client.put("/api/ai/settings", json={
        "enabled": True, "provider": "openai-compatible",
        "api_base_url": "http://localhost:9000/v1", "model": "test-model",
        "api_key": key, "share_workbook_context": share,
    })
    assert response.status_code == 200


def test_ai_settings_protect_key_and_validate_provider_url(client: TestClient):
    secret = "sensitive-test-api-key"
    configure(client, key=secret)
    status = client.get("/api/ai/settings")
    assert status.status_code == 200
    assert status.json()["api_key_configured"] is True
    assert status.json()["key_storage"] == "memory"
    assert secret not in status.text

    invalid_url = client.put("/api/ai/settings", json={
        "enabled": True, "provider": "openai-compatible", "api_base_url": "http://example.com/v1",
        "model": "test-model", "api_key": secret, "share_workbook_context": False,
    })
    assert invalid_url.status_code == 422
    assert secret not in invalid_url.text

    oversized_secret = secret + ("x" * 600)
    invalid_key = client.put("/api/ai/settings", json={
        "enabled": True, "provider": "openai", "api_base_url": "",
        "model": "test-model", "api_key": oversized_secret, "share_workbook_context": False,
    })
    assert invalid_key.status_code == 422
    assert oversized_secret not in invalid_key.text


def test_connection_success_invalid_key_and_unavailable(client: TestClient, monkeypatch):
    original_completion = AIOrchestrator._request_completion

    async def successful_completion(cls, messages, json_mode=True):
        return "pong"

    monkeypatch.setattr(AIOrchestrator, "_request_completion", classmethod(successful_completion))
    configure(client)
    assert client.post("/api/ai/test-connection").json()["ok"] is True

    async def rejected_completion(cls, messages, json_mode=True):
        raise AIProviderError("The AI provider rejected the API key. Verify the key and provider.", 401)

    monkeypatch.setattr(AIOrchestrator, "_request_completion", classmethod(rejected_completion))
    response = client.post("/api/ai/test-connection")
    assert response.status_code == 401
    assert "test-key" not in response.text

    client.put("/api/ai/settings", json={
        "enabled": False, "provider": "openai", "api_base_url": "",
        "model": "test-model", "share_workbook_context": False,
    })
    async def use_original(cls, messages, json_mode=True):
        return await original_completion(messages, json_mode)

    monkeypatch.setattr(AIOrchestrator, "_request_completion", classmethod(use_original))
    response = client.post("/api/ai/test-connection")
    assert response.status_code == 503
    assert "disabled" in response.json()["detail"].lower()


def test_openai_compatible_request_maps_invalid_key_without_leaking_secret(monkeypatch):
    AIOrchestrator.configure(AISettingsUpdate(
        enabled=True, provider="openai-compatible", api_base_url="http://localhost:9000/v1",
        model="test-model", api_key="very-secret", share_workbook_context=False,
    ))

    class UnauthorizedClient:
        def __init__(self, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def post(self, url, headers, json):
            assert url == "http://localhost:9000/v1/chat/completions"
            assert headers["Authorization"] == "Bearer very-secret"
            return httpx.Response(401, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "AsyncClient", UnauthorizedClient)

    async def invoke():
        with pytest.raises(AIProviderError, match="rejected the API key") as error:
            await AIOrchestrator._request_completion([{"role": "user", "content": "ping"}])
        assert error.value.status_code == 401
        assert "very-secret" not in str(error.value)

    asyncio.run(invoke())

    class TimeoutClient(UnauthorizedClient):
        async def post(self, url, headers, json):
            raise httpx.ReadTimeout("timeout", request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "AsyncClient", TimeoutClient)

    async def timeout():
        with pytest.raises(AIProviderError, match="timed out") as error:
            await AIOrchestrator._request_completion([{"role": "user", "content": "ping"}])
        assert error.value.status_code == 504

    asyncio.run(timeout())


def test_chat_uses_bounded_selected_workbook_context_and_exact_local_analysis(tmp_path: Path, monkeypatch):
    path = tmp_path / "large.xlsx"
    pd.DataFrame({"Item": [f"item-{index}" for index in range(65)],
                  "Sales": list(range(65))}).to_excel(path, index=False, sheet_name="Data")
    captured = []

    async def fake_json(cls, system_message, user_data):
        captured.append(user_data)
        return {"message": "The worksheet contains 65 records."}

    monkeypatch.setattr(AIOrchestrator, "_request_json", classmethod(fake_json))
    AIOrchestrator.configure(AISettingsUpdate(
        enabled=True, provider="openai", model="test-model", api_key="test-key",
        share_workbook_context=True,
    ))
    result = asyncio.run(AIOrchestrator.chat(
        path, "large.xlsx", "Data", "Summarize this worksheet",
        selected_rows=[66], selected_columns=["Sales"],
    ))
    context = captured[0]["workbook_context"]
    assert result["provider"] == "openai"
    assert context["row_count"] == 65
    assert context["workbook_name"] == "large.xlsx"
    assert context["columns"] == ["Item", "Sales"]
    assert context["selection"] == {"rows": [66], "columns": ["Sales"]}
    assert len(context["sample_rows"]) == 1
    assert context["sample_rows"][0]["Sales"] == 64


def test_external_provider_receives_no_workbook_data_without_consent(data_workbook: Path, monkeypatch):
    async def forbidden_provider(cls, system_message, user_data):
        raise AssertionError("Provider should not receive workbook data without consent")

    monkeypatch.setattr(AIOrchestrator, "_request_json", classmethod(forbidden_provider))
    AIOrchestrator.configure(AISettingsUpdate(
        enabled=True, provider="openai", model="test-model", api_key="test-key",
        share_workbook_context=False,
    ))
    result = asyncio.run(AIOrchestrator.chat(
        data_workbook, "sales.xlsx", "Data", "Calculate total sales",
    ))
    assert result["provider"] == "local"
    assert result["verified_data"]["total"] == 140
    assert result["action_preview"]["total"] == 140


def test_formula_generation_validates_provider_formula_and_target(data_workbook: Path, monkeypatch):
    async def good_formula(cls, system_message, user_data):
        return {"formula": "=SUM(B2:B5)", "explanation": "Adds the Sales values.",
                "target_cell": "E2"}

    monkeypatch.setattr(AIOrchestrator, "_request_json", classmethod(good_formula))
    AIOrchestrator.configure(AISettingsUpdate(
        enabled=True, provider="openai", model="test-model", api_key="test-key",
        share_workbook_context=True,
    ))
    result = asyncio.run(AIOrchestrator.generate_formula(
        "Calculate the total Sales", data_workbook, "Data", "E2",
    ))
    assert result["valid"] is True
    assert result["preview_result"] == 140
    assert result["target_cell"] == "E2"

    async def unsafe_formula(cls, system_message, user_data):
        return {"formula": "=__import__('os').system('whoami')",
                "explanation": "unsafe", "target_cell": "E2"}

    monkeypatch.setattr(AIOrchestrator, "_request_json", classmethod(unsafe_formula))
    unsafe = asyncio.run(AIOrchestrator.generate_formula(
        "Do something", data_workbook, "Data", "E2",
    ))
    assert unsafe["valid"] is False
    assert unsafe["error"]


def test_local_formula_generator_uses_column_and_completion_criteria(tmp_path: Path):
    status_path = tmp_path / "transactions.xlsx"
    pd.DataFrame({
        "ID": [1, 2, 3], "Status": ["Completed", "Open", "Completed"],
        "Amount": [10, 20, 30],
    }).to_excel(status_path, index=False, sheet_name="Data")
    count_formula = asyncio.run(AIOrchestrator.generate_formula(
        "Count all completed transactions", status_path, "Data",
    ))
    assert count_formula["formula"] == '=COUNTIF(B2:B4,"Completed")'
    assert count_formula["preview_result"] == 2

    column_path = tmp_path / "columns.xlsx"
    pd.DataFrame({"A": [1], "B": [2], "C": [3], "D": [40]}).to_excel(
        column_path, index=False, sheet_name="Data",
    )
    total_formula = asyncio.run(AIOrchestrator.generate_formula(
        "Calculate the total of column D", column_path, "Data",
    ))
    assert total_formula["formula"] == "=SUM(D2:D2)"
    assert total_formula["preview_result"] == 40


def test_pandas_analysis_and_chart_recommendation_use_real_columns(data_workbook: Path):
    analysis = asyncio.run(AIOrchestrator.analyze(
        data_workbook, "Data", "sales.xlsx", selected_rows=[2, 4], selected_columns=["Sales"],
    ))
    assert analysis["row_count"] == 2
    assert analysis["total_row_count"] == 4
    assert analysis["numeric"]["Sales"]["sum"] == 20
    chart = asyncio.run(AIOrchestrator.recommend_chart(
        data_workbook, "Data", "Compare sales by product", "sales.xlsx",
    ))
    assert chart["recommendation"]["x_axis"] == "Product"
    assert chart["recommendation"]["y_axis"] == "Sales"


def test_cleaning_suggestions_are_preview_only_and_detect_real_issues(data_workbook: Path):
    before = ExcelEngine.read_dataframe(data_workbook, "Data")
    result = AIOrchestrator.cleaning_suggestions(data_workbook, "Data")
    actions = [item["action"]["kind"] for item in result["suggestions"] if item["action"]]
    assert result["inspection"]["duplicate_rows"] == 1
    assert result["inspection"]["blank_cells"] >= 1
    assert "remove_duplicates" in actions
    assert ExcelEngine.read_dataframe(data_workbook, "Data").equals(before)


def test_missing_value_fill_and_row_drop_preserve_worksheet_formatting(tmp_path: Path):
    path = tmp_path / "missing.xlsx"
    pd.DataFrame({"Amount": [10, None, 30], "Status": ["Done", "", "Open"]}).to_excel(
        path, index=False, sheet_name="Data",
    )
    workbook = load_workbook(path)
    sheet = workbook["Data"]
    sheet["A3"].fill = PatternFill(fill_type="solid", fgColor="FFFF0000")
    workbook.save(path)
    workbook.close()

    filled = ExcelEngine.clean_missing(path, "Data", "median", columns=["Amount"])
    assert filled["affected_cells"] == 1
    workbook = load_workbook(path)
    sheet = workbook["Data"]
    assert sheet["A3"].value == 20
    assert sheet["A3"].fill.fgColor.rgb.endswith("FFFF0000")
    workbook.close()

    dropped = ExcelEngine.clean_missing(path, "Data", "drop_rows", columns=["Status"])
    assert dropped["affected_rows"] == 1
    assert ExcelEngine.read_sheet(path, "Data")["row_count"] == 2


def test_confirmed_actions_and_recovery(client: TestClient):
    workbook_id = upload_dataframe(client, pd.DataFrame({
        "Product": ["A", "A", "B"], "Sales": [10, 10, 20],
    }))
    try:
        sheet_url = f"/api/workbooks/{workbook_id}/sheets/Data"
        action = {"kind": "remove_duplicates"}
        denied = client.post("/api/ai/execute-action", json={
            "workbook_id": workbook_id, "sheet_name": "Data", "action": action, "confirmed": False,
        })
        assert denied.status_code == 409
        assert client.get(sheet_url).json()["row_count"] == 3

        applied = client.post("/api/ai/execute-action", json={
            "workbook_id": workbook_id, "sheet_name": "Data", "action": action, "confirmed": True,
        })
        assert applied.status_code == 200
        token = applied.json()["recovery_token"]
        assert client.get(sheet_url).json()["row_count"] == 2
        restored = client.post("/api/ai/undo-action", json={
            "workbook_id": workbook_id, "recovery_token": token,
        })
        assert restored.status_code == 200
        assert client.get(sheet_url).json()["row_count"] == 3
    finally:
        assert client.delete(f"/api/workbooks/{workbook_id}").status_code == 200


def test_sort_action_preserves_row_format_and_rejects_formula_sheets(tmp_path: Path):
    path = tmp_path / "sorted.xlsx"
    pd.DataFrame({"Date": ["2024-02-01", "2024-01-01"], "Sales": [20, 10]}).to_excel(
        path, index=False, sheet_name="Data",
    )
    workbook = load_workbook(path)
    sheet = workbook["Data"]
    sheet["B2"].fill = PatternFill(fill_type="solid", fgColor="FFFF0000")
    sheet["B3"].fill = PatternFill(fill_type="solid", fgColor="FF0000FF")
    workbook.save(path)
    workbook.close()

    result = ExcelEngine.sort_rows(path, "Data", "Date", ascending=True)
    assert result["sorted"] is True
    workbook = load_workbook(path)
    sheet = workbook["Data"]
    assert sheet["A2"].value == "2024-01-01"
    assert sheet["B2"].value == 10
    assert sheet["B2"].fill.fgColor.rgb.endswith("0000FF")
    sheet["B2"] = "=SUM(B3:B3)"
    workbook.save(path)
    workbook.close()
    with pytest.raises(ValueError, match="containing formulas"):
        ExcelEngine.sort_rows(path, "Data", "Date")


def test_chat_structured_actions_are_validated_and_chart_columns_checked(client: TestClient, monkeypatch):
    workbook_id = upload_dataframe(client, pd.DataFrame({
        "Product": ["A", "A"], "Sales": [10, 10],
    }))
    try:
        configure(client, share=True)

        async def structured_response(cls, system_message, user_data):
            return {
                "message": "There is one duplicate row.",
                "action": {"kind": "remove_duplicates"},
                "chart_recommendation": {
                    "chart_type": "bar", "x_axis": "Product", "y_axis": "Sales",
                    "reason": "Compare total sales by product.",
                },
            }

        monkeypatch.setattr(AIOrchestrator, "_request_json", classmethod(structured_response))
        response = client.post("/api/ai/chat", json={
            "workbook_id": workbook_id, "sheet_name": "Data", "message": "Remove duplicate records.",
        })
        assert response.status_code == 200
        assert response.json()["action_preview"]["duplicate_rows"] == 1
        assert response.json()["chart_recommendation"]["y_axis"] == "Sales"

        async def invalid_chart_response(cls, system_message, user_data):
            return {"chart_type": "bar", "x_axis": "Invented", "y_axis": "Sales", "reason": "bad"}

        monkeypatch.setattr(AIOrchestrator, "_request_json", classmethod(invalid_chart_response))
        chart = client.post("/api/ai/chart-recommendation", json={
            "workbook_id": workbook_id, "sheet_name": "Data", "question": "Make a chart",
        })
        assert chart.status_code == 400
    finally:
        assert client.delete(f"/api/workbooks/{workbook_id}").status_code == 200


def test_formula_and_action_schemas_reject_untrusted_extra_fields(client: TestClient):
    response = client.post("/api/ai/execute-action", json={
        "workbook_id": 1, "sheet_name": "Data",
        "action": {"kind": "remove_duplicates", "python": "__import__('os').system('whoami')"},
        "confirmed": True,
    })
    assert response.status_code == 422

    assert AIOrchestrator.validate_formula("=BAD(A1)") == (False, "Formula uses an unsupported function.")
