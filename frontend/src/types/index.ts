export type Workbook = {
  id: number;
  filename: string;
  file_size: number;
  uploaded_at: string;
  worksheet_names: string[];
};

export type ManagedFile = Workbook & {
  file_type: "excel" | "csv" | "pdf" | "docx" | "unknown";
  is_spreadsheet: boolean;
  available: boolean;
};

export type Project = {
  id: number;
  name: string;
  description: string | null;
  updated_at: string;
  workbook_count: number;
};

export type SheetData = {
  workbook_id: number;
  sheet_name: string;
  columns: string[];
  rows: Record<string, unknown>[];
  row_count: number;
  column_count: number;
};
