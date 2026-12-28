# API

Base path: `/api/v1`. Interactive docs: `/docs` and `/openapi.json`.

Authentication uses Supabase JWTs via `Authorization: Bearer <token>`. Admin endpoints require the `admin` role claim; tests may supply `x-test-role: admin`.

## Public endpoints

| Endpoint | Description |
| --- | --- |
| `GET /health` | Service and database health |
| `GET /predictions` | Football predictions with filters `published_only`, `evidence_only`, `target_odds_min`, `target_odds_max`, `selection_family`, `limit` |
| `GET /predictions/{id}` | Single prediction |
| `GET /predictions/performance` | Brier, log loss, calibration and ROI |
| `GET /fixtures`, `/teams`, `/leagues` | Reference data |
| `GET /markets`, `/markets/{market}` | Supported football and basketball market specs (`BK_*`) |
| `GET /accumulators` | Accumulator listings |
| `POST /accumulators` | Build accumulator from published predictions |
| `GET /strategy/status` | Guard configuration and rolling 48-hour pool status |
| `GET /strategy/picks` | Latest strategy run, enriched picks and rejection ledger |

## Admin endpoints

| Endpoint | Description |
| --- | --- |
| `POST /admin/ingestion/run` | Trigger provider ingestion |
| `POST /admin/predictions/generate` | Generate football predictions for scheduled fixtures inside the 48-hour pool |
| `POST /admin/predictions/publish` | Publish only evidence-supported picks in the 3–5 fair odds band |
| `POST /admin/grading/run` | Grade completed fixtures |
| `GET/POST /admin/providers`, `GET/POST /admin/model-versions`, `GET/PATCH /admin/settings` | Configuration |
| `GET /admin/alerts`, `GET /admin/audit-logs`, `POST /admin/pause` | Monitoring and emergency pause |
| `POST /strategy/run` | Run 48-hour strategy (`{"refresh": true}` refreshes pool before selection) |
| `PATCH /strategy/guard` | Tune guards; `pool_hours_max` cannot exceed 48 |

## Strategy response shape

`GET /strategy/status` returns `guards` and `pool` (horizon hours, football/basketball fixture counts, fresh fixtures, qualified fixtures/picks, `healthy`/`thin`/`empty`, reason).

`GET /strategy/picks` and `POST /strategy/run` return `run_id`, `guards_active`, `halted_reason`, `candidates_checked`, `picks` (with `match_label`, `competition`, `kickoff_at`, `fair_odds`, evidence fields) and `rejection_ledger`.

## Evidence gating

`POST /admin/predictions/publish` rejects any prediction lacking `is_statistically_supported` or outside `target_odds_min`/`target_odds_max`. Selection families are validated against the catalog; unsupported markets are rejected explicitly.
