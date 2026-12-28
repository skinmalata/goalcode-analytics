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
"# -goalcode-analytics" 
