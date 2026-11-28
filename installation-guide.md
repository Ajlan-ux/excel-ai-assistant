# Installation Guide

This guide covers local Windows development and the prepared cloud deployment. The cloud deployment has not been created or tested against real Vercel/Render URLs. Keep the existing `.env`, database, and storage unchanged unless you have a verified backup.

## Required software

| Software | Version / purpose |
|---|---|
| Windows | Windows 10/11 for local instructions and the Tauri target. |
| Python | 3.12 recommended; 3.11+ for the FastAPI backend. |
| Node.js/npm | Node.js 20 LTS or newer. |
| PostgreSQL | Render-managed PostgreSQL for cloud deployment; SQLite remains the local default. |
| Rust and Cargo | Stable Rust for building Tauri. |
| MSVC C++ Build Tools and Windows SDK | Required for Tauri Windows builds. |
| WebView2 Runtime | Required to run the Tauri desktop application. |
| WiX Toolset | Required by the configured Windows MSI target. |

Install Python from [python.org](https://www.python.org/downloads/windows/) or with `winget install Python.Python.3.12`; verify with `py --version`. Install Node.js LTS from [nodejs.org](https://nodejs.org/en/download/) or `winget install OpenJS.NodeJS.LTS`; verify with `node --version` and `npm --version`. For desktop prerequisites, install Rust through [rustup.rs](https://rustup.rs/), Visual Studio Build Tools with **Desktop development with C++** and a Windows SDK, WebView2, and WiX. Reopen PowerShell after installers and check `rustc --version` and `cargo --version`.

The previously inspected machine had Node 26.13.1/npm 11.20.0, Python 3.15.2, and Tauri CLI 2.12.6, but Rust/Cargo and MSVC were unavailable. Recheck installed versions before a desktop build.

## Local web setup

From PowerShell at the project root:

```powershell
cd D:\system\Excel-AI-Assistant
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip check
if (!(Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

`requirements.lock` is the hash-verified Linux/Python 3.12 deployment lock used by Render and CI; local Windows setup uses `requirements.txt`.

Preserve an existing `.env`; do not replace it. In local single-user mode, set `APP_PASSWORD` to a unique password of at least 16 characters. Keep `.env` private. Do not copy real credentials into an example file or chat.

Start FastAPI from the project root:

```powershell
python -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

The backend runs Alembic migrations on startup by default (`AUTO_MIGRATE=true`). The account migration adds tables/owner columns without deleting existing local records. Back up `excel_ai.db` and the complete `storage` directory before upgrading. Health: `http://127.0.0.1:8000/health`. API docs: `http://127.0.0.1:8000/docs`.

In another PowerShell window:

```powershell
cd D:\system\Excel-AI-Assistant\frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`. Vite development mode uses `http://127.0.0.1:8000` by default. If you change ports, update the Uvicorn command and `CORS_ORIGINS`.

## Optional local account mode

Local development defaults to the existing single-user `APP_PASSWORD` gate. To test invite-only accounts against a separate, backed-up development database, set in `.env`:

```dotenv
AUTH_MODE=accounts
JWT_SECRET_KEY=<at-least-32-random-characters>
ALLOW_REMOTE_CLIENTS=false
AUTO_MIGRATE=true
```

Keep the service bound to `127.0.0.1`. Run `python -m alembic upgrade head`, then bootstrap the first admin:

```powershell
python -m backend.app.cli create-admin --email your-admin@example.com
```

The CLI asks for the password without echoing it. Do not switch an existing local database with legacy workbooks to account mode unless you have planned how to assign each record an owner; old records have no owner and are deliberately inaccessible in account mode. Return to local single-user mode with `AUTH_MODE=single`.

## Environment variables

Backend settings are read from the project-root `.env` or the process environment. `.env.example` contains safe sample/default values and blank secret fields.

| Variable | Local default | Purpose |
|---|---|---|
| `APP_NAME` | `Excel AI Assistant` | Application name. |
| `API_HOST` | `127.0.0.1` | Settings value; the Uvicorn command determines the actual bind address. |
| `API_PORT` | `8000` | Settings value; the Uvicorn command or Render `PORT` determines the actual port. |
| `APP_PASSWORD` | empty | Local single-user password; at least 16 characters. Not used for account mode. |
| `AUTH_MODE` | `single` | `single` for local shared password; `accounts` for invite-only users. |
| `JWT_SECRET_KEY` | empty | At least 32 characters in account mode. Render generates this value. |
| `ALLOW_REMOTE_CLIENTS` | `false` | Remote clients are blocked by default. Set true only with account mode, strict CORS, and a protected deployment. |
| `AUTO_MIGRATE` | `true` | Run Alembic migrations at startup. Render runs migrations as pre-deploy and sets this false. |
| `DATABASE_URL` | `sqlite:///./excel_ai.db` | SQLite locally; Render PostgreSQL connection URL in production. PostgreSQL URLs are normalized to the psycopg driver. |
| `STORAGE_ROOT` | `storage` | Root for uploads, exports, reports, and AI recovery backups. Render uses `/var/data/storage`. |
| `MAX_UPLOAD_BYTES` | `52428800` | Maximum upload size (50 MiB). |
| `AI_PROVIDER` | `openai` | `openai` or `openai-compatible`. |
| `AI_ENABLED` | `true` | Enable provider-backed AI. The Render Blueprint sets false until configured. |
| `OPENAI_API_KEY` | empty | Backend-only secret for provider API access. Never put it in a `VITE_` variable. |
| `OPENAI_MODEL` | `gpt-4o-mini` | Provider model name. |
| `AI_API_BASE_URL` | empty | Optional compatible-provider API base URL. |
| `AI_REQUEST_TIMEOUT_SECONDS` | `20` | Provider timeout, greater than 0 and up to 120 seconds. |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173,http://tauri.localhost` | Exact comma-separated browser origins. Use the actual Vercel origin in Render; never use `*`. |
| `PORT` | Render-provided | Render's web-service port; do not hardcode a production port. |
| `VITE_API_BASE_URL` | unset in local Vite | Frontend build-time URL for the FastAPI origin. Configure this in Vercel; never place a private key here. |

The frontend's safe sample is `frontend/.env.example`. For Vercel set `VITE_API_BASE_URL` to the actual Render service origin (without `/api`). A production build without this setting does not fall back to localhost and shows a configuration error.

## Database and file storage

Local defaults:

- SQLite database: `excel_ai.db` in the project root.
- Uploaded files: `storage\uploads`.
- Exported workbook copies: `storage\exports`.
- Reports: `storage\reports`.
- AI recovery backups: `storage\ai-backups`.
- `.env`: project root.

In account mode, uploaded files/reports/exports are stored in account-specific subfolders and metadata records are owner-scoped. In cloud, the PostgreSQL database stores records and the Render persistent disk stores file bytes. Render's filesystem is not durable unless the service has the configured persistent disk mounted at `/var/data`. Backup database and storage together. For local backup, stop FastAPI and copy the database plus complete storage folder to a private location outside the repository. Never delete or reset user data to clear tests.

## Configure AI (optional)

For local persistence, set `OPENAI_API_KEY` in `.env` and restart FastAPI. Alternatively, configure a provider through Settings; keys entered in the UI remain in backend memory until restart. The UI never returns the saved key. In Render, set the provider key in the backend service environment and enable AI; do not set it in Vercel.

File content sharing is controlled by the **Allow sending file content** option and is off by default. If enabled, bounded spreadsheet context or up to 12,000 characters extracted from PDF/DOCX may be sent to the configured provider. Use only data approved for external processing.

## Tauri Windows desktop

Tauri packages the frontend but does not bundle or start FastAPI/Python. The user must install Python/dependencies and start the backend separately. Add `http://tauri.localhost` to `CORS_ORIGINS` if needed.

Development, after starting FastAPI:

```powershell
cd D:\system\Excel-AI-Assistant\frontend
npm ci
npm run desktop:dev
```

Windows MSI build:

```powershell
npm run desktop:build
```

The Tauri pre-build script sets the desktop frontend API URL to `http://127.0.0.1:8000`. If successful, the MSI is expected under `desktop\src-tauri\target\release\bundle\msi`. No MSI has been produced or verified in the current environment.

## Render and Vercel deployment

See the step-by-step [private deployment guide](documentation/deployment-guide.md). The Render start command is:

```bash
uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port $PORT
```

The Render Blueprint uses a PostgreSQL database, an account-mode backend, a persistent disk, and `/health`. Vercel uses root directory `frontend`, Vite, `npm run build`, output `dist`, and `VITE_API_BASE_URL`. Plans, costs, GitHub authentication, and resource creation require your action; no cloud resources or deployment URLs currently exist.

## Tests and build

From the project root:

```powershell
python -m pytest -q
python -m pip check
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend audit
```

Tests use temporary database and storage locations. GitHub Actions CI is configured but has not run because the project folder is not a Git repository.
