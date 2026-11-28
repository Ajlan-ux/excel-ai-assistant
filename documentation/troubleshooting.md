# Troubleshooting and Recovery

Use the project root (`D:\system\Excel-AI-Assistant`) for local backend commands. Local mode should bind FastAPI to `127.0.0.1`; remote access is only enabled for the explicitly configured account-mode deployment.

## Vite startup errors

- Confirm Node.js and npm are available: `node --version` and `npm --version`.
- From `frontend`, run `npm ci` to install the versions in `package-lock.json`.
- Run `npm run dev`. Vite is pinned to `127.0.0.1:5173` with `strictPort`; if that port is in use, identify the listener with `Get-NetTCPConnection -LocalPort 5173 -State Listen`.
- Stop or reconfigure only the process you identify, then restart Vite. Do not expect Vite to silently move to another port.

## Blank frontend page

1. Confirm Vite is still running and visit `http://127.0.0.1:5173`.
2. Check the browser console and terminal for module, asset, or TypeScript errors.
3. Reinstall from the lockfile with `npm ci`, then run `npm run build`.
4. Confirm FastAPI is running separately; an unavailable API should show an error banner, not prevent the frontend shell from rendering.

## Backend startup errors

- Activate the project virtual environment and check `python --version`.
- Install missing packages locally with `python -m pip install -r requirements.txt`.
- Check whether port 8000 is occupied with `Get-NetTCPConnection -LocalPort 8000 -State Listen`. Verify the process before stopping or changing anything.
- Start the server from the project root:

  ```powershell
  python -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
  ```

- Do not bind this local-only API to `0.0.0.0`.

## Sign-in or password setup problems

- Local mode: copy `.env.example` to `.env` only if `.env` does not already exist. Set `AUTH_MODE=single` and `APP_PASSWORD` to a unique password of at least 16 characters, save, and restart FastAPI.
- Account mode: verify `AUTH_MODE=accounts`, a `JWT_SECRET_KEY` of at least 32 characters, and a successfully migrated database. Create only the first admin through `python -m backend.app.cli create-admin --email your-admin@example.com`; the password is entered in the hidden prompt.
- If account sign-in fails, an administrator can reset the account password in **Settings → Account management**. The generated temporary password must be changed on first sign-in.
- A 401 response means the password was incorrect or the 12-hour session token expired. Sign in again; use **Sign out** before switching users on this local account.
- In account mode, disabling an account revokes its active tokens but keeps its files and records. There is no email-based self-service reset.

## Missing Python packages

Check that the virtual environment is active (`where.exe python`) and that `python -m pip --version` points inside `.venv`. Then run:

```powershell
python -m pip install -r requirements.txt
python -m pip check
```

Do not install packages into a different Python interpreter and assume the backend will use them.

If PowerShell blocks `.venv\Scripts\Activate.ps1`, avoid changing the machine-wide execution policy and run the virtual-environment interpreter directly, for example `.venv\Scripts\python.exe -m pip install -r requirements.txt` and `.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000`.

## API connection failures

- Locally, check `http://127.0.0.1:8000/health`; it should return JSON with `"status":"ok"` and `"database":"ok"`. `/api/health` remains available for compatibility.
- Protected API routes require a valid session. A 401 usually means the token is missing, expired, reset, or belongs to a disabled account. A 403 can mean local remote-client restrictions, insufficient admin permission, or a required first-login password change.
- Local Vite development defaults to `http://127.0.0.1:8000`. Production requires `VITE_API_BASE_URL` set in Vercel to the actual Render service origin (without `/api`), then a new frontend deployment. A production frontend with no API URL displays a configuration error and does not fall back to localhost.
- For Render, verify the service's `/health`, `DATABASE_URL`, persistent-disk mount, and `CORS_ORIGINS`. Use the Render internal PostgreSQL connection string for the same-region database. Review Render logs for migration/startup failures without exposing environment values.
- If changing local ports, update the Uvicorn command and `CORS_ORIGINS`; the Tauri CSP also restricts its backend connection.
- The frontend may show empty lists when the backend cannot be reached. Do not interpret that as deletion of stored workbooks.

## CORS problems

Local default backend origins are `http://localhost:5173`, `http://127.0.0.1:5173`, and the Windows Tauri origin `http://tauri.localhost`. If `.env` defines `CORS_ORIGINS`, include the exact local origin and restart FastAPI.

The default Vite preview port (`4173`) is not in the default CORS list. If testing `npm run preview`, add only the exact preview origin (for example `http://127.0.0.1:4173`) to `CORS_ORIGINS`, then restart the backend. Do not replace the list with `*`.

