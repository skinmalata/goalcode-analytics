# GoalCode Analytics

Evidence-gated football and basketball prediction and analytics platform with a rolling 48-hour pool and fail-safe strategy. Monorepo containing a Next.js web application, a FastAPI service, an independent statistical prediction engine, worker processes and Supabase PostgreSQL migrations.

See [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) for implementation status and [docs/](docs/) for architecture, database, API, methodology, deployment and security documentation.

## Quick start

```bash
cp .env.example .env
npm install
npm run dev
```

Backend:

```bash
pip install -r services/api/requirements.txt
uvicorn app.main:app --app-dir services/api --reload --port 8000
```

Tests:

```bash
npm run python:test
npm test
```
# Sporty Builder standalone app

The focused SportyBet builder lives in `apps/sporty-builder`. It creates a SportyBet share code from the published, statistically supported football selections in the rolling 48-hour pool. A selection qualifies through significant H2H evidence, recent-form evidence, or both. The API verifies each selected fixture and market against SportyBet's current lite schedule before it requests a code.

Run the API and standalone builder separately:

```powershell
cd services/api
uvicorn app.main:app --reload --port 8000
```

```powershell
npm run builder:dev
```

Open `http://localhost:3001`. Set `NEXT_PUBLIC_API_URL` to the API URL for another environment and add the builder origin to `CORS_ORIGINS` in the API environment. Code generation is limited to five requests per minute per client IP. The returned code does not place a wager.
