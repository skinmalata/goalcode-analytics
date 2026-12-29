from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.security.auth import AuthContext, require_admin
from app.services.booking_codes_service import (
    SportyBetBookingClient,
    create_code_from_strategy,
)

router = APIRouter(prefix="/booking-codes", tags=["booking-codes"])


class CreateCodeRequest(BaseModel):
    selections: list[dict[str, Any]] | None = Field(default=None, max_length=25)
    limit: int = Field(default=12, ge=1, le=25)


@router.post("/create")
async def create_booking_code(
    payload: CreateCodeRequest | None = None,
    _auth: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    payload = payload or CreateCodeRequest()
    try:
        if payload.selections:
            client = SportyBetBookingClient()
            async with client.http.client:
                result = await client.create_code(payload.selections)
            return result
        return await create_code_from_strategy(session, limit=payload.limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{code}")
async def decode_booking_code(code: str):
    client = SportyBetBookingClient()
    try:
        async with client.http.client:
            return await client.decode_code(code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
