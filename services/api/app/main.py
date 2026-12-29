import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.api.v1 import accumulators, admin, auth, booking_codes, builder, fixtures, health, markets, predictions, results, strategy
from app.core.config import settings
from app.core.database import Base, engine
from app.core.errors import AppError, app_error_handler, http_error_handler, provider_error_handler, unhandled_error_handler
from app.core.logging import configure_logging, get_logger
from app.core.rate_limit import limiter
from app.providers.base import ProviderError
from app.providers.registry import close_shared_sportybet_provider, get_shared_sportybet_provider
from app import models

configure_logging(settings.log_level)
logger = get_logger("app.main")

@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.app_env == "development" and settings.async_database_url.startswith("sqlite"):
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    scheduler_task = None
    schedule_warm_task = None
    if settings.football_data_provider == "sportybet":
        schedule_provider = get_shared_sportybet_provider()
        _app.state.sportybet_provider = schedule_provider
        # Warm the resolver in the background so the API remains responsive
        # while a cold process rebuilds its schedule cache.
        schedule_warm_task = asyncio.create_task(schedule_provider.get_event_index())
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
    if schedule_warm_task is not None and not schedule_warm_task.done():
        schedule_warm_task.cancel()
        await asyncio.gather(schedule_warm_task, return_exceptions=True)
    await close_shared_sportybet_provider()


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
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"] if settings.public_builder_only else ["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type"],
)

from starlette.exceptions import HTTPException as StarletteHTTPException
app.add_exception_handler(StarletteHTTPException, http_error_handler)


@app.get("/api", tags=["health"])
async def api_root():
    return {"name": "GoalCode Analytics API", "version": "1.0.0", "docs": "/docs"}


def register_api_routes(application: FastAPI, *, builder_only: bool) -> None:
    """Mount only the public product surface when running the standalone builder."""
    application.include_router(health.router)
    if builder_only:
        application.include_router(health.router, prefix="/api/v1")
        application.include_router(builder.router, prefix="/api/v1")
        return
    for module in (health, fixtures, predictions, markets, results, accumulators, admin, auth, strategy, booking_codes, builder):
        application.include_router(module.router, prefix="/api/v1")


register_api_routes(app, builder_only=settings.public_builder_only)
