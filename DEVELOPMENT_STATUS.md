# Development Status

Legend: [x] complete, [~] partial, [ ] not started, [!] blocked

## Root / tooling
- [x] Monorepo scaffolding, package.json, .env.example, .gitignore
- [x] Development status tracking
- [x] README and documentation (architecture, database, API, methodology, deployment, security)
- [x] Render blueprint (`render.yaml`)

## Database (Supabase PostgreSQL)
- [x] Migrations for football, prediction, results, accumulator and admin tables
- [x] Basketball and 48-hour pool/strategy migration (`20260101000003_basketball_and_pool.sql`)
- [x] RLS policies and admin-only operations
- [x] Development seed data (clearly labelled)
- [x] Database documentation

## Prediction engine
- [x] Feature engineering
- [x] Expected goals model
- [x] Poisson and Dixon-Coles models
- [x] Market models (1X2, goals, BTTS, corners, cards, halves, football combos)
- [x] Basketball points model (moneyline, spread, totals, team points, combos)
- [x] Calibration and validation
- [x] Market grading (football and basketball)
- [x] Evidence gate (H2H/recent-form binomial p-value, Wilson lower bound)
- [x] Unit tests

## Providers & ingestion
- [x] Provider interface and adapters (API-Football, Sportmonks, Football-Data.org) with documented capabilities only
- [x] Basketball provider (API-Football v1 basketball)
- [x] Ingestion, prediction, grading and strategy scheduler jobs
- [x] Scheduling controls, emergency pause and auto-pause on repeated failures

## API
- [x] FastAPI app, configuration, security, schemas, services
- [x] /api/v1 endpoints (public, admin, accumulators, markets, strategy)
- [x] Backend tests

## Web application
- [x] Next.js App Router, Tailwind theme, shared components
- [x] Public pages (home, predictions, proven picks, 48h strategy, markets, accumulators, performance, methodology, pricing, auth)
- [x] Admin dashboard
- [x] SEO (metadata, sitemap, robots, structured data)
- [x] Frontend tests

## Deployment
- [x] Render blueprint and Dockerfiles
- [x] Deployment and security documentation
- [x] Integration / e2e test harness

## Verification
- [x] `python -m pytest services/api/tests packages/prediction_engine/tests workers/tests -q --tb=short` (92 passed)
- [x] `npm run typecheck`, `npm test`, `npm run lint`, `npm run build`

## Blocked / requires external configuration
- [!] Live provider API credentials (adapters implemented and tested with mocked responses)
- [!] Supabase project URL, keys and PostgreSQL connection string
- [~] SportyBet booking-code generation from saved evidence-backed accumulator selections; live upstream behavior and full test suite still need verification
