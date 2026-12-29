import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.api.v1 import accumulators, admin, auth, booking_codes, fixtures, health, markets, predictions, results, strategy
from app.core.config import settings
from app.core.database import Base, engine
from app.core.errors import AppError, app_error_handler, http_error_handler, provider_error_handler, unhandled_error_handler
from app.core.logging import configure_logging, get_logger
from app.providers.base import ProviderError
from app import models

configure_logging(settings.log_level)
logger = get_logger("app.main")

limiter = Limiter(key_func=get_remote_address, default_limits=[f"{settings.rate_limit_per_minute}/minute"])

@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.app_env == "development" and settings.async_database_url.startswith("sqlite"):
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    scheduler_task = None
    if settings.run_scheduler_inline:
        from workers.scheduler import run_scheduler

        scheduler_task = asyncio.create_task(run_scheduler())
    logger.info("api_started", environment=settings.app_env)
    yield
    if scheduler_task is not None:
        scheduler_task.cancel()
        try:
            await scheduler_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    lifespan=lifespan,
    title="GoalCode Analytics API",
    version="1.0.0",
    description="Football and basketball evidence-gated prediction analytics API. Probabilities are statistical estimates, not guarantees.",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(ProviderError, provider_error_handler)
app.add_exception_handler(500, unhandled_error_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Secret"],
)

from starlette.exceptions import HTTPException as StarletteHTTPException
app.add_exception_handler(StarletteHTTPException, http_error_handler)


@app.get("/api", tags=["health"])
async def api_root():
    return {"name": "GoalCode Analytics API", "version": "1.0.0", "docs": "/docs"}


app.include_router(health.router)
for module in (health, fixtures, predictions, markets, results, accumulators, admin, auth, strategy, booking_codes):
    app.include_router(module.router, prefix="/api/v1")