For Vercel, set Render `CORS_ORIGINS` to the exact production site origin (for example `https://your-project.vercel.app`). Do not include a path or trailing wildcard. If using a custom domain, explicitly add that origin too. Ensure remote access is paired with `AUTH_MODE=accounts`, not the local shared-password mode.

## Invalid AI API key or provider errors

- Verify the key with the provider and ensure the selected model and base URL are valid.
- For a key in `.env`, restart FastAPI after changing `OPENAI_API_KEY`.
- A key entered in Settings is stored in backend memory until restart; it is not returned to the frontend. Re-enter it if the backend restarted.
- Use Settings → **Test connection**. Provider timeouts, rate limits, invalid credentials, and unavailable services are reported explicitly.
- Non-AI workbook operations remain available when the provider is unavailable.
- Never paste API keys into logs, screenshots, issue reports, or source files.

## File upload and preview errors

- Supported extensions are `.xlsx`, `.xls`, `.csv`, `.pdf`, and `.docx`; uploads are limited to 50 MiB by default. The backend checks the file contents, not only the extension.
- Check that the document is readable, not encrypted, and not corrupted. Office packages are also checked for excessive expanded size.
- `.xls` files are converted to `.xlsx`; CSV data is imported into an editable workbook and downloads back to CSV from the current sheet. Unsupported Excel features and formatting may not survive `.xls` conversion.
- PDFs with no selectable text may be scans. OCR is not included; use a text-based PDF or an authorized local OCR workflow.
- PDF preview and AI extraction use at most the first 40 pages; uploads are limited to 500 pages. Corrected PDF copies are limited to 40 pages to avoid exporting an incomplete document.
- PDF table detection is best-effort from aligned text and may miss complex or image-based tables.
- DOCX preview and correction use paragraph text. Corrected copies can retain paragraph styles but may lose detailed inline run formatting.
- Check available disk space and write permissions for the project’s `storage` directory.
- Comparison uploads also use the configured upload-size limit.

## Workbook save or export errors

- Confirm the workbook record and its stored file still exist. Missing backing files return a not-found response; restore the matching file from backup rather than deleting the database record blindly.
- Ensure the backend can write to `storage\uploads` and `storage\exports`.
- Save edits before leaving a workbook. Cleaning operations show a preview and require confirmation; the app saves pending edits before applying a cleaning operation.
- Exported workbook copies go to `storage\exports`; generated reports are stored under `storage\reports` and downloaded through the frontend.
- File deletion is limited to resolved regular files beneath `storage\uploads`; an out-of-scope stored path is refused instead of being deleted.
- Corrected document previews are temporary in-memory copies, expire after 10 minutes, and disappear after a backend restart. The original upload is not overwritten.
- If the browser blocks a download, check the browser’s download prompt/settings and the backend response shown in the UI.

## Database errors and recovery

The default database is `excel_ai.db` at the project root. Alembic migrations run on local startup by default. Render runs `alembic upgrade head` before deploying and sets `AUTO_MIGRATE=false`. The account migration adds a `users` table and nullable owner columns without deleting existing rows. It is forward-only because removing ownership can destroy access boundaries.

For a consistent backup, stop FastAPI first. Copy `excel_ai.db` and the complete `storage` directory together to a private backup location. This includes uploaded workbooks, exports, reports, and AI recovery snapshots. Protect `.env` separately because it may contain an API key.

To restore locally, stop FastAPI, preserve a copy of the current database and storage directory, then restore both from the same backup while keeping the directory layout. Start the backend and verify `/health` and workbook records. For cloud deployment, back up PostgreSQL and the Render persistent disk together; a database-only restore will not restore file bytes. Test cloud restore to a separate destination. No cloud backup/restore drill has been performed.

If `alembic upgrade head` fails, do not delete the database or use `create_all` as a workaround. Keep the migration error and database intact, verify `DATABASE_URL` and permissions, restore a verified backup if needed, and resolve the migration before redeploying.

## Tauri or Rust build problems

- Check `rustc --version` and `cargo --version`; install Rust stable through rustup and reopen PowerShell.
- Install Visual Studio Build Tools with the MSVC C++ workload and Windows SDK.
- Install WebView2 Runtime and WiX Toolset 3 for the MSI target.
- Run `npm ci` in `frontend`, start FastAPI separately, then run `npm run desktop:dev` or `npm run desktop:build` from `frontend`.
- `desktop:build` runs the desktop-specific frontend build and sets its API origin to `http://127.0.0.1:8000`. The regular Vercel production build intentionally has no localhost fallback.
- A `cargo metadata` error that says Cargo is missing means the Rust toolchain is not installed or is not on `PATH`.
- The desktop shell does not bundle Python or FastAPI. The MSI cannot be used as a standalone application.
- Do not claim a working installer until the MSI exists and the installed app has been exercised.
