from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.rate_limit import limiter
from app.services.booking_codes_service import create_code_from_pool
from app.services.strategy_service import run_strategy

router = APIRouter(prefix="/sporty-builder", tags=["sporty-builder"])


class GenerateSportyCodeRequest(BaseModel):
    target_odds: float = Field(default=5.0, ge=2, le=50)
    max_legs: int = Field(default=6, ge=2, le=10)


@router.post("/generate")
@limiter.limit("5/minute")
async def generate_sporty_code(
    request: Request,
    payload: GenerateSportyCodeRequest,
    session: AsyncSession = Depends(get_session),
):
    """Create a SportyBet share code using only the current qualified 48h pool."""
    try:
        provider = getattr(request.app.state, "sportybet_provider", None)
        kwargs = {"target_odds": payload.target_odds, "max_legs": payload.max_legs}
        if provider is not None:
            kwargs["provider"] = provider
        try:
            return await create_code_from_pool(session, **kwargs)
        except ValueError as exc:
            if "No evidence-qualified selections are available" not in str(exc):
                raise
            # A first-time user should not need an admin refresh endpoint. The
            # builder warms its own evidence-gated pool once, then retries.
            await run_strategy(session, refresh=True)
            return await create_code_from_pool(session, **kwargs)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
