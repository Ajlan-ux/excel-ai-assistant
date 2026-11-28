# Private Deployment Guide

This project is prepared for a private GitHub repository, a Vercel frontend, and a Render FastAPI/PostgreSQL backend. **No repository, deployment, or cloud resource has been created. There are no verified production URLs.** The current project folder is not a Git repository, so tracked, staged, and commit contents cannot yet be reviewed. Do not publish it until a private repository is created and its file inventory is checked.

## Architecture and access model

- Vercel hosts the React/Vite static frontend. It receives only `VITE_API_BASE_URL`, which is public configuration, never an AI key.
- Render runs FastAPI and PostgreSQL. Uploaded files, exports, reports, and AI recovery backups are stored on the Render persistent disk at `/var/data/storage`.
- The Render service uses invite-only accounts. A one-time CLI command creates the first administrator; that administrator can create, disable, and reset user accounts in **Settings**. New users must change their one-time password on first sign-in. There is no in-app role promotion or second-admin creation.
- Workbooks, projects, files, and reports are scoped to the signed-in user. Disabled accounts lose access but their records are retained.
- A new cloud database starts empty. Do not copy the existing local database or workbooks into the cloud without a separately planned, authorized data migration.
- AI is disabled in the Render Blueprint by default. AI use requires an administrator to configure the provider and an API key in the Render backend environment. Provider content sharing remains opt-in.
- The existing local application remains in single-user mode using `APP_PASSWORD` and SQLite.

## Before creating cloud resources

1. Review the project locally and confirm `.env`, databases, `storage`, and all real workbook/document files are not staged. Root-level `.xlsx`, `.xls`, `.csv`, `.pdf`, and `.docx` files are ignored by `.gitignore`, as are database files and managed storage folders. Never rely on ignore rules alone: inspect the final staged file list.
2. Create a **private** GitHub repository through GitHub's official website after approving publication. The local folder currently has no `.git` directory or configured remote; no GitHub account or authentication has been accessed.
3. Before pushing, run `git status --short`, inspect `git diff --cached --name-status`, and inspect the staged diff for secrets and personal data. Do not add local database, uploaded files, exports, reports, `.env`, passwords, or API keys. Require the GitHub Actions checks to pass.
4. Choose the Render region and paid service/database plans yourself. The Blueprint selects Oregon and includes a 1 GB persistent disk as an editable starter value; **Render persistent disks require a paid, single-instance web service**. Render's current Blueprint defaults, when plan fields are omitted, are a `0.5c-512mb` web service and `0.1c-256mb` Postgres plan (the latter defaults to 15 GB storage). These are paid defaults, not a free durable tier. Review current pricing and edit the Blueprint/dashboard selections before creating anything. Do not scale this disk-backed service to multiple instances.
5. Connect the private repository to Render and Vercel only after repository publication is approved.

## Render backend and database

The root `render.yaml` declares a Python web service, PostgreSQL, a persistent disk, a database migration pre-deploy command, and `/health` checking. In the Render Dashboard, inspect the Blueprint and set the service and database plan and region before applying it. Confirm the database and service share a region. The Blueprint's 1 GB disk size can be changed to fit authorized data and budget. The database IP allow-list is empty, so only same-account Render private-network clients can connect.

Render settings:

| Setting | Value |
|---|---|
| Root directory | Project root |
| Runtime | Python |
| Build command | `pip install --require-hashes -r requirements.lock` |
| Pre-deploy command | `alembic upgrade head` |
| Start command | `uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port $PORT` |
| Health-check path | `/health` |
| Database | PostgreSQL internal connection string from the same-region Render database |
| Persistent disk mount | `/var/data` |
| Storage root | `/var/data/storage` |
| Deploy on checks | Enabled (`checksPass` in the Blueprint) |

Set `CORS_ORIGINS` to the exact Vercel production origin, for example `https://your-project.vercel.app`, after Vercel provides it. Add a custom domain origin only if you configure one. Do not use `*`. Render supplies `PORT` and the Blueprint creates `JWT_SECRET_KEY`; do not replace the generated secret with a short or shared value.

Backend deployment installs from `requirements.lock`, which pins resolved package versions and hashes for Linux/Python 3.12. `requirements.txt` is the input constraints file; update dependencies deliberately, regenerate the lock from a Linux Python 3.12 environment with `pip-compile --resolver=backtracking --generate-hashes --allow-unsafe --no-header --strip-extras --output-file requirements.lock requirements.txt`, and review the lock diff before deploying. Install `pip-tools` only in the lock-generation environment; it is not a runtime dependency.

After the first successful deployment and migration, open the Render service Shell and run from the project root:

```bash
python -m backend.app.cli create-admin --email your-admin@example.com
```

The command prompts for the initial administrator password without echoing it. Use a unique password of at least 16 characters. Never send that password to chat or commit it. The CLI refuses to create another bootstrap administrator after one exists. Then open the Vercel site, sign in with that account, and create user accounts from **Settings → Account management**. Transfer temporary passwords to invited users through a separate secure channel.

