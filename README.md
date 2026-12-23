# SNIP

SNIP is a multi-tenant link shortener for companies. Each company gets its own isolated space where people create short links, organise them into workspaces, share them, see click statistics and receive scheduled reports.

- **Backend:** FastAPI, PostgreSQL 16 with row-level security, Redis, RabbitMQ with Celery, MinIO
- **Frontend:** React, TypeScript, Vite and Tailwind

## What it does

**Four roles per company**

| Role | Can do |
|---|---|
| Admin | Invites and manages people (invite, resend, revoke, disable, change role), reads the audit log and email log, sees system health. Cannot use workspaces or links. |
| Coordinator | Creates workspaces, adds Members and Viewers by name or email, manages every link in their own workspaces (edit, reassign owner, bulk actions, tags, Trash), shares links, builds reports. |
| Member | Creates and manages their own links in the workspaces they belong to, shares them with Viewers. |
| Viewer | Reads links of the workspaces they belong to, plus single links shared with them ("Shared with me"). |

**Features**
- Sign-up for a company, invitations, sign-in with password, email code or Google, and password reset by code or link
- Sessions in HttpOnly cookies with CSRF protection, refresh-token rotation and sign-out everywhere
- Short links with random or custom aliases, titles, tags, a `+` preview page and QR codes (PNG and SVG)
- Trash with 30-day restore, and automatic erase after 30 days
- Link activity history and click statistics (referrers, devices, unique visitors, CSV export)
- Single-link sharing with an end date, and a notice one day before it ends
- Reports as PDF or CSV, on demand or on a schedule
- In-app notifications and notification preferences, with an email copy
- Audit log, email log with retries, and an admin System health page for the queues
- Rate limiting on redirects, sign-in and the API

## Screenshots

### Sign-up

| Verify your work email | Workspace ready |
|---|---|
| ![Sign-up: verify the 6-digit email code](screenshots/signup-verify-email.png) | ![Sign-up: the company is ready](screenshots/signup-ready.png) |

The first person from a company signs up, confirms a 6-digit code sent to their work email, and becomes the company's Admin. (The left screenshot shows the message for a wrong code.)

### Admin: people and invitations

![Admin users list](screenshots/admin-users.png)
*Users: roles, status, last sign-in, and the actions Resend, Revoke, Disable and Send reset link.*

![Admin invite form](screenshots/admin-invite-user.png)
*Invite user: name, work email (must match the company domain), role and how long the invite link stays valid.*

![Admin invite sent](screenshots/admin-invite-sent.png)
*Invite sent: a timeline for the invite. The magic link itself is never shown to the Admin.*

### Joining and password reset

| Set a password from the invite link | Coordinator's first screen |
|---|---|
| ![Set your password from the invite](screenshots/invite-set-password.png) | ![Coordinator workspaces after joining](screenshots/coordinator-workspaces.png) |

![Password updated after a reset](screenshots/password-reset-done.png)
*Password reset finished: existing sessions are signed out.*

### Links

![Link detail with the redirect test and QR code](screenshots/link-detail-redirect-test.png)
*Link detail: a "Test the redirect" check (rate limit, link found, response, destination) that is not counted as a click, and the QR code with PNG and SVG download.*

![Link detail with click statistics](screenshots/link-detail-stats-qr.png)
*Click statistics: all-time, last 30 days, unique visitors, referrers and devices.*

### Reports

![Reports page](screenshots/reports.png)
*Reports are built in the background. The two rows show reports waiting to retry after a storage error, which the page reports instead of hiding.*

### System health

![System health for the Admin](screenshots/admin-system-health.png)
*Admin System health: queue depth over the last 30 minutes, consumers online, dead letters and the state of each queue.*

## How it works

```
Browser ──> FastAPI ──> PostgreSQL (source of truth, row-level security per company)
              │  └────> Redis (rate limits, link cache)
              │
              └─ outbox ──> RabbitMQ ──> Celery workers: clicks, email, notifications,
                                          audit, sign-out, reports, delayed jobs
                                          └─> MinIO (QR images, report files)
```

- **Isolation:** the app connects as a restricted database role (`snip_app`) that cannot bypass row-level security. A forgotten `WHERE tenant_id = ...` cannot leak another company's data.
- **The redirect is fast:** it checks a Redis rate limit, reads the link from the Redis cache, publishes one message and answers `302`. It never writes to PostgreSQL.
- **Slow work happens in workers:** recording clicks, sending email, building reports and delayed notices all go through RabbitMQ. Messages are persistent, acknowledged only after the work is committed, and a repeated delivery changes nothing.
- **Cache:** link data is written to PostgreSQL first, then to Redis. If PostgreSQL is down, redirects keep working from the last known copy.

## Requirements

