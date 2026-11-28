# Locus WMS — API (Django REST Framework)

Backend for the warehouse management take-home. The UI lives in a separate repository (see the UI README for links, design notes and test results).

- **Python:** 3.10+ (developed and tested on 3.12)
- **Dependencies:** `Django 5.2`, `djangorestframework`, `django-cors-headers` (see `requirements.txt`)
- **Database:** SQLite locally (`SQLITE_PATH`), any `DATABASE_URL` (Postgres) when hosted

## Run it (evaluator conventions)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate --noinput
python manage.py seed_demo                              # idempotent; reads EVAL_* variables
python manage.py runserver 127.0.0.1:8000 --noreload
```

`evaluation.json` declares `seed_demo` as the setup command and `/health/` (unauthenticated) as the readiness path.

### Environment variables

| Variable | Purpose | Default |
|---|---|---|
| `SQLITE_PATH` | SQLite file path | `./db.sqlite3` |
| `DATABASE_URL` | Hosted database (overrides SQLite; needs `requirements-deploy.txt`) | – |
| `DJANGO_SECRET_KEY` | Required when `DJANGO_DEBUG=0` | dev-only key |
| `DJANGO_DEBUG` | `1`/`0` | `1` |
| `DJANGO_ALLOWED_HOSTS` | comma list | `127.0.0.1,localhost` |
| `CORS_ALLOWED_ORIGINS` | comma list of UI origins | `http://127.0.0.1:5173,http://localhost:5173` |
| `WMS_TIME_ZONE` | Defines what a "day" is for history | `Asia/Kolkata` |
| `WMS_TOKEN_TTL_HOURS` | Session lifetime | `12` |
| `EVAL_{ADMIN,AUDITOR,TECHNICIAN}_{USERNAME,PASSWORD}` | Demo accounts created/updated by `seed_demo` | usernames default to `demo_admin` / `demo_auditor` / `demo_technician`; a missing password skips that account |

See `.env.example` (placeholders only).

## Management commands

| Command | What it does |
|---|---|
| `seed_demo` | Creates the 25 locations, shuttle `SHT-01`, the three demo accounts, 6 days of sample history and 12 sample pallets. **Safe to repeat**: nothing is duplicated; sample pallets are only added to an *empty* warehouse; existing non-demo data is untouched. |
| `snapshot_occupancy` | Stores today's occupied count as the day's snapshot (run just before midnight via a scheduler; optional, see DESIGN.md). |
| `reset_demo --yes` | **Destructive, opt-in.** Wipes pallets/activity/history then re-seeds. Refuses to run unless `SQLITE_PATH` is set explicitly and `DATABASE_URL` is not. Users are kept. |

## API summary

All routes are under `/api/`, JSON, `Authorization: Bearer <token>`. Errors share one shape: `{"detail", "code", "errors": {field: [msg]}}`.

| Route | Method | Roles |
|---|---|---|
| `/health/` (no `/api`) | GET | public |
| `auth/login/` · `auth/logout/` · `auth/me/` | POST · POST · GET | public · any · any |
| `warehouse/` (map + stats) · `pallets/` · `pallets/<id>/` · `activity/` · `shuttle/` | GET | all roles |
| `pallets/load/` | POST | technician, admin |
| `locations/<code>/unload/` | POST | technician, admin |
| `dashboard/` | GET | auditor, admin |
| `users/` · `users/<id>/` (PATCH, DELETE = remove access) · `users/<id>/reset-password/` | GET/POST · … | admin |

Status codes: `400` validation, `401` no/invalid/expired session, `403` role not allowed, `404`, `409` state conflict (`location_occupied`, `duplicate_pallet_number`, `duplicate_barcode`, `location_empty`, `pallet_changed`).

## Tests

```bash
python manage.py test warehouse      # 13 tests, uses a file-backed SQLite test DB
```
Covers the role matrix, load/unload rules, validation, DB-level double-booking protection, a 4-thread simultaneous-load race, user lifecycle (create → reset → remove → session killed), token expiry, history and seed idempotency. Last run: **13 passed**.

## Hosted deployment (differences from local)

Use `pip install -r requirements-deploy.txt`, set `DATABASE_URL` (Postgres), `DJANGO_DEBUG=0`, `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS` (the UI's HTTPS origin) and the six `EVAL_*` variables, then run `python manage.py migrate --noinput && python manage.py seed_demo` and serve with `gunicorn config.wsgi`. Free tiers sleep when idle, so the first request can take a while. The login throttle uses per-process memory, so it is per-worker on a multi-worker host.
