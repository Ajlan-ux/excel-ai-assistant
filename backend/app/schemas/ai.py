from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChatTurn(StrictModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class AIChatRequest(StrictModel):
    workbook_id: int | None = None
    workbook_name: str | None = Field(default=None, max_length=255)
    sheet_name: str | None = Field(default=None, max_length=100)
    message: str = Field(min_length=1, max_length=2000)
    selected_rows: list[int] = Field(default_factory=list, max_length=100)
    selected_columns: list[str] = Field(default_factory=list, max_length=30)
    history: list[ChatTurn] = Field(default_factory=list, max_length=12)


class FormulaRequest(StrictModel):
    description: str = Field(min_length=1, max_length=1000)
    workbook_id: int | None = None
    sheet_name: str | None = Field(default=None, max_length=100)
    selected_cell: str | None = Field(default=None, pattern=r"^[A-Za-z]{1,3}[1-9][0-9]*$")


class WorkbookAIRequest(StrictModel):
    workbook_id: int
    sheet_name: str = Field(min_length=1, max_length=100)
    selected_rows: list[int] = Field(default_factory=list, max_length=100)
    selected_columns: list[str] = Field(default_factory=list, max_length=30)


class ChartRecommendationRequest(WorkbookAIRequest):
    question: str = Field(min_length=1, max_length=1000)


class AIAction(StrictModel):
    kind: Literal[
        "remove_duplicates", "remove_empty_columns", "sort_by",
        "calculate_total", "find_missing", "fill_missing", "create_chart",
    ]
    column: str | None = Field(default=None, max_length=255)
    columns: list[str] | None = Field(default=None, max_length=30)
    ascending: bool = True
    missing_strategy: Literal["drop_rows", "fill", "ffill", "bfill", "mean", "median", "mode", "zero"] = "drop_rows"
    fill_value: str | float | int | None = None
    x_axis: str | None = Field(default=None, max_length=255)
    y_axis: str | None = Field(default=None, max_length=255)
    chart_type: Literal["bar", "line", "pie", "area", "donut"] = "bar"

    @field_validator("fill_value")
    @classmethod
    def check_fill_value(cls, value):
        if isinstance(value, str) and (len(value) > 100 or value.startswith("=")):
            raise ValueError("Fill values must be short literal values, not formulas.")
        return value


class ExecuteActionRequest(StrictModel):
    workbook_id: int
    sheet_name: str = Field(min_length=1, max_length=100)
    action: AIAction
    confirmed: bool = False


class UndoActionRequest(StrictModel):
    workbook_id: int
    recovery_token: str = Field(min_length=32, max_length=64, pattern=r"^[a-f0-9]+$")


class AISettingsUpdate(StrictModel):
    enabled: bool = True
    provider: Literal["openai", "openai-compatible"] = "openai"
    api_base_url: str = Field(default="", max_length=500)
    model: str = Field(min_length=1, max_length=150)
    api_key: str | None = Field(default=None, max_length=512)
    clear_api_key: bool = False
    share_workbook_context: bool = False
