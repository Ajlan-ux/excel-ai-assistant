# Release Notes and Handover

## Release status

**Recommendation: personal testing with non-confidential data only.** The application is not deployed and is not ready for office-pilot or public use. The account-mode and deployment configurations are prepared, but no real Render/Vercel URLs, PostgreSQL service, GitHub repository, or Windows MSI have been verified.

Suggested pre-release label: **`1.0.0-preview.2`**. Keep the existing manifest version at `1.0.0` until a release candidate is approved and cloud/desktop build checks are complete.

## Implemented and prepared

- Existing React/TypeScript spreadsheet workspace, Excel editing, formulas, data cleaning, charts, workbook comparison, reports, PDF/DOCX viewing, AI assistant, and file-management workflows remain in place.
- Local mode remains a loopback-only single-user password gate using SQLite.
- Added invite-only account mode with PBKDF2-HMAC-SHA256 password hashes, signed 12-hour tokens, password-change on first sign-in, password reset/deactivation token revocation, and five-failure/15-minute in-process login throttling per account/IP.
- Added a hidden-prompt CLI for bootstrapping the first administrator and an admin UI to create/disable accounts and issue one-time temporary passwords.
- Scoped workbooks, projects, files, reports, exports, and AI recovery backups by account. Added tests proving two accounts cannot list, preview, download, rename, delete, or retrieve one another's files/reports.
- Added an additive Alembic migration for user accounts and ownership columns. Verified it preserved an existing-format project's and workbook's rows in a separate temporary SQLite database.
- Added PostgreSQL URL normalization and the psycopg driver, `/health` with a database probe, and Render's production `PORT` start command.
- Added a Render Blueprint for private PostgreSQL connections, account auth, a 1 GB persistent-disk starter value, migrations, and health checks. AI is disabled by default; no cloud resources have been created.
- Added Vercel SPA routing, `VITE_API_BASE_URL`, and a production build with no localhost API fallback. The Tauri frontend uses a separate build script to retain its local backend connection.
- Added GitHub Actions frontend/backend CI and `.gitignore` exclusions for local databases, storage, and root-level workbook/document formats.
- Updated README, installation, user, troubleshooting, and deployment documentation. Deployment instructions use placeholders and do not claim real URLs.

## Verification completed

- Backend: **44 passed**. Includes account isolation, administrator authorization, first-login password change, account deactivation, file/report access checks, and existing Excel/PDF/DOCX APIs.
- Migration: an isolated legacy-schema exercise confirmed existing project/workbook records remained intact and nullable `owner_id` columns were added.
- Backend startup: Uvicorn started on loopback with isolated temporary SQLite/storage, applied migrations, returned healthy `/health` and auth status, then was stopped. No local user database/storage was used.
- Frontend TypeScript check: **passed**.
- Frontend Vite production build: **passed**. A large-chunk warning remains (~2.17 MB minified JavaScript).
- Production bundle scan: no localhost API fallback or legacy `VITE_API_URL` found.
- `npm audit`: **0 vulnerabilities**.
- `python -m pip check`: **passed**.
- Render/Vercel/CI manifest parsing: **passed**.
- GitHub Actions: workflow added but has not run on GitHub.
- Render/PostgreSQL and Vercel: not deployed or live-tested. No production URLs exist.
- Tauri: configuration exists, but Rust/Cargo and MSVC are unavailable; no MSI was built.

## Required configuration and operations

- Local development: set a private `APP_PASSWORD`, use `AUTH_MODE=single`, start FastAPI on loopback, and run Vite. See the [installation guide](../installation-guide.md).
- Render: choose and review paid plans/costs, connect a private repository, set the exact Vercel origin in `CORS_ORIGINS`, deploy migrations, and bootstrap the first admin through the Render Shell.
- Vercel: set root directory to `frontend` and `VITE_API_BASE_URL` to the actual Render origin. AI keys belong only in Render's backend environment.
- Back up PostgreSQL and `/var/data/storage` together; test restore before using real office data.

## Known limitations and release risks

- This folder is not a Git repository. There is no branch, remote, staged-file inventory, or commit history to verify. No repository was created and no push was attempted.
- PostgreSQL connection normalization and migration were not tested against a live PostgreSQL server; only SQLite migration/startup was exercised. The Render Blueprint must be validated in the Render Dashboard/CLI before provisioning.
- Account-mode UI has TypeScript/build validation and API tests, but no live browser test against a deployed multi-user service. No Vercel-to-Render CORS or public-site test has occurred.
- The database and app persistent disk are separate backup domains. Render persistent-disk deployments are single-instance and do not support horizontal scaling; the disk is not object storage.
- The Blueprint leaves plan fields unset. Current Render defaults are paid plans (web `0.5c-512mb`, Postgres `0.1c-256mb` with 15 GB default DB storage); review current costs before applying it. The included 1 GB app disk is only a starter value.
- No MFA, email verification, email-based password recovery, audit log, distributed login throttling, AI usage quota, or public multi-user security certification exists. Login throttling and AI settings are process-local. AI is disabled in the Render Blueprint by default.
- The first administrator cannot promote another user to administrator through the UI. There is no data import/migration path from the existing local database into account mode.
- No backup/restore drill, live provider request, Python advisory audit, penetration test, or screen-reader/accessibility audit was run.
- Tauri still requires a separately installed/running Python backend. Rust/Cargo/MSVC, MSI packaging, resizing, and installed-app file operations remain unverified.
- Existing limitations remain: `.xls` conversion may lose unsupported features, PDF table extraction is heuristic and has no OCR, PDF correction reflows text/layout, and DOCX corrections may alter detailed inline formatting.

## Handover decision

Do not treat this as an office pilot or public release until the private repository file inventory has been approved, CI passes on GitHub, PostgreSQL migration and backup/restore are verified, actual Vercel/Render URLs pass the end-to-end account-isolation and CORS checks, and operational/security review is complete. See the [private deployment guide](deployment-guide.md) for user-controlled next steps.
