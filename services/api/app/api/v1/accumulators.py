from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.models.accumulators import Accumulator, BookingCode, BookingIntegration, BookingRequest
from app.schemas.accumulators import (
    AccumulatorCreate, AccumulatorOut, BookingCodeCreate, BookingCodeOut, BookingIntegrationOut,
)
from app.schemas.common import Paginated
from app.security.auth import AuthContext, require_admin, require_authenticated
from app.services.accumulator_service import create_accumulator, format_accumulator
from app.services.booking_codes_service import create_code_from_accumulator

router = APIRouter(tags=["accumulators", "booking"])


@router.post("/accumulators", response_model=AccumulatorOut)
async def create_accumulator_endpoint(
    payload: AccumulatorCreate,
    auth: AuthContext = Depends(require_authenticated),
    session: AsyncSession = Depends(get_session),
):
    if not auth.user_id:
        raise ForbiddenError("A user account is required to save accumulators")
    accumulator = await create_accumulator(
        session, user_id=auth.user_id, name=payload.name,
        prediction_ids=payload.prediction_ids, notes=payload.notes,
    )
    return AccumulatorOut(**await format_accumulator(session, accumulator))


@router.get("/accumulators", response_model=Paginated[AccumulatorOut])
async def list_accumulators(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth: AuthContext = Depends(require_authenticated),
    session: AsyncSession = Depends(get_session),
):
    query = select(Accumulator)
    count_query = select(func.count()).select_from(Accumulator)
    if not auth.is_admin:
        query = query.where(Accumulator.user_id == auth.user_id)
        count_query = count_query.where(Accumulator.user_id == auth.user_id)
    total = (await session.execute(count_query)).scalar_one()
    rows = (await session.execute(query.order_by(Accumulator.created_at.desc()).offset(offset).limit(limit))).scalars().all()
    items = [AccumulatorOut(**await format_accumulator(session, a)) for a in rows]
    return Paginated(items=items, total=total, limit=limit, offset=offset)


@router.get("/accumulators/{accumulator_id}", response_model=AccumulatorOut)
async def get_accumulator(
    accumulator_id: str,
    auth: AuthContext = Depends(require_authenticated),
    session: AsyncSession = Depends(get_session),
):
    row = (await session.execute(select(Accumulator).where(Accumulator.id == accumulator_id))).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Accumulator not found")
    if not auth.is_admin and str(row.user_id) != auth.user_id:
        raise ForbiddenError("Not your accumulator")
    return AccumulatorOut(**await format_accumulator(session, row))


@router.delete("/accumulators/{accumulator_id}", status_code=204)
async def delete_accumulator(
    accumulator_id: str,
    auth: AuthContext = Depends(require_authenticated),
    session: AsyncSession = Depends(get_session),
):
    row = (await session.execute(select(Accumulator).where(Accumulator.id == accumulator_id))).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Accumulator not found")
    if not auth.is_admin and str(row.user_id) != auth.user_id:
        raise ForbiddenError("Not your accumulator")
    await session.delete(row)
    await session.commit()


@router.get("/booking/integrations", response_model=list[BookingIntegrationOut])
async def list_booking_integrations(session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(BookingIntegration).where(BookingIntegration.is_active.is_(True)))).scalars()
    result = [BookingIntegrationOut.model_validate(r) for r in rows]
    if not any(r.slug == "sportybet-manual" for r in result):
        result.append(BookingIntegrationOut(
            id="manual-sportybet", name="SportyBet manual slip", slug="sportybet-manual",
            mode="manual", is_active=True, is_verified=True,
            config={"notice": "No authorised booking code generation integration is configured."},
        ))
    return result


