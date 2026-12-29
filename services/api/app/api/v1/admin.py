from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import SessionLocal, get_session
from app.core.errors import ConflictError, NotFoundError
from app.models.admin import AuditLog, AutomationJob, AutomationJobRun, SystemAlert, SystemSetting
from app.models.football import DataProvider, Fixture, ProviderSyncLog
from app.models.predictions import ModelVersion, Prediction, PredictionRun
from app.models.results import PredictionResult
from app.providers.registry import configured_provider_slugs, create_provider, get_default_provider
from app.schemas.admin import DashboardOut, JobOut, ProviderConfigOut, SettingsPatch
from app.schemas.predictions import PublishRequest
from app.security.auth import AuthContext, record_audit, require_admin
from app.services.grading_service import grade_completed_fixtures
from app.services.ingestion_service import run_ingestion
from app.services.prediction_service import run_prediction_pipeline

router = APIRouter(prefix="/admin", tags=["admin"])


async def _paused(session: AsyncSession) -> bool:
    row = (await session.execute(select(SystemSetting).where(SystemSetting.key == "emergency_pause"))).scalar_one_or_none()
    if row is not None:
        if isinstance(row.value, dict):
            return bool(row.value.get("enabled", False))
        return bool(row.value)
    return settings.emergency_pause


