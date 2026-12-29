# Deployment

## Two ways to host the frontend

- **GitHub Pages (static frontend only):** `.github/workflows/deploy-pages.yml` builds `apps/web` with `NEXT_EXPORT=1` (`output: "export"`) and publishes `apps/web/out`. All pages are client components, so this works, but the FastAPI API and worker **must still be hosted elsewhere** (Render via `render.yaml`) and `CORS_ORIGINS` on the API must include `https://<username>.github.io`.
- **Render (full app):** `render.yaml` deploys web (Next.js standalone), API and worker together.

## Services

- `web` (Next.js): public frontend, build `npm run build`, start `npm run start`.
- `api` (FastAPI): `uvicorn app.main:app --app-dir services/api --host 0.0.0.0 --port 8000`.
- `worker` (scheduler): `python workers/scheduler.py`.
- `supabase`: managed PostgreSQL, Auth and RLS. Apply migrations in `supabase/migrations/` in filename order, then `supabase/seed.sql` for development reference config only.

`render.yaml` provides a Render blueprint for web, API and worker services.

## Required environment variables

See `.env.example`. Key values:

- `DATABASE_URL` (async SQLAlchemy URL, e.g. `postgresql+asyncpg://...`)
- `SUPABASE_URL`, `SUPABASE_JWT_SECRET`, `SUPABASE_SERVICE_ROLE_KEY` (server-side only)
- `API_FOOTBALL_KEY` (used for football v3 and basketball v1), `SPORTMONKS_API_KEY`, `FOOTBALL_DATA_API_KEY`
- `NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`

Without provider credentials, ingestion gracefully reports unconfigured providers and the strategy runs only on stored fixtures. Without Supabase credentials, API tests run on SQLite in-memory fallback; do not deploy to production without the real database configured.

## Verification before deploy

```bash
python -m pytest services/api/tests packages/prediction_engine/tests workers/tests -q --tb=short
npm run typecheck
npm test
npm run lint
npm run build
```

The daily historical refresh job updates recent results used by the H2H and form evidence gate. The migration enables the `48h-pool-strategy` job every 30 minutes; confirm `/api/v1/strategy/status` reports the 48-hour horizon and healthy/thin/empty pool state after deployment.
