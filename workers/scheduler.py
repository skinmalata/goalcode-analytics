from __future__ import annotations

import asyncio
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

ROOT = Path(__file__).resolve().parents[2]
API = ROOT / "services" / "api"
for p in (str(API), str(ROOT / "packages")):
    if p not in sys.path:
        sys.path.insert(0, p)

from app import models
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.models.admin import AutomationJob, AutomationJobRun, SystemAlert, SystemSetting
from app.providers.registry import create_provider, get_default_provider
from app.services.grading_service import grade_completed_fixtures
from app.services.ingestion_service import run_ingestion
from app.services.prediction_service import run_prediction_pipeline
from app.services.strategy_service import run_strategy

configure_logging(settings.log_level)
logger = get_logger("workers")

engine = create_async_engine(settings.async_database_url, pool_pre_ping=True, echo=False)
session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def is_paused(session: AsyncSession) -> bool:
    row = (await session.execute(select(SystemSetting).where(SystemSetting.key == "emergency_pause"))).scalar_one_or_none()
    if row is None:
        return settings.emergency_pause
    if isinstance(row.value, dict):
        return bool(row.value.get("enabled", False))
    return bool(row.value)


async def acquire_job(session: AsyncSession, job_type: str) -> AutomationJob | None:
    job = (await session.execute(select(AutomationJob).where(AutomationJob.job_type == job_type))).scalar_one_or_none()
    if job is None or not job.enabled or job.consecutive_failures >= settings.job_max_consecutive_failures:
        return None
    if job.last_run_at is not None and (datetime.now(timezone.utc) - job.last_run_at.astimezone(timezone.utc)) < timedelta(minutes=job.interval_minutes):
        return None
    existing = (await session.execute(select(AutomationJobRun).where(
        AutomationJobRun.job_id == job.id, AutomationJobRun.status == "running"
    ))).scalar_one_or_none()
    if existing is not None:
        return None
    return job


async def ensure_strategy_job() -> None:
    """Keep schedule refresh enabled by default on deployments missing its seed row."""
    async with session_factory() as session:
        existing = (await session.execute(
            select(AutomationJob).where(AutomationJob.job_type == "strategy").limit(1)
        )).scalars().first()
        if existing is not None:
            return
        session.add(AutomationJob(
            name="48h-pool-strategy",
            job_type="strategy",
            enabled=True,
            schedule_cron="*/30 * * * *",
            interval_minutes=settings.pool_refresh_minutes,
        ))
        await session.commit()
        logger.info("strategy_refresh_job_created", interval_minutes=settings.pool_refresh_minutes)


async def execute_job(job_type: str) -> dict:
    async with session_factory() as session:
        if await is_paused(session):
            return {"job_type": job_type, "status": "paused"}
        job = await acquire_job(session, job_type)
        if job is None:
            return {"job_type": job_type, "status": "skipped"}
        now = datetime.now(timezone.utc)
        run = AutomationJobRun(id=str(uuid4()), job_id=job.id, status="running", started_at=now)
        session.add(run)
        await session.commit()
        try:
            if job_type == "ingestion":
                provider = get_default_provider()
                log = await run_ingestion(session, provider)
                processed = log.records_processed
            elif job_type == "predictions":
                result = await run_prediction_pipeline(session, auto_publish=False, triggered_by="scheduler")
                processed = result.predictions_created
            elif job_type == "grading":
                result = await grade_completed_fixtures(session)
                processed = result["predictions_graded"]
            elif job_type == "strategy":
                result = await run_strategy(session, refresh=True)
                processed = len(result.picks)
            elif job_type == "historical":
                log = await run_ingestion(session, create_provider("football-data-csv"))
                processed = log.records_processed
            else:
                raise ValueError(f"Unknown job type: {job_type}")
            run.status = "completed"
            run.records_processed = processed
            job.last_run_at = now
            job.consecutive_failures = 0
            logger.info("job_completed", job=job_type, processed=processed)
        except Exception as exc:
            run.status = "failed"
            run.error_message = str(exc)[:1000]
            job.consecutive_failures += 1
            if job.consecutive_failures >= settings.job_max_consecutive_failures:
                session.add(SystemAlert(severity="critical", source="scheduler",
                                        message=f"Job {job_type} failed {job.consecutive_failures} consecutive times; auto-paused"))
                job.enabled = False
            logger.exception("job_failed", job=job_type, error=str(exc))
        run.finished_at = datetime.now(timezone.utc)
        await session.commit()
        return {"job_type": job_type, "status": run.status, "processed": run.records_processed}


async def run_scheduler() -> None:
    logger.info("scheduler_started", interval_minutes=settings.scheduler_interval_minutes)
    try:
        await ensure_strategy_job()
    except Exception as exc:
        logger.exception("strategy_refresh_job_bootstrap_failed", error=str(exc))
    while True:
        try:
            for job_type in ("historical", "ingestion", "predictions", "grading", "strategy"):
                await execute_job(job_type)
        except Exception as exc:
            logger.exception("scheduler_loop_error", error=str(exc))
        await asyncio.sleep(settings.scheduler_interval_minutes * 60)


if __name__ == "__main__":
    asyncio.run(run_scheduler())
