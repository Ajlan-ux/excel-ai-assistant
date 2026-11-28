# User Guide

Excel AI Assistant supports a local single-user workspace and an invite-only account mode intended for a configured cloud deployment. Local mode uses FastAPI on `127.0.0.1:8000` and `APP_PASSWORD`. In account mode, sign in with the email and password supplied by an administrator. The Tauri shell uses the same frontend and still requires the separate backend.

## Start the application

Follow the [installation guide](../installation-guide.md) to create the Python environment, install dependencies, and start FastAPI and Vite. Open `http://127.0.0.1:5173`. If the backend is unavailable or the production API URL is missing, the page displays an error.

## Upload and open a workbook

1. Sign in with the local application password, or with the account details provided by your administrator. New/reset accounts must change their temporary password before using the application.
2. Choose **Import file** in the top bar, **File Management**, or **AI Assistant**.
3. Select `.xlsx`, `.xls`, `.csv`, `.pdf`, or `.docx`. The default upload limit is 50 MiB.
4. Excel workbooks open in the spreadsheet grid. CSV files are converted to an editable workbook internally; downloading them reconstructs a CSV from the current sheet. PDF and DOCX files use document previews rather than the spreadsheet grid.
5. **My Workbooks** lists spreadsheets. **Recent Files** records files opened in the current browser on this computer; it does not invent activity.

The Projects section currently displays existing project records only; there is no project-creation workflow in the UI.

## File Management

Open **File Management** to see imported files and their actual upload dates and sizes. Search by filename, sort by name/date/type, and use the row actions to preview/open, download, rename, or delete a file. Renaming changes the library and download filename; the internal UUID-based storage path remains private. Delete requires confirmation and removes only that file and its database record. Missing or out-of-scope stored paths are reported rather than deleted.

PDF previews show the original PDF and extracted text. Preview and AI extraction are bounded to the first 40 pages (uploads allow up to 500 pages); corrected PDF copies are limited to 40 pages. Table extraction is best-effort from aligned text; scanned PDFs have no selectable text and OCR is not included. DOCX previews show extracted paragraphs and tables.

## Switch worksheets and edit cells

- Use the worksheet tabs above the grid to switch sheets.
- Select a cell to show its address and value/formula in the formula bar. Enter a value or a supported formula beginning with `=`, then press Enter or choose **Apply value**/**Apply formula**.
- Use the grid toolbar for undo/redo, search, formatting, number formats, borders, and row/column sizing. Row and column controls are disabled when there is no selection.
- Use **Row**, **Column**, **Delete selected rows/column**, and the sheet actions to make structural edits.
- Choose **Save** to write edits to the workbook. Use **Export** to download an export copy.

Review structural changes before saving. Keep a backup of important workbooks before destructive edits.

## Clean data

Open **Data Cleaning** with a workbook selected. The tools include duplicate removal, empty rows/columns, missing-value handling, standardization, and inspection.

1. Choose the cleaning operation and (for missing values) a strategy.
2. Review the before/after counts and examples in the preview.
3. Choose **Cancel** or confirm **Apply changes**. If the current sheet has unsaved edits, the application saves them before applying the cleaning operation.

Cleaning changes the workbook; keep a copy if the original must remain unchanged.

## Formula assistant

Choose **Formula** or open the Formula Assistant. Describe the calculation, review the suggested formula and validation result, choose a target cell, and apply only after checking the preview. The assistant can produce local suggestions; when a provider is configured and context sharing is enabled, it may refine suggestions using worksheet structure. You can also enter supported formulas directly in the spreadsheet formula bar.

## AI assistant

Open **AI Assistant** and import or select a file before asking AI to work on it. Excel/CSV files open in the spreadsheet workspace and use the existing workbook chat. PDF/DOCX files show extracted content, local extraction findings, and (when enabled) provider-backed summaries and review suggestions.

Choose **Review individually** to select suggestions or **Select all for automatic fix** to prepare all eligible text changes. Numeric-value changes are rejected. **Preview selected changes** creates a temporary separate copy; the original is never overwritten. Confirm by downloading the corrected copy. PDF output is text-first and reflowed; it does not preserve original page layout or images. DOCX paragraph styles are retained where possible, but detailed inline formatting can change. Temporary correction previews expire after 10 minutes or a backend restart.

AI actions that modify a workbook display a confirmation preview. Confirm only after reviewing the operation; supported actions create a recovery snapshot that can be undone from the conversation.

### Privacy and provider data

Context sharing is off by default. If enabled in Settings, bounded spreadsheet context or up to 12,000 characters extracted from PDF/DOCX files may be sent to the configured provider. User prompts and conversation history needed for a provider-backed response are also sent. With sharing off, document contents remain local and only basic extraction checks are available. Do not send confidential records without authorization; test first with non-confidential files.

API keys entered in Settings are kept in backend memory until the backend restarts. Keys from `.env` persist across restarts but must be protected and never committed. The UI does not display a saved key.

## Charts and analytics

Open **Charts & Analytics**. Choose a chart type, category column, and numeric value column, then select **Generate chart**. Charts use the active worksheet’s actual data. **Analyze columns** shows summary statistics; grouping supports sum, average, count, minimum, and maximum. A worksheet needs a numeric column for value-based charts.

## Compare workbooks

Open **Compare Workbooks** and choose two local Excel files. Enter the worksheet names and, optionally, comma-separated key columns, then run the comparison. Comparison files are uploaded to the local backend for processing; use authorized files only.

## Generate reports

Select a workbook, open **Reports**, then choose **Generate PDF** or **Generate Excel report**. Generated reports are listed in the page and downloaded when selected. The backend stores report files under `storage\reports`.

## Settings and themes

Open **Settings** to change light/dark mode or review AI provider and context-sharing settings. Only a local single-user operator or account administrator can change the shared AI provider settings. In account mode, admins can create invite-only accounts, disable/enable accounts, or issue a temporary password reset under **Account management**. Temporary passwords are shown once; transfer them through a secure channel. Disabled accounts lose access, but their workbooks and files are retained.

The local access password is managed in `.env`, not in the settings dialog. Use **Test connection** before relying on provider-backed features. Non-AI file and workbook operations do not require provider credentials.

## Backups and safe use

The database and workbook files are local by default. Back up `excel_ai.db` and the complete `storage` directory together, with FastAPI stopped. Protect `.env` separately. Restore the database and storage directory from the same backup. In cloud account mode, back up PostgreSQL and the persistent disk together; the database contains ownership metadata and the disk contains uploaded file bytes. See [Troubleshooting and Recovery](troubleshooting.md#database-errors-and-recovery) and the [deployment guide](deployment-guide.md).

Use non-confidential files during initial testing. If account mode is deployed, upload only records you are authorized to store, and enable external AI context sharing only when approved. The deployment is invite-only but does not yet include MFA, email verification, self-service password reset, audit logging, or distributed rate limiting.
