# Configuration

Backend settings are read from `backend/.env` (or the environment) by
[`backend/src/core/config.py`](../backend/src/core/config.py). The demo
([`docker-compose.demo.yml`](../docker-compose.demo.yml)) sets them for you; this page is for running
the processes yourself.

## Backend

| Variable | Default | Meaning |
|---|---|---|
| `ENV` | `prod` | `dev` relaxes the startup secret check and enables the dev-only routes (demo sign-in, dev upgrade) |
| `POSTGRES_HOST` / `POSTGRES_PORT` | `localhost` / `5433` | Database server |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | `freelance` ×3 | Database credentials and name |
| `POSTGRES_TEST_DB` | `freelance_test` | Database the test suite creates and resets |
| `ANTHROPIC_API_KEY` | empty | Required outside dev |
| `ANTHROPIC_BASE_URL` | Anthropic API | Read by the Anthropic SDK; the demo points it at the stand-in |
| `LLM_MODEL` | `claude-haiku-5-5` | Model for the client chat and the review |
| `MAX_CHAT_MESSAGES` | `60` | User messages per order |
| `CLIENT_REPLY_MIN_DELAY_SECONDS` / `..._MAX_...` | `15` / `1800` | Bounds of the simulated client's reply delay |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | empty | Google OAuth client; required outside dev |
| `GOOGLE_REDIRECT_URI` | `http://localhost:8000/api/v1/auth/google/callback` | Must be registered in the Google console; see below |
| `FRONTEND_URL` | `http://localhost:3000` | Public frontend origin: OAuth redirect target and links in emails |
| `JWT_SECRET_KEY` | `change-me-in-production` | Signs access/refresh tokens; required (non-default) outside dev |
| `JWT_ALGORITHM` | `HS256` | |
| `ACCESS_TOKEN_EXPIRE_MINUTES` / `REFRESH_TOKEN_EXPIRE_DAYS` | `60` / `30` | Token lifetimes |
| `EMAIL_ENABLED` | `false` | Send notification emails through SMTP |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_FROM` / `SMTP_USE_TLS` | `localhost` / `587` / … / `true` | SMTP server |
| `JOB_PROCESSOR_POLL_INTERVAL` | `0.1` | Seconds between polls of the job queue |
| `MAX_CONCURRENT_JOBS` | `10` | Jobs the worker runs at once |
| `JOB_RETRY_INTERVALS` | `10,30,60,120,240,240,240,240,240,240` | Backoff per retry (seconds); its length is the attempt count |
| `MAX_PARALLEL_ORDERS` | `3` | Open orders per user |
| `PLAN_LIMITS` | `{"free": 3, "pro": 20}` | Applications per calendar month (UTC) by plan |
| `CLIENT_PATIENCE_HOURS` | `24` | Silence after which the client picks a competitor |
| `LATE_GRACE_HOURS` | `48` | Late delivery window after the deadline |
| `CHECKER_DENY_IPS` | empty | Extra IPs/CIDRs the checker must never reach; **on a server, list its own public IPv4 and IPv6 addresses** |
| `CHECKER_TIMEOUT_SECONDS` | `90` | Wall-clock limit of one check; the child's whole process tree is killed after it |
| `CHECKER_MAX_CONCURRENCY` | `2` | Checks (Chromium instances) at once per worker process |
| `CHECKER_MEMORY_LIMIT_MB` | `1024` | Data-segment cap of the checker child's Python; enforced on Linux only |
| `CHECKER_CHROMIUM_SANDBOX` | `true` | Chromium's own sandbox; `false` only where it cannot start (see [deploying](deploying.md)) |

With `ENV=prod` the API and the worker refuse to start while `JWT_SECRET_KEY` is the default or
`ANTHROPIC_API_KEY`, `GOOGLE_CLIENT_ID` or `GOOGLE_CLIENT_SECRET` is empty. `ENV=dev` relaxes that
check and registers `POST /api/v1/auth/demo` (signs in a shared demo account) and
`POST /api/v1/billing/dev-upgrade` (any signed-in user can make themselves pro), so never use it on
a public server. Without an Anthropic key the worker cannot produce client replies or reviews
(those jobs retry and then fail); the rest of the app works.

## Frontend (runtime, Nitro)

| Variable | Default | Meaning |
|---|---|---|
| `NUXT_BACKEND_URL` | `http://localhost:8000` | Backend behind the `/api/v1/*` proxy |
| `NUXT_PUBLIC_I18N_BASE_URL` | `http://localhost:3000` | Public origin for hreflang/canonical links; set it in production |
| `NUXT_PUBLIC_DEMO_LOGIN` | `false` | Shows the "Try the demo" button; the backend must run with `ENV=dev` |

## Running without Docker

Requirements: Docker (for PostgreSQL), Python 3.12+ with [uv](https://docs.astral.sh/uv/),
Node `^22.22.3 || ^24.15.0 || >=26` (Node 25 is not supported by Nuxt 4.6 / Vitest 5; Node 26 is
what the project is tested with).

```bash
# 1. Database (PostgreSQL 16 on 127.0.0.1:5433, user/password/db "freelance")
docker compose up -d db

# 2. Backend
cd backend
cp .env.example .env               # then set ENV=dev for local work
uv sync
uv run playwright install --with-deps chromium   # browser for delivery checks
uv run alembic upgrade head
uv run python -m src.cli.library_sync            # load backend/library/orders into the DB
uv run uvicorn src.main:app --reload --port 8000 # API on http://localhost:8000
uv run python -m src.worker                      # second terminal: the job worker

# 3. Frontend
cd ../frontend
npm ci
NUXT_PUBLIC_DEMO_LOGIN=true npm run dev          # http://localhost:3000
```

`library_sync` takes an optional directory (default `backend/library/orders`) and
`--allow-empty`; it inserts, updates and deactivates library orders to match the YAML files.

## Google sign-in

1. The frontend asks `GET /api/v1/auth/google/login?state=<random>` for the Google URL.
2. Google redirects to `GOOGLE_REDIRECT_URI`, the backend's `GET /api/v1/auth/google/callback`.
   Because the frontend proxies `/api/v1`, this can be the frontend origin:
   `GOOGLE_REDIRECT_URI={FRONTEND_URL}/api/v1/auth/google/callback` (or the backend's own public
   URL if it is exposed directly). Register exactly this URI in the Google console.
3. The backend redirects to `{FRONTEND_URL}/auth/google/callback?code=…&state=…` (or `error=…`);
   the Nitro route forwards that to the localized callback page, which checks `state` against the
   one it stored in `sessionStorage`, removes the code from the URL and exchanges it with
   `POST /api/v1/auth/google/callback`.

Users are identified by their Google account id; Google must report the email as verified.
