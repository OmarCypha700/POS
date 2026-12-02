# Alfa Calix Universal POS Platform

Monorepo for the Alfa Calix Universal POS and Business Management Platform.

**Status:** Phase 2 (offline data and sync, with products, stock and cash checkout) complete for review. See [docs/11-PHASE-2-PLAN.md §12](docs/11-PHASE-2-PLAN.md) and the [demo script](docs/12-DEMO-SCRIPT.md). Phase 1: [docs/09-M1-IMPLEMENTATION-REPORT.md](docs/09-M1-IMPLEMENTATION-REPORT.md).

## Repository layout

| Folder | Contents |
|---|---|
| `backend/` | Django + DRF modular monolith (`apps/`), tests, settings for each deployment mode |
| `frontend/` | Next.js (JavaScript) static-export app: PWA now, Capacitor/Electron later |
| `contracts/` | Generated `openapi.yaml` and stable error codes (`errors.json`) |
| `docs/` | Planning documents, ADRs, implementation reports |
| `.github/workflows/` | CI for backend and frontend |

## Demo hosting (SQLite, no Docker)

One process serves the API and the built app, with demo staff accounts in four roles. Full guide: [docs/10-DEMO-HOSTING.md](docs/10-DEMO-HOSTING.md).

```powershell
cd frontend; npm install; npm run build; cd ..\backend
.\.venv\Scripts\python demo.py serve --seed
```

## Running locally for development (Windows, PowerShell)

Development uses SQLite until PostgreSQL is introduced (ADR-036 note).

Backend (http://127.0.0.1:8000):

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt
.\.venv\Scripts\python manage.py migrate
.\.venv\Scripts\python manage.py runserver 127.0.0.1:8000
```

Frontend dev server (http://localhost:3000):

```powershell
cd frontend
npm install
npm run dev
```

Set `NEXT_PUBLIC_API_BASE_URL` if the API is not at `http://localhost:8000`. `npm run build` produces the static export in `frontend/out/`.

Checks (the same ones CI runs):

```powershell
cd backend
.\.venv\Scripts\ruff check .
.\.venv\Scripts\lint-imports
.\.venv\Scripts\python -m pytest            # add -m slow or -m postgres for the extra suites
cd ..\frontend
npm run lint
npm test
```

Regenerate the API contract after changing endpoints:

```powershell
cd backend
$env:DJANGO_SETTINGS_MODULE = "config.settings.test"; .\.venv\Scripts\python manage.py spectacular --file ..\contracts\openapi.yaml --fail-on-warn --validate
```

Environment variables (backend): `DEPLOYMENT_MODE` (`shared`/`dedicated`/`local`/`hybrid`, selected via `DJANGO_SETTINGS_MODULE=config.settings.<mode>`), `SECRET_KEY`, `DATABASE_URL`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `ACCESS_TOKEN_TTL_MINUTES`, `REFRESH_TOKEN_TTL_DAYS`, `LOG_LEVEL`.

## Planning documents

| Document | Purpose |
|---|---|
| [docs/00-REPOSITORY-ASSESSMENT.md](docs/00-REPOSITORY-ASSESSMENT.md) | Start here: repository assessment, architecture summary, deliverable checklist |
| [docs/01-PRODUCT-REQUIREMENTS-DOCUMENT.md](docs/01-PRODUCT-REQUIREMENTS-DOCUMENT.md) | Product requirements (baseline from the product owner) |
| [docs/02-SYSTEM-ARCHITECTURE-SPECIFICATION.md](docs/02-SYSTEM-ARCHITECTURE-SPECIFICATION.md) | Architecture baseline (from the product owner) |
| [docs/03-DEVELOPMENT-ROADMAP.md](docs/03-DEVELOPMENT-ROADMAP.md) | Refined phased roadmap |
| [docs/04-TECHNICAL-DECISIONS-REGISTER.md](docs/04-TECHNICAL-DECISIONS-REGISTER.md) | Decision register, including proposed ADRs |
| [docs/05-DATA-MODEL-AND-API-PLAN.md](docs/05-DATA-MODEL-AND-API-PLAN.md) | Domain modules, data model, ERD, API and OpenAPI strategy |
| [docs/06-OFFLINE-SYNC-AND-MIGRATION-DESIGN.md](docs/06-OFFLINE-SYNC-AND-MIGRATION-DESIGN.md) | Offline storage, sync protocol, conflicts, data migration |
| [docs/07-DEPLOYMENT-AND-OPERATIONS-PLAN.md](docs/07-DEPLOYMENT-AND-OPERATIONS-PLAN.md) | Deployment topologies, VPS hosting, backups, control centre |
| [docs/08-SECURITY-AND-TEST-PLAN.md](docs/08-SECURITY-AND-TEST-PLAN.md) | Threat model, security checklist, test strategy |
| [docs/09-M1-IMPLEMENTATION-REPORT.md](docs/09-M1-IMPLEMENTATION-REPORT.md) | What M1 built, acceptance criteria status, deviations |
| [docs/10-DEMO-HOSTING.md](docs/10-DEMO-HOSTING.md) | Running a test/demo server on SQLite without Docker |
| [docs/11-PHASE-2-PLAN.md](docs/11-PHASE-2-PLAN.md) | Phase 2 plan, progress per step, exit-criteria review |
| [docs/12-DEMO-SCRIPT.md](docs/12-DEMO-SCRIPT.md) | 10-minute demo walkthrough |
| [docs/spikes/](docs/spikes/) | Technical spike results (S2 browser storage, S4 sync load) |
| [docs/adr/](docs/adr/) | Proposed architecture decision records |

## Constraints

- JavaScript only on the frontend, Electron and Capacitor. No TypeScript.
- Django + Django REST Framework backend, PostgreSQL database.
- One principal codebase; no customer-specific forks.
