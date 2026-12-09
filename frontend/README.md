# Freelance Simulator: frontend

Nuxt 4 + `@nuxtjs/i18n` (locales `ru en es pt`, URL prefix strategy). The visual direction is in [DESIGN.md](DESIGN.md).

## Run

Node `^22.22.3 || ^24.15.0 || >=26` (Nuxt 4.6 and Vitest 5 do not support Node 25).

```bash
npm ci
npm run dev            # http://localhost:3000, proxies /api/v1/* to the backend
```

| Variable                     | Default                 | Meaning                                         |
|------------------------------|-------------------------|-------------------------------------------------|
| `NUXT_BACKEND_URL`           | `http://localhost:8000` | FastAPI backend behind the `/api/v1/*` proxy (runtime) |
| `NUXT_PUBLIC_I18N_BASE_URL`  | `http://localhost:3000` | Public origin for hreflang/canonical links      |
| `NUXT_PUBLIC_DEMO_LOGIN`     | `false`                 | Shows the "Try the demo" button (needs the backend in `ENV=dev`) |

For Google sign-in, the backend's `FRONTEND_URL` must point at this app. Google returns to the backend, the backend redirects to `/auth/google/callback`, and `server/routes/auth/google/callback.get.ts` forwards that to the localized callback page.

## Check

```bash
npm run check:locales  # the four locale files must be key-identical, with no blank messages
npm test               # check:locales + vitest (unit, Nuxt runtime, built-server e2e)
npm run typecheck      # vue-tsc, fetched through npx at a pinned version
npm run build
npm run ci             # all of the above
```
