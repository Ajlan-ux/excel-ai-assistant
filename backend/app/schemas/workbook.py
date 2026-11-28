from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class SheetData(BaseModel):
    workbook_id: int
    sheet_name: str
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    column_count: int


class WorkbookResponse(BaseModel):
    id: int
    filename: str
    file_size: int
    uploaded_at: datetime
    worksheet_names: list[str] = []


class CellUpdate(BaseModel):
    cell: str = Field(pattern=r"^[A-Za-z]+[1-9][0-9]*$")
    value: Any


class SheetUpdate(BaseModel):
    updates: list[dict[str, Any]]
