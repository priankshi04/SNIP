# Snip Frontend

React + TypeScript + Vite + Tailwind CSS frontend for the **Snip** backend (`C:\Users\Priankshi\PycharmProjects\SNIP`).

## Quick Start

1. Start the Snip FastAPI backend (default target `http://127.0.0.1:8000`, override with `VITE_BACKEND_TARGET`):
   ```bash
   uvicorn app.main:app --reload --port 8000
   ```
2. Start the frontend dev server on port `3000` (matches `FRONTEND_URL=http://localhost:3000` in the backend):
   ```bash
   npm install
   npm run dev
   ```
3. All `/api/*` requests are proxied by Vite directly to the FastAPI backend with zero route collisions on client routes (`/login`, `/admin/users`, `/workspaces`, `/links`, `/accept-invitation`, `/reset-password`).

## Implemented Flows
- **Admin Onboarding & Auth**: `/signup` (workspace creation + 6-digit email verification + resend), `/admin/login` (password + email OTP + 30-min inactivity notice), `/login` (email OTP, password, temporary-password setup redirect, Google OAuth), `/forgot-password`, `/reset-password`, `/accept-invitation` (token verify + password setup + expired/revoked/used/disabled states).
- **Admin Console**: `/admin/users` (filters, search, invite wizard + email preview + confirmation timeline, resend/revoke invites, change role, send reset link, disable/enable), `/admin/workspace`, `/admin/audit-logs`.
- **Role-Based Workspace App**: Coordinator (`Workspaces`, `Create/Archive Workspace`, `Links` with 1–3 char aliases, `People` Option A management), Member (`Home`, `Workspaces`, `Links` with 4+ char aliases, `Edit`/`Share` own links), Viewer (`Workspaces`, read-only `Links`, `Shared with me` Option B lookup, QR PNG preview & download, CSV export).