@router.get("/dashboard", response_model=DashboardOut)
async def dashboard(auth: AuthContext = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    fixtures_total = (await session.execute(select(func.count()).select_from(Fixture))).scalar_one()
    upcoming = (await session.execute(select(func.count()).select_from(Fixture).where(Fixture.status == "scheduled"))).scalar_one()
    published = (await session.execute(select(func.count()).select_from(Prediction).where(Prediction.is_published.is_(True)))).scalar_one()
    graded = (await session.execute(select(func.count()).select_from(PredictionResult))).scalar_one()
    jobs = [JobOut.model_validate(j).model_dump(mode="json") for j in (await session.execute(select(AutomationJob).order_by(AutomationJob.name))).scalars()]
    alerts = (await session.execute(select(SystemAlert).where(SystemAlert.is_resolved.is_(False)).order_by(SystemAlert.created_at.desc()).limit(10))).scalars()
    return DashboardOut(
        fixtures_total=fixtures_total, upcoming_fixtures=upcoming, published_predictions=published,
        graded_predictions=graded, active_providers=configured_provider_slugs(),
        emergency_pause=await _paused(session), jobs=jobs,
        recent_alerts=[{"id": str(a.id), "severity": a.severity, "message": a.message, "created_at": a.created_at.isoformat()} for a in alerts],
    )


@router.get("/jobs", response_model=list[JobOut])
async def list_jobs(_auth: AuthContext = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    return [JobOut.model_validate(j) for j in (await session.execute(select(AutomationJob).order_by(AutomationJob.name))).scalars()]


@router.get("/jobs/runs")
async def list_job_runs(_auth: AuthContext = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(AutomationJobRun).order_by(AutomationJobRun.started_at.desc()).limit(50))).scalars()
    return [{"id": str(r.id), "job_id": str(r.job_id), "status": r.status, "started_at": r.started_at,
             "finished_at": r.finished_at, "records_processed": r.records_processed, "error_message": r.error_message} for r in rows]


@router.post("/jobs/{job_id}/run")
async def run_job(
    job_id: str,
    request: Request,
    auth: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    if await _paused(session):
        raise ConflictError("System is paused; enable automation before running jobs")
    job = (await session.execute(select(AutomationJob).where(AutomationJob.id == job_id))).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Job not found")
    run = AutomationJobRun(id=str(uuid4()), job_id=job.id, status="running", started_at=datetime.now(timezone.utc))
    session.add(run)
    await session.commit()
    try:
        if job.job_type == "predictions":
            result = await run_prediction_pipeline(session, auto_publish=False, triggered_by="admin")
            processed = result.predictions_created
        elif job.job_type == "grading":
            result = await grade_completed_fixtures(session)
            processed = result["predictions_graded"]
        else:
            provider = get_default_provider()
            log = await run_ingestion(session, provider)
            processed = log.records_processed
        run.status = "completed"
        run.records_processed = processed
        job.last_run_at = datetime.now(timezone.utc)
        job.consecutive_failures = 0
    except Exception as exc:
        run.status = "failed"
        run.error_message = str(exc)[:1000]
        job.consecutive_failures += 1
    run.finished_at = datetime.now(timezone.utc)
    await record_audit(session, auth=auth, action=f"job.run.{job.job_type}", resource_type="automation_job",
                       resource_id=str(job.id), details={"status": run.status, "processed": run.records_processed}, request=request)
    return {"job_id": str(job.id), "status": run.status, "records_processed": run.records_processed, "error_message": run.error_message}


@router.patch("/settings")
async def update_settings(
    payload: SettingsPatch,
    request: Request,
    auth: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    updates = payload.model_dump(exclude_none=True)
    job_flags = {key: value for key, value in updates.items() if key.endswith("_enabled")}
    for key, value in updates.items():
        if key.endswith("_enabled"):
            continue
        if isinstance(value, bool):
            value = {"enabled": value}
        row = (await session.execute(select(SystemSetting).where(SystemSetting.key == key))).scalar_one_or_none()
        if row is None:
            session.add(SystemSetting(key=key, value=value, updated_by=auth.user_id))
        else:
            row.value = value
            row.updated_by = auth.user_id
    for key, enabled in job_flags.items():
        job_type = key.removesuffix("_enabled")
        rows = (await session.execute(select(AutomationJob).where(AutomationJob.job_type == job_type))).scalars()
        for job in rows:
            job.enabled = enabled
    await session.commit()
    await record_audit(session, auth=auth, action="settings.update", resource_type="system_settings",
                       details={k: "[REDACTED]" if "secret" in k or "key" in k else v for k, v in updates.items()}, request=request)
    return {"updated": updates}


@router.post("/predictions/publish")
async def publish_predictions(
    payload: PublishRequest,
    request: Request,
    auth: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    rows = (await session.execute(select(Prediction).where(Prediction.id.in_(payload.prediction_ids)))).scalars().all()
    if len(rows) != len(payload.prediction_ids):
        raise NotFoundError("One or more predictions were not found")
    now = datetime.now(timezone.utc)
    for prediction in rows:
        if prediction.calibrated_probability < settings.prediction_min_probability:
            raise ConflictError(f"Prediction {prediction.id} is below the publishing threshold")
        if not prediction.is_statistically_supported or not (settings.target_odds_min <= prediction.fair_odds <= settings.target_odds_max):
            raise ConflictError(f"Prediction {prediction.id} lacks significant H2H/form evidence or is outside the 3–5 odds band")
        prediction.is_published = True
        prediction.published_at = now
    await session.commit()
    await record_audit(session, auth=auth, action="predictions.publish", resource_type="prediction",
                       details={"count": len(rows)}, request=request)
    return {"published": len(rows)}


@router.post("/predictions/generate")
async def trigger_predictions(request: Request, auth: AuthContext = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    if await _paused(session):
        raise ConflictError("System is paused")
    run = await run_prediction_pipeline(session, auto_publish=False, triggered_by="admin")
    await record_audit(session, auth=auth, action="predictions.generate", resource_type="prediction_run",
                       resource_id=str(run.id), details={"created": run.predictions_created}, request=request)
    return {"run_id": str(run.id), "created": run.predictions_created, "rejected": run.predictions_rejected}


async def _background_ingestion(provider_slug: str | None, actor_id: str | None) -> None:
    async with SessionLocal() as session:
        provider = create_provider(provider_slug) if provider_slug else get_default_provider()
        try:
            log = await run_ingestion(session, provider)
            session.add(AuditLog(actor_id=actor_id, action="ingestion.run.background", resource_type="provider_sync_log",
                                 resource_id=str(log.id), details={"provider": provider.slug, "status": log.status, "processed": log.records_processed}))
            await session.commit()
        except Exception as exc:
            session.add(SystemAlert(severity="warning", source="admin", message=f"Background ingestion failed ({provider.slug}): {str(exc)[:400]}"))
            await session.commit()


@router.post("/ingestion/run")
async def trigger_ingestion(
    request: Request,
    background: BackgroundTasks,
    provider_slug: str | None = None,
    auth: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    if await _paused(session):
        raise ConflictError("System is paused")
    provider = create_provider(provider_slug) if provider_slug else get_default_provider()
    background.add_task(_background_ingestion, provider.slug, str(auth.user_id) if auth.user_id else None)
    await record_audit(session, auth=auth, action="ingestion.run.requested", resource_type="data_provider",
                       resource_id=provider.slug, details={"provider": provider.slug}, request=request)
    return {"provider": provider.name, "status": "started", "records_processed": 0}


@router.post("/results/grade")
async def trigger_grading(request: Request, auth: AuthContext = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    if await _paused(session):
        raise ConflictError("System is paused")
    result = await grade_completed_fixtures(session)
    await record_audit(session, auth=auth, action="results.grade", details=result, request=request)
    return result


@router.post("/system/pause")
async def set_pause(
    paused: bool,
    request: Request,
    auth: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    row = (await session.execute(select(SystemSetting).where(SystemSetting.key == "emergency_pause"))).scalar_one_or_none()
    if row is None:
        session.add(SystemSetting(key="emergency_pause", value={"enabled": paused}, description="Global emergency pause", updated_by=auth.user_id))
    else:
        row.value = {"enabled": paused}
        row.updated_by = auth.user_id
    for job in (await session.execute(select(AutomationJob))).scalars():
        job.enabled = not paused
    if paused:
        session.add(SystemAlert(severity="critical", source="admin", message=f"Emergency pause enabled by {auth.user_id}"))
    await session.commit()
    await record_audit(session, auth=auth, action="system.pause", details={"paused": paused}, request=request)
    return {"emergency_pause": paused}


@router.get("/providers", response_model=list[ProviderConfigOut])
async def list_providers(_auth: AuthContext = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(DataProvider).order_by(DataProvider.name))).scalars()
    configured = set(configured_provider_slugs())
    return [ProviderConfigOut(
        slug=r.slug, name=r.name, base_url=r.base_url, is_active=r.is_active,
        credentials_configured=r.slug in configured, api_key_env_var=r.api_key_env_var,
        capabilities=[k for k, v in (r.capabilities or {}).items() if v],
        freshness_threshold_minutes=r.freshness_threshold_minutes,
        rate_limit_per_minute=r.rate_limit_per_minute,
    ) for r in rows]


@router.patch("/providers/{slug}")
async def update_provider(
    slug: str,
    is_active: bool | None = None,
    rate_limit_per_minute: int | None = None,
    freshness_threshold_minutes: int | None = None,
    request: Request = None,
    auth: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    row = (await session.execute(select(DataProvider).where(DataProvider.slug == slug))).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Provider not found")
    if is_active is not None:
        row.is_active = is_active
    if rate_limit_per_minute is not None:
        row.rate_limit_per_minute = rate_limit_per_minute
    if freshness_threshold_minutes is not None:
        row.freshness_threshold_minutes = freshness_threshold_minutes
    await session.commit()
    await record_audit(session, auth=auth, action="provider.update", resource_type="data_provider", resource_id=slug,
                       details={"is_active": is_active, "rate_limit_per_minute": rate_limit_per_minute}, request=request)
    return {"slug": slug, "is_active": row.is_active}


@router.get("/models")
async def list_models(_auth: AuthContext = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(ModelVersion).order_by(ModelVersion.created_at.desc()))).scalars()
    return [{"id": str(m.id), "version": m.version, "name": m.name, "algorithm": m.algorithm,
             "is_active": m.is_active, "is_calibrated": m.is_calibrated, "config": m.config} for m in rows]


@router.post("/models/{model_id}/activate")
async def activate_model(model_id: str, request: Request, auth: AuthContext = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    row = (await session.execute(select(ModelVersion).where(ModelVersion.id == model_id))).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Model version not found")
    for model in (await session.execute(select(ModelVersion))).scalars():
        model.is_active = str(model.id) == str(model_id)
    await session.commit()
    await record_audit(session, auth=auth, action="model.activate", resource_type="model_version", resource_id=model_id, request=request)
    return {"active_model_version": row.version}


@router.get("/sync-logs")
async def sync_logs(_auth: AuthContext = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(ProviderSyncLog).order_by(ProviderSyncLog.started_at.desc()).limit(50))).scalars()
    return [{"id": str(r.id), "provider_id": str(r.provider_id), "job_name": r.job_name, "status": r.status,
             "records_processed": r.records_processed, "records_created": r.records_created,
             "error_message": r.error_message, "started_at": r.started_at, "finished_at": r.finished_at} for r in rows]


@router.get("/audit-logs")
async def audit_logs(_auth: AuthContext = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(100))).scalars()
    return [{"id": str(r.id), "action": r.action, "resource_type": r.resource_type, "resource_id": r.resource_id,
             "details": r.details, "created_at": r.created_at} for r in rows]
