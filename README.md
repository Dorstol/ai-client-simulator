# Freelance Simulator

A training ground for junior web developers. A user picks an order from a feed of simulated
clients, negotiates price, deadline and scope in a chat with an LLM-played client, builds the site
for real (real-time deadline), delivers a public URL, and gets an automatic review: a headless
browser runs the order's hidden acceptance checklist, the LLM writes the client's review, and a
grade (checklist, communication, deadline) lands in a portfolio the user can publish. Everything
shown as a client, competitor or market signal is simulated and labelled so.

Orders come from a curated library (`backend/library/orders/*.yaml`), never generated per user.
The LLM is used for the client chat and exactly one review call per delivery; the hidden checklist
never reaches a chat prompt.

## Architecture

```
browser ──> frontend (Nuxt 4, Nitro server)
              │  /api/v1/* proxied to NUXT_BACKEND_URL (the backend has no CORS)
              ▼
            backend API (FastAPI, uvicorn src.main:app) ──┐
                                                          ├── PostgreSQL (data + job queue)
            worker (python -m src.worker) ────────────────┘
              │  client replies, agreed terms, lifecycle events, emails, reviews
              └─ delivery checks: one child process per check (Playwright + Chromium),
                 all browser traffic through an in-process egress proxy that blocks
                 private, loopback and metadata addresses
```

- **`backend/`**: FastAPI app, modules under `src/modules/<module>/`, Alembic migrations,
  the order library. Routes live under `/api/v1`; `GET /llms.txt` documents the whole API
  (authentication, error envelope, every operation) for LLM clients.
- **worker**: a single process polling the `jobs` table (database as the queue, retries with
  backoff, at most `MAX_CONCURRENT_JOBS` at once, review jobs capped at
  `CHECKER_MAX_CONCURRENCY`). On start it refuses insecure settings outside dev and runs a
  one-time Chromium launch self-check (a failure is logged as CRITICAL; reviews then retry until
  Chromium starts).
- **`frontend/`**: Nuxt 4 + `@nuxtjs/i18n` (`ru`, `en`, `es`, `pt`, URL prefix). Its Nitro server
  proxies `/api/v1/*` to the backend and forwards Google's callback to the localized page. See
  [frontend/README.md](frontend/README.md) and [frontend/DESIGN.md](frontend/DESIGN.md).

## Local development

Requirements: Docker (for PostgreSQL), Python 3.12+ with [uv](https://docs.astral.sh/uv/),
Node `^22.22.3 || ^24.15.0 || >=26` (Node 25 is not supported by Nuxt 4.6 / Vitest 5; Node 26 is
what the project is tested with).

```bash
# 1. Database (PostgreSQL 16 on 127.0.0.1:5433, user/password/db "freelance")
docker compose up -d db

# 2. Backend
cd backend
cp .env.example .env               # then set ENV=dev for local work (see below)
uv sync
uv run playwright install --with-deps chromium   # browser for delivery checks
uv run alembic upgrade head
uv run python -m src.cli.library_sync            # load backend/library/orders into the DB
uv run uvicorn src.main:app --reload --port 8000 # API on http://localhost:8000
uv run python -m src.worker                      # second terminal: the job worker

# 3. Frontend
cd ../frontend
npm ci
npm run dev                                      # http://localhost:3000
```

`.env.example` ships `ENV=prod`. With `ENV=prod` the API and the worker refuse to start while
`JWT_SECRET_KEY` is the default or `ANTHROPIC_API_KEY`, `GOOGLE_CLIENT_ID` or
`GOOGLE_CLIENT_SECRET` is empty. Set `ENV=dev` locally to relax that check; dev also registers
`POST /api/v1/billing/dev-upgrade` (any signed-in user can make themselves pro), so never use it on
a public server. Without an Anthropic key the worker cannot produce client replies or reviews
(those jobs retry and then fail); the rest of the app works.

`library_sync` takes an optional directory (default `backend/library/orders`) and
`--allow-empty`; it inserts, updates and deactivates library orders to match the YAML files.

## Configuration

Backend settings are read from `backend/.env` (or the environment) by `src/core/config.py`.

| Variable | Default | Meaning |
|---|---|---|
| `ENV` | `prod` | `dev` relaxes the startup secret check and enables the dev-upgrade route |
| `POSTGRES_HOST` / `POSTGRES_PORT` | `localhost` / `5433` | Database server |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | `freelance` ×3 | Database credentials and name |
| `POSTGRES_TEST_DB` | `freelance_test` | Database the test suite creates and resets |
| `ANTHROPIC_API_KEY` | empty | Required outside dev |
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
| `CHECKER_CHROMIUM_SANDBOX` | `true` | Chromium's own sandbox; `false` only where it cannot start (see below) |

Frontend (runtime, Nitro):

| Variable | Default | Meaning |
|---|---|---|
| `NUXT_BACKEND_URL` | `http://localhost:8000` | Backend behind the `/api/v1/*` proxy |
| `NUXT_PUBLIC_I18N_BASE_URL` | `http://localhost:3000` | Public origin for hreflang/canonical links; set it in production |

### Google sign-in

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

## Delivery checker

Each review runs the order's automatic checks in a child process (`src.modules.delivery.checker_child`)
with Playwright and Chromium: scrubbed environment, its own process group (killed after every
check), a bounded JSON result, a Playwright message-size guard, and all browser traffic through an
egress proxy in the worker that only allows public addresses on ports 80/443.

- **Install the browser** on the worker host: `uv run playwright install --with-deps chromium`.
- **Sandbox**: Chromium's sandbox is on by default and does not start as root or in containers
  without user namespaces. Run the worker as a non-root user; only where the sandbox still cannot
  start (for example an unprivileged container), set `CHECKER_CHROMIUM_SANDBOX=false` and rely on
  the container boundary. The startup self-check logs CRITICAL when Chromium cannot launch with
  the configured setting.
- **Memory**: `CHECKER_MEMORY_LIMIT_MB` (RLIMIT_DATA) is enforced on Linux only and covers the
  child's Python, not Node or Chromium (those have heap flags, the timeout and the process-group
  kill). Run the worker in a cgroup with a memory limit (for example `mem_limit: 3g` in Docker
  Compose, or `MemoryMax=` in systemd) sized for `CHECKER_MAX_CONCURRENCY` browsers; the checker
  processes set `oom_score_adj=1000`, so the kernel kills a check before the worker.
