# Materials Modeling Platform

A web platform for submitting, monitoring and analysing computational materials
calculations on an existing HPC cluster. The specification is in
[webapp.md](webapp.md). Integration contracts and assumptions are in
[docs/integration-contracts.md](docs/integration-contracts.md).

**Status: Phase 1 (application foundation).** This phase includes:
- MongoDB-only persistence
- JWT authentication with username login, revocable sessions and refresh-token rotation
- a profile with full name, company and position
- rate limiting and the audit log
- a dashboard with a searchable calculation table, notifications, and an account page

No email addresses are stored, so there is no self-service password reset;
administrators reset passwords. Calculation submission (Phases 2–3) is not
implemented yet.

## Layout

```text
backend/        Django + DRF API (no ORM, DATABASES = {})
  config/       settings, URLs, WSGI
  common/       env helpers, Mongo access, permissions, throttling, password validation, errors
  apps/         authentication (JWT), users, calculations, notifications, dashboard, administration
frontend/       Dash 4 UI (talks only to the REST API)
  app.py        app factory; pages are registered explicitly
  pages/ callbacks/ components/ layouts/ api_client/ assets/
integrations/   framework-independent integrations (mongodb/ so far)
shared/         stdlib-only code used by both (enums)
scripts/dev/    development helpers (portable MongoDB start script)
tests/          backend/ and frontend/ suites (run in their own venvs)
requirements/   backend.txt, frontend.txt, dev.txt (+ .lock files)
docs/           integration contracts
```

The frontend and backend use **separate virtual environments** (webapp.md 2.4).

## Setup

```bash
# Backend
python3.12 -m venv .venv-backend
.venv-backend/bin/pip install -r requirements/backend.lock -r requirements/dev.txt

# Frontend
python3.12 -m venv .venv-frontend
.venv-frontend/bin/pip install -r requirements/frontend.lock -r requirements/dev.txt

cp .env.example .env   # then edit it
```

On Windows, use `.venv-backend\Scripts\python.exe` instead of `.venv-backend/bin/...`.
The `.lock` files were generated on Windows. Regenerate them on the Linux head
node before going to production.

## Local MongoDB (development, Windows)

A portable MongoDB 8.0 is unpacked under `%LOCALAPPDATA%\mongodb` and needs no
admin rights. It listens on localhost only and has no authentication, so use it
for development only. Start it in its own terminal and stop it with Ctrl+C:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\dev\start_mongodb.ps1
```

Data is kept in `%LOCALAPPDATA%\mongodb\data` and the log in
`%LOCALAPPDATA%\mongodb\log\mongod.log`. MongoDB 8.0 is used because PyMongo
4.10, the driver version jobflow-remote allows, officially supports servers up
to 8.0.

## First run (against MongoDB)

```bash
# 1. Inspect the database: lists existing collections, changes nothing.
.venv-backend/bin/python backend/manage.py setup_indexes --dry-run
# 2. Create the application indexes (idempotent; only app_* collections).
.venv-backend/bin/python backend/manage.py setup_indexes
# 3. Create the first administrator.
.venv-backend/bin/python backend/manage.py create_admin --username admin --full-name "Admin" --company "HPC Center"
```

To reset a user's password (this also signs them out everywhere):

```bash
.venv-backend/bin/python backend/manage.py reset_password --username alice
```

Both commands prompt for the password, or read it from `ADMIN_PASSWORD` when
run non-interactively.

## Run (development)

```bash
.venv-backend/bin/python backend/manage.py runserver 127.0.0.1:8000
.venv-frontend/bin/python -m frontend.app        # http://127.0.0.1:8050
```

The development-only page `/dev/scene-check` checks that the 3D structure
viewer (`CrystalToolkitScene`) renders under Dash 4.

## Run (production, head node)

Run both services from the project root, behind the site-approved HTTPS reverse
proxy. Set `APP_ENV=production` and provide the required secrets.

```bash
.venv-backend/bin/gunicorn backend.config.wsgi:application -b 127.0.0.1:8000 -w 3 --timeout 60
.venv-frontend/bin/gunicorn "frontend.app:create_app().server" -b 127.0.0.1:8050 -w 2 --timeout 60
```

Production refuses to start unless:
- `DJANGO_SECRET_KEY`, `JWT_SIGNING_KEY` and `MONGODB_URI` are set
- `JWT_SIGNING_KEY` is at least 32 bytes and different from `DJANGO_SECRET_KEY`
- `FRONTEND_SECRET_KEY` is set
- `DJANGO_DEBUG` and `FRONTEND_DEBUG` are off

Neither service starts background workers. All work happens inside requests
(webapp.md 2.3).

## Tests

```bash
.venv-backend/bin/python -m pytest tests/backend     # MongoDB replaced by mongomock
.venv-frontend/bin/python -m pytest tests/frontend   # backend replaced by a fake HTTP layer
```
