from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.rate_limit import limiter
from app.services.booking_codes_service import create_code_from_pool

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
        return await create_code_from_pool(
            session,
            target_odds=payload.target_odds,
            max_legs=payload.max_legs,
            **({"provider": provider} if provider is not None else {}),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
