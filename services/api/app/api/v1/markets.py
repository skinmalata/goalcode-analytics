from __future__ import annotations

from fastapi import APIRouter
from packages.prediction_engine.basketball.markets.catalog import BASKETBALL_CATALOG
from packages.prediction_engine.markets.catalog import get_market_spec, list_market_specs
from app.schemas.predictions import MarketOut

router = APIRouter(prefix="/markets", tags=["markets"])


@router.get("", response_model=list[MarketOut])
async def list_markets() -> list[MarketOut]:
    return [MarketOut(**spec.__dict__) for spec in [*list_market_specs(), *BASKETBALL_CATALOG.values()]]


@router.get("/{market}", response_model=MarketOut)
async def get_market(market: str) -> MarketOut:
    spec = get_market_spec(market) or BASKETBALL_CATALOG.get(market)
    if spec is None:
        from app.core.errors import NotFoundError
        raise NotFoundError("Market not supported")
    return MarketOut(**spec.__dict__)