- Python 3.14 (what the project was built with)
- Node.js and npm (built with Node 26)
- PostgreSQL 16
- Redis
- RabbitMQ (management UI on port 15672 is useful)
- Docker, for MinIO and Mailpit (both are in `docker-compose.yml`)

## Setup

**1. Settings**

```powershell
Copy-Item .env.example .env
```

Open `.env` and fill in every value: the database passwords, `SECRET_KEY`, `SESSION_SECRET_KEY`, `IP_HASH_SALT`, the Redis and RabbitMQ settings, and the MinIO user and password. Google sign-in is optional.

**2. MinIO and Mailpit**

```powershell
docker compose up -d
```

- MinIO: API on port 9000, console on port 9001
- Mailpit (catches every email in development): SMTP on port 1025, inbox at http://localhost:8025

**3. Python packages**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**4. Database**

Create the database and the restricted application role as a PostgreSQL administrator, then run the migrations. The role must exist first, because the migrations grant it access only if it is there.

```sql
CREATE DATABASE snip_db;
CREATE ROLE snip_app LOGIN PASSWORD 'choose-a-password' NOSUPERUSER NOBYPASSRLS;
```

Use that password in `DATABASE_URL`. `MIGRATION_DATABASE_URL` uses the administrator role.

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

**5. Frontend**

```powershell
cd snip-frontend-connected\snip-frontend
Copy-Item .env.example .env
npm install
```

## Running

Start each of these in its own terminal, from the project root.

| Process | Command | Needed for |
|---|---|---|
| API | `.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8002` | everything |
| Frontend | `npm run dev` (in `snip-frontend-connected\snip-frontend`, port 3000) | the web app |
| Click writer | `.\.venv\Scripts\celery.exe -A app.messaging.celery_app worker -P solo -Q clicks.write --prefetch-multiplier 200 -l INFO` | click statistics |
| Email worker | `... worker -P solo -Q email.send -l INFO` | every email |
| Event workers | `... worker -P solo -Q notify.inapp,audit.write,sessions.revoke -l INFO` | notifications, audit log, sign-out |
| Report worker | `... worker -P solo -Q reports.build -l INFO` | reports and CSV exports |
| Delay worker | `... worker -P solo -Q delay.relay -l INFO` | "share ends soon" notice, erase from Trash |

Each `...` stands for `.\.venv\Scripts\celery.exe -A app.messaging.celery_app`. On Windows every worker needs `-P solo`.

Background jobs (each loops until you stop it):

```powershell
.\.venv\Scripts\python.exe -m app.jobs.outbox_relay --loop 5
.\.venv\Scripts\python.exe -m app.jobs.cleanup --loop 60
.\.venv\Scripts\python.exe -m app.jobs.report_scheduler --loop 60
.\.venv\Scripts\python.exe -m app.jobs.ops_monitor --loop 15
```

| Job | What it does |
|---|---|
| `outbox_relay` | Sends the events saved in the database to RabbitMQ |
| `cleanup` | Erases links left in Trash for more than 30 days, and deletes report files after their 7 days |
| `report_scheduler` | Starts scheduled reports when they are due |
| `ops_monitor` | Samples queue depth and warns Admins about stuck or failing queues |

The app is then at http://localhost:3000, and the API documentation is at http://localhost:8002/docs.

## Project layout

```
app/
  core/        settings, security, sessions and cookies, dependencies, Redis client
  database/    connection, row-level-security context
  models/      database tables
  schemas/     request and response shapes
  routers/     HTTP endpoints
  services/    business rules
  messaging/   RabbitMQ topology, publishers and Celery workers
  jobs/        background jobs
alembic/       database migrations (tables, policies, functions)
snip-frontend-connected/snip-frontend/   React web app
docker-compose.yml   MinIO and Mailpit
```

## Rate limits

Counted in Redis with a sliding-window counter. Defaults, all set in `app/core/config.py`:

| What | Limit |
|---|---|
| Redirect, per visitor IP | 300 per minute |
| Redirect, per short code | 5,000 per minute |
| Sign-in and code requests, per email | 5 per 15 minutes |
| Sign-in and code requests, per IP | 20 per 15 minutes |
| Signed-in API, per user | 120 per minute |

Redirects keep working if Redis is unreachable. Sign-in does not: it answers 503 instead.

## Notes

- `SNIP_BASE_URL` is the address shown in short links and QR codes. For local work with Google sign-in, use a tunnel such as ngrok and register its address in Google Cloud.
- `COOKIE_SECURE=true` needs https. Browsers exempt `http://localhost`, but for any other plain-http address set `COOKIE_SECURE=false` while testing.
- Never commit `.env`. Only `.env.example`, which holds placeholders, belongs in the repository.
