# Deploying

The repository has Dockerfiles for the backend and the frontend and a demo compose file, but the
demo runs with `ENV=dev`, a fixed JWT secret and the demo sign-in: it is not a production setup. A
deployment runs the API, the worker and the frontend next to PostgreSQL, with the settings from
[configuration](configuration.md).

## Checklist

- [ ] `ENV=prod`, a long random `JWT_SECRET_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_CLIENT_ID`,
      `GOOGLE_CLIENT_SECRET` (the API and the worker refuse to start otherwise).
- [ ] `NUXT_PUBLIC_DEMO_LOGIN` unset or `false`.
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

## Delivery checker on a server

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