### Backend environment

The Blueprint configures `AUTH_MODE=accounts`, `ALLOW_REMOTE_CLIENTS=true`, `AUTO_MIGRATE=false`, `DATABASE_URL` from Render Postgres, `JWT_SECRET_KEY`, `STORAGE_ROOT`, `CORS_ORIGINS`, `AI_ENABLED=false`, and the 50 MiB upload limit. Render provides `PORT`.

To enable AI, configure `OPENAI_API_KEY` (or the supported compatible provider settings) in the Render service's secret environment, then set `AI_ENABLED=true`. Never set an AI key in Vercel or a `VITE_` variable. The Settings screen can change runtime AI configuration as an administrator, but a key entered there is memory-only and is lost on restart; environment variables are the persistent configuration source.

### Health and API documentation

Once deployed, verify `https://<actual-render-service>.onrender.com/health` returns `{"status":"ok","database":"ok"}`. This checks both service and database connectivity. `/docs` and `/openapi.json` are available for API documentation. Do not report the service healthy until the real URL responds.

## Vercel frontend

Create a Vercel project connected to the private repository and set:

| Setting | Value |
|---|---|
| Root Directory | `frontend` |
| Framework preset | Vite |
| Build command | `npm run build` |
| Output directory | `dist` |
| Production branch | `main` |

Set `VITE_API_BASE_URL` in the Vercel Production environment to the actual Render service origin, with no `/api` suffix (for example `https://your-service.onrender.com`). Set it for Preview only if previews should access the backend. Then redeploy. The frontend build deliberately has no production localhost fallback; local Vite development uses `http://127.0.0.1:8000`, and the separate Tauri build command configures that local backend explicitly.

The `frontend/vercel.json` rewrite supports SPA navigation. The browser sends the account token to the configured backend. Do not expose preview deployments or production access more broadly than intended; configure Vercel Deployment Protection if access to the site itself should be restricted.

## GitHub Actions and deployment order

`.github/workflows/ci.yml` runs frontend type-check/build and backend imports/tests on pushes and pull requests. The Render Blueprint is configured to wait for GitHub checks before automatic deployments. The workflow does not contain deployment credentials and does not deploy to Vercel. Configure the Vercel and Render repository integrations in their dashboards and keep their build/deploy checks enabled.

Suggested order after private repository approval:

1. Push the reviewed source to the private repository and wait for CI.
2. Create the Render Blueprint resources, inspect cost and selected plans, and set `CORS_ORIGINS`.
3. Wait for the Render migration and `/health` to succeed.
4. Create the first admin through the Render Shell command above.
5. Create the Vercel project with the frontend settings and actual Render `VITE_API_BASE_URL`.
6. Add the exact Vercel production origin to Render `CORS_ORIGINS` and redeploy the backend if needed.
7. Test a new non-confidential workbook and document with two different user accounts. Confirm neither account can see or download the other's files or reports.
8. Test sign-out, password change/reset, account disablement, AI provider configuration, export, CORS, service restart, and backup restoration before any office pilot.

## Backups and recovery

Back up PostgreSQL and `/var/data/storage` together. The database contains ownership metadata and file paths; the persistent disk contains uploaded originals, exports, reports, and AI action recovery backups. A database-only backup cannot restore uploaded file content.

- Use Render's supported database backup/PITR options for the selected PostgreSQL plan. For an explicit dump from an authorized environment, use `pg_dump` against the internal connection string and store the dump outside the repository in encrypted storage.
- Use Render disk snapshots or an approved encrypted copy procedure for `/var/data/storage`. Confirm the chosen service plan supports the snapshot method and retention you require.
- Schedule and document backups; test restore to a separate database and storage location before relying on them.
- For local development, stop FastAPI and copy `excel_ai.db` and the complete `storage` folder together to a private backup location. Never commit backups.
- Before applying migrations manually, take a backup. The included account migration is additive and preserves rows; its downgrade intentionally refuses to remove account ownership data.

## Security limitations

This is a controlled, invite-only deployment baseline, not a claim of public multi-tenant production certification. Account passwords are stored as PBKDF2-HMAC-SHA256 hashes, account tokens are signed and expire after 12 hours, password resets and account deactivation revoke old tokens, and file/report endpoints scope records by owner. Login throttling is in-process and resets when the service restarts. There is no email verification, self-service password reset, MFA, audit log, distributed rate limiting, or AI usage quota. The app does not support horizontal multi-instance storage with the selected Render disk.

Use authorized files only. If AI context sharing is enabled, bounded spreadsheet data or extracted document text is sent to the configured external provider for the requested operation. The original workbook/document is not silently replaced by document corrections.

## Current deployment status

- Private GitHub repository: not created.
- Git branch/commit: unavailable; the current folder is not a Git repository.
- Vercel and Render resources: not created.
- Production URLs: none verified.
- PostgreSQL: configuration prepared; no cloud database exists.
- CI: workflow added but has not run on GitHub.
- Production frontend/backend integration: not yet testable without actual cloud URLs and account authorization.