- **Server's own IPs**: put the server's public addresses into `CHECKER_DENY_IPS`, otherwise a
  delivered URL that resolves to the server could reach its public ports through the checker.
- **Lighthouse** scores are optional: they appear only when `npx --no-install lighthouse` works
  on the worker host (for example `npm i -g lighthouse`); otherwise they stay empty.
- A check that cannot run at all (no Chromium, child cannot start, anomalous result) is not graded:
  the review job retries with backoff and, when retries are exhausted, fails with an ERROR log.

## Deploying

There are no Dockerfiles or CI pipelines in this repository yet; a deployment runs the three
processes above next to PostgreSQL.

Checklist:

- [ ] `ENV=prod`, a long random `JWT_SECRET_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_CLIENT_ID`,
      `GOOGLE_CLIENT_SECRET` (the API and the worker refuse to start otherwise).
- [ ] `FRONTEND_URL`, `GOOGLE_REDIRECT_URI` (registered in Google), `NUXT_BACKEND_URL`,
      `NUXT_PUBLIC_I18N_BASE_URL` set to the public URLs; HTTPS in front of everything.
- [ ] PostgreSQL credentials changed from the defaults and the port not exposed publicly
      (`docker-compose.yml` binds it to `127.0.0.1` only).
- [ ] `uv run alembic upgrade head` and `uv run python -m src.cli.library_sync` on every release.
- [ ] Worker: non-root user, Chromium installed, memory-limited cgroup, `CHECKER_DENY_IPS` with the
      server's public IPs, and the startup log shows "Delivery checker self-check passed".
- [ ] Reverse proxy: cap request bodies (for example `client_max_body_size 1m;` in nginx); the API
      itself does not limit body size. Forward `/api/v1/*` either to the frontend (which proxies) or
      directly to the backend.
- [ ] SMTP settings and `EMAIL_ENABLED=true` if emails should go out.
- [ ] Alert on worker log lines at ERROR ("Job failed, retries exhausted") and CRITICAL (checker
      self-check), or wire `Worker(on_exhausted=...)`.
- [ ] Review the draft orders in `backend/library/orders/` before launch.

## Tests

```bash
# backend (needs the database from docker compose; creates and resets POSTGRES_TEST_DB)
cd backend
uv run pytest tests/                 # unit + integration (real Chromium for delivery tests)
uv run ruff check . && uv run ruff format --check .
uv run mypy . && uv run pyright
uv run alembic check                 # against a scratch database, never a shared one

# frontend
cd frontend
npm test                             # locale key check + vitest
npm run typecheck
npm run build
```

Where Chromium's sandbox cannot start (for example in a container), run the backend tests with
`CHECKER_TEST_CHROMIUM_SANDBOX=false`.
