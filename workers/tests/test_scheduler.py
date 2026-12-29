from __future__ import annotations

import sys
from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4

import pytest
import pytest_asyncio

ROOT = Path(__file__).resolve().parents[2]
for p in (str(ROOT / "services" / "api"), str(ROOT), str(ROOT / "packages")):
    if p not in sys.path:
        sys.path.insert(0, p)

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine, AsyncSession
from app.core.database import Base
from app import models
from app.models.admin import AutomationJob, AutomationJobRun, SystemSetting
from workers import scheduler


@pytest_asyncio.fixture
async def worker_env():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    old_factory = scheduler.session_factory
    scheduler.session_factory = factory
    async with factory() as session:
        session.add(AutomationJob(id=str(uuid4()), name="ingestion", job_type="ingestion", enabled=True, interval_minutes=15))
        session.add(SystemSetting(key="emergency_pause", value={"enabled": False}))
        await session.commit()
    yield factory
    scheduler.session_factory = old_factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_pause_blocks_jobs(worker_env):
    async with worker_env() as s:
        row = (await s.execute(scheduler.select(SystemSetting).where(SystemSetting.key == "emergency_pause"))).scalar_one()
        row.value = {"enabled": True}
        await s.commit()
    result = await scheduler.execute_job("ingestion")
    assert result["status"] == "paused"


@pytest.mark.asyncio
async def test_duplicate_running_prevention(worker_env):
    async with worker_env() as s:
        job = (await s.execute(scheduler.select(AutomationJob).where(AutomationJob.job_type == "ingestion"))).scalar_one()
        s.add(AutomationJobRun(id=str(uuid4()), job_id=job.id, status="running", started_at=datetime.now(timezone.utc)))
        await s.commit()
    result = await scheduler.execute_job("ingestion")
    assert result["status"] == "skipped"


@pytest.mark.asyncio
async def test_strategy_job_runs_refresh(worker_env, monkeypatch):
    async with worker_env() as s:
        s.add(AutomationJob(id=str(uuid4()), name="strategy", job_type="strategy", enabled=True, interval_minutes=30))
        await s.commit()
    from types import SimpleNamespace

    async def fake_run_strategy(session, refresh=False):
        return SimpleNamespace(picks=[SimpleNamespace(market="BK_TOTAL_OVER_215.5")])

    monkeypatch.setattr(scheduler, "run_strategy", fake_run_strategy)
    result = await scheduler.execute_job("strategy")
    assert result["status"] == "completed"
    assert result["processed"] == 1


@pytest.mark.asyncio
async def test_scheduler_bootstraps_missing_strategy_job(worker_env):
    await scheduler.ensure_strategy_job()
    async with worker_env() as session:
        job = (await session.execute(
            scheduler.select(AutomationJob).where(AutomationJob.job_type == "strategy")
        )).scalars().one()
        assert job.name == "48h-pool-strategy"
        assert job.enabled is True


@pytest.mark.asyncio
async def test_scheduler_does_not_reenable_disabled_strategy_job(worker_env):
    async with worker_env() as session:
        session.add(AutomationJob(
            id=str(uuid4()), name="disabled-strategy", job_type="strategy",
            enabled=False, interval_minutes=30,
        ))
        await session.commit()

    await scheduler.ensure_strategy_job()
    async with worker_env() as session:
        jobs = (await session.execute(
            scheduler.select(AutomationJob).where(AutomationJob.job_type == "strategy")
        )).scalars().all()
        assert len(jobs) == 1
        assert jobs[0].enabled is False
