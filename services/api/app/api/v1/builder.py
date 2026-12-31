from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SessionLocal, get_session
from app.core.rate_limit import limiter
from app.services.booking_codes_service import create_code_from_pool
from app.services.strategy_service import run_strategy

router = APIRouter(prefix="/sporty-builder", tags=["sporty-builder"])
_pool_refresh_task: asyncio.Task | None = None


class GenerateSportyCodeRequest(BaseModel):
    target_odds: float = Field(default=5.0, ge=2, le=50)
    max_legs: int = Field(default=6, ge=2, le=10)
    sport: str = Field(default="all")
    include_basketball: bool = True
    shuffle: bool = False
    seed: int | None = None


@router.post("/generate")
@limiter.limit("15/minute")
async def generate_sporty_code(
    request: Request,
    payload: GenerateSportyCodeRequest,
    session: AsyncSession = Depends(get_session),
):
    """Create a SportyBet share code using only the current qualified 48h pool."""
    global _pool_refresh_task
    try:
        provider = getattr(request.app.state, "sportybet_provider", None)
        sport = (payload.sport or "all").lower()
        include_basketball = payload.include_basketball if sport == "all" else sport == "basketball"
        kwargs = {"target_odds": payload.target_odds, "max_legs": payload.max_legs, "sport": sport, "include_basketball": include_basketball, "shuffle": payload.shuffle, "seed": payload.seed}
        if provider is not None:
            kwargs["provider"] = provider
        try:
            result = await create_code_from_pool(session, **kwargs)
            if _pool_refresh_task is not None and _pool_refresh_task.done():
                _pool_refresh_task = None
            return result
        except ValueError as exc:
            if "No evidence-qualified selections are available" not in str(exc):
                raise
            # A first-time user should not need an admin refresh endpoint.
            # Refresh in the background so the request stays within the web
            # host's timeout; the builder retries on the next poll.
            if _pool_refresh_task is None:
                _pool_refresh_task = asyncio.create_task(_refresh_empty_pool())
            if not _pool_refresh_task.done():
                return JSONResponse(
                    status_code=202,
                    content={"status": "refreshing", "detail": "Refreshing the evidence pool. The builder will retry shortly."},
                    headers={"Retry-After": "10"},
                )
            try:
                _pool_refresh_task.result()
            except Exception as refresh_error:
                _pool_refresh_task = None
                raise HTTPException(
                    status_code=503,
                    detail="Pool refresh failed. Please retry shortly.",
                ) from refresh_error
            _pool_refresh_task = None
            return await create_code_from_pool(session, **kwargs)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


async def _refresh_empty_pool():
    async with SessionLocal() as refresh_session:
        return await run_strategy(refresh_session, refresh=True)
