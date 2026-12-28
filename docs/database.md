# Database

PostgreSQL (Supabase) schema is managed by ordered SQL migrations in `supabase/migrations/`.

| Migration | Scope |
| --- | --- |
| `20260101000000_initial_schema.sql` | 39 core tables: providers, countries, competitions, teams, fixtures, statistics, features, prediction runs/predictions, results, accumulators, bookings, subscriptions, admin jobs, settings, audit logs |
| `20260101000001_rls_policies.sql` | RLS enablement, `public.gc_current_role()`, `public.gc_is_admin()`, public read of published data, admin write policies |
| `20260101000002_evidence_selection.sql` | Evidence columns/indexes on `public.predictions` |
| `20260101000003_basketball_and_pool.sql` | `fixtures.sport`, basketball tables, strategy guard/run/pick tables, `strategy` automation job type |

`supabase/seed.sql` is development reference configuration only. It inserts providers, a model version, disabled automation jobs, settings and the manual booking notice. It does **not** insert fixtures, scores, predictions or graded results.

## Evidence fields on prediction tables

Both `public.predictions` and `public.basketball_predictions` store:

- `selection_family`, `is_statistically_supported`, `evidence_sources` (`h2h`, `recent_form`), `evidence_detail` (hit rates, sample sizes, Wilson lower bounds, p-values, reason), `confidence`, `fair_odds`, `calibrated_probability`, `model_version_id`, `feature_snapshot`.
- `is_published` for public visibility under RLS.

## 48-hour pool and strategy tables

- `strategy_guards`: per-sport guard configuration; `pool_hours_max` is hard-capped at 48 via API and scheduler.
- `strategy_runs`: pool horizon, pool size, candidates checked, picks selected, `guards_active`, `halted_reason`, `rejection_ledger`.
- `strategy_picks`: selected picks with sport, fixture id, market, selection, fair odds, family, evidence and rank.

## Datetime convention

New pool/basketball/strategy code standardises on naive UTC for database storage and comparisons; API responses convert to aware ISO strings for display. All historical matches used for evidence must have `played_at < kickoff_at`.

## Local tests

API tests run against an in-memory SQLite fallback using `aiosqlite` when `DATABASE_URL` is not configured, creating all ORM tables via `Base.metadata.create_all`.
