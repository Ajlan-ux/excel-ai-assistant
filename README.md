# Excel AI Assistant

Excel AI Assistant is a React + TypeScript + Vite frontend with a FastAPI backend. It supports local single-user operation and has a prepared invite-only, per-account deployment configuration for Render and Vercel. No cloud resources have been created or deployed.

## Features

- Import and manage `.xlsx`, `.xls`, `.csv`, `.pdf`, and `.docx` files.
- Preview documents and spreadsheets; edit Excel cells and worksheets.
- Clean spreadsheet data, use formulas, generate data-backed charts and summaries, compare workbooks, and export reports.
- Ask the configured AI provider to analyze workbook or document content. Sharing workbook/document context is opt-in. AI is disabled by default in the Render Blueprint.
- Review document corrections and download a separate corrected copy; source files are not silently overwritten.
- In account mode, each user has isolated workbooks, files, projects, and reports. Admins can invite, disable, and reset accounts.

## Run locally on Windows

Use Python 3.12 (3.11+ supported) and Node.js 20 LTS or newer. From PowerShell:

```powershell
cd D:\system\Excel-AI-Assistant
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

`requirements.lock` is the hash-verified Linux/Python 3.12 deployment lock used by Render and CI; use the source requirements file for local Windows setup.

Set `APP_PASSWORD` in `.env` to a unique password of at least 16 characters. Keep `.env` private. Then start the backend from the project root:

```powershell
python -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

In another PowerShell window:

```powershell
cd D:\system\Excel-AI-Assistant\frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`. The local frontend uses the loopback API by default. FastAPI health is available at `http://127.0.0.1:8000/health`; API docs are at `/docs`.

The local application is single-user. Its SQLite database and uploaded files are local to the project. Application startup runs the additive Alembic migration; back up the database and `storage` before upgrading.

## Guides

- [User guide](documentation/user-guide.md)
- [Installation guide](installation-guide.md)
- [Private deployment guide](documentation/deployment-guide.md)
- [Troubleshooting](documentation/troubleshooting.md)
- [Release notes and limitations](documentation/release-notes.md)

## AI configuration and privacy

For local persistent AI setup, configure `OPENAI_API_KEY` in the root `.env` and restart FastAPI. A key entered through Settings remains in backend memory only until restart. The UI never reads the full saved key. In the Render deployment configuration, AI is disabled until an administrator configures the backend environment.

When context sharing is enabled, bounded spreadsheet data or extracted PDF/DOCX text may be sent to the configured external provider for the requested task. Use only non-confidential files unless sharing is authorized. Scanned PDF OCR is not included. PDF corrections reflow text and may not preserve original page layout or images; DOCX formatting can change. Originals remain unchanged.

## Desktop status

The Tauri 2 shell is configured, and the desktop frontend build points to the local FastAPI service. FastAPI/Python are not bundled or started automatically. A Windows MSI has not been built or verified. See the [installation guide](installation-guide.md).

## Checks

From the project root:

```powershell
python -m pytest -q
python -m pip check
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend audit
```

Automated tests use temporary database and storage paths. GitHub Actions CI is configured but cannot be run until the reviewed source is in a repository.

## Deployment status

The repository is not currently initialized as Git, and no GitHub repository, Vercel project, Render service, cloud database, or production URL has been created. Do not treat this project as publicly deployed or production-ready. Follow the [deployment guide](documentation/deployment-guide.md), review staged files, and create a private repository only after approving publication.
