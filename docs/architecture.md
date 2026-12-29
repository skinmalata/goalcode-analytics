# Architecture

GoalCode Analytics is a monorepo with five components:

- `apps/web`: Next.js 15 App Router frontend (public analytics, evidence-backed picks, 48-hour strategy view, accumulators, admin console).
- `services/api`: FastAPI service with SQLAlchemy 2 async ORM, Supabase JWT verification, provider adapters and background-aware services.
- `packages/prediction_engine`: independent statistical engine (football xG/Poisson/Dixon-Coles, basketball points distribution, market catalogs, grading, calibration, evidence gate).
- `workers`: asyncio scheduler that runs ingestion, prediction generation, grading and 48-hour pool strategy refresh with pause/failure guards.
- `supabase`: PostgreSQL schema, RLS policies and development seed data.

## Data flow

1. Provider adapters (`services/api/app/providers/`) fetch only documented capabilities from API-Football (football v3 and basketball v1), Sportmonks and Football-Data.org.
2. `ingestion_service` upserts competitions, teams, fixtures and historical results. `basketball_service` does the same for basketball competitions, teams, fixtures and head-to-head/recent game scores.
3. `prediction_service` and `basketball_service` generate market probabilities from features strictly available before kickoff, then apply `assess_evidence` using H2H evidence, recent-form evidence, or both, with binomial tests and Wilson lower bounds.
4. Only selections with fair odds 3.0–5.0, `p <= 0.05` and Wilson lower above 0.20 are marked `is_statistically_supported`.
5. The 48-hour strategy service evaluates pool health (minimum 3 qualified matches), rolling drawdown, manual pause and cap limits before publishing any picks. It records every rejection in `rejection_ledger` and halts rather than lowering evidence standards.
6. `grading_service` settles completed fixtures using market-specific grading (including pushes and combo conditions) and feeds calibration/ROI reporting.

## Key directories

| Path | Purpose |
| --- | --- |
| `packages/prediction_engine/evidence/selection.py` | Evidence gate, Wilson/binomial statistics, selection families |
| `packages/prediction_engine/markets/` | Football combo definitions, catalog, generators, grading |
| `packages/prediction_engine/basketball/` | Basketball catalog, points model, grading |
| `services/api/app/api/v1/` | Public, admin, accumulator, market and strategy endpoints |
| `services/api/app/services/strategy_service.py` | 48-hour pool health, guards, pick selection, rejection ledger |
| `supabase/migrations/` | Versioned PostgreSQL schema and RLS policies |

## Trust boundaries

- The frontend never holds the Supabase service-role key. All privileged operations go through FastAPI with Supabase JWT verification and admin role checks.
- RLS enforces public read of published predictions and admin-only writes.
- Provider keys and database credentials are environment variables on the API/worker services only.