@router.post("/booking/requests")
async def create_booking_request(
    accumulator_id: str,
    auth: AuthContext = Depends(require_authenticated),
    session: AsyncSession = Depends(get_session),
):
    accumulator = (await session.execute(select(Accumulator).where(Accumulator.id == accumulator_id))).scalar_one_or_none()
    if accumulator is None:
        raise NotFoundError("Accumulator not found")
    if not auth.is_admin and str(accumulator.user_id) != auth.user_id:
        raise ForbiddenError("Not your accumulator")
    integration = (await session.execute(select(BookingIntegration).where(BookingIntegration.slug == "sportybet-manual"))).scalar_one_or_none()
    if integration is None:
        integration = BookingIntegration(name="SportyBet manual slip", slug="sportybet-manual", mode="manual", is_active=True, is_verified=True,
                                         config={"notice": "No authorised booking code generation integration is configured."})
        session.add(integration)
        await session.flush()
    formatted = await format_accumulator(session, accumulator)
    request_row = BookingRequest(
        id=str(uuid4()), user_id=auth.user_id, accumulator_id=accumulator.id,
        integration_id=integration.id, status="draft", selections=formatted["legs"],
    )
    session.add(request_row)
    await session.commit()
    return {
        "id": str(request_row.id),
        "integration": integration.slug,
        "mode": integration.mode,
        "selections": formatted["legs"],
        "notice": "GoalCode has not generated or verified a SportyBet booking code. Create the slip on SportyBet and record the external code if desired.",
    }


@router.post("/accumulators/{accumulator_id}/booking-code")
async def create_accumulator_booking_code(
    accumulator_id: str,
    auth: AuthContext = Depends(require_authenticated),
    session: AsyncSession = Depends(get_session),
):
    accumulator = (await session.execute(
        select(Accumulator).where(Accumulator.id == accumulator_id)
    )).scalar_one_or_none()
    if accumulator is None:
        raise NotFoundError("Accumulator not found")
    if not auth.is_admin and str(accumulator.user_id) != auth.user_id:
        raise ForbiddenError("Not your accumulator")

    try:
        result = await create_code_from_accumulator(session, accumulator)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    integration = (await session.execute(
        select(BookingIntegration).where(BookingIntegration.slug == "sportybet-api")
    )).scalar_one_or_none()
    if integration is None:
        integration = BookingIntegration(
            name="SportyBet booking code API", slug="sportybet-api", mode="api",
            is_active=True, is_verified=True, config={},
        )
        session.add(integration)
        await session.flush()

    booking_request = BookingRequest(
        id=str(uuid4()), user_id=accumulator.user_id, accumulator_id=accumulator.id,
        integration_id=integration.id, status="created", selections=result["selections"],
    )
    session.add(booking_request)
    code = BookingCode(
        id=str(uuid4()), booking_request_id=booking_request.id, user_id=accumulator.user_id,
        code=result["code"], source="sportybet_api", is_verified=True,
        notes="Created from saved accumulator selections",
    )
    session.add(code)
    await session.commit()
    return {
        "code": result["code"], "resolved_count": result["resolved_count"],
        "selections": result["selections"], "booking_request_id": booking_request.id,
        "created_at": code.created_at,
        "notice": "Code created by SportyBet. Confirm the fixtures and odds in SportyBet before staking.",
    }


@router.post("/booking/codes", response_model=BookingCodeOut)
async def record_booking_code(
    booking_request_id: str,
    payload: BookingCodeCreate,
    auth: AuthContext = Depends(require_authenticated),
    session: AsyncSession = Depends(get_session),
):
    request_row = (await session.execute(select(BookingRequest).where(BookingRequest.id == booking_request_id))).scalar_one_or_none()
    if request_row is None:
        raise NotFoundError("Booking request not found")
    if not auth.is_admin and str(request_row.user_id) != auth.user_id:
        raise ForbiddenError("Not your booking request")
    existing = (await session.execute(select(BookingCode).where(
        BookingCode.booking_request_id == request_row.id, BookingCode.code == payload.code
    ))).scalar_one_or_none()
    if existing is not None:
        raise ConflictError("Booking code already recorded for this request")
    row = BookingCode(
        id=str(uuid4()), booking_request_id=request_row.id, user_id=auth.user_id,
        code=payload.code.strip(), source="user_entered", is_verified=False, notes=payload.notes,
    )
    session.add(row)
    await session.commit()
    return BookingCodeOut.model_validate(row)


@router.get("/booking/codes", response_model=list[BookingCodeOut])
async def list_booking_codes(auth: AuthContext = Depends(require_authenticated), session: AsyncSession = Depends(get_session)):
    query = select(BookingCode).order_by(BookingCode.created_at.desc())
    if not auth.is_admin:
        query = query.where(BookingCode.user_id == auth.user_id)
    return [BookingCodeOut.model_validate(r) for r in (await session.execute(query)).scalars()]
