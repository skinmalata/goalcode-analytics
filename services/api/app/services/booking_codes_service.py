from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.models import Fixture, StrategyPick, Team
from app.providers.http_client import ResilientHttpClient
from app.providers.sportybet import SportyBetProvider

logger = get_logger("services.booking_codes")

DOUBLE_CHANCE_OUTCOMES = {"HOME_DRAW": "9", "HOME_AWAY": "10", "DRAW_AWAY": "11"}
ONE_X_TWO_OUTCOMES = {"HOME": "1", "DRAW": "2", "AWAY": "3"}
SUPPORTED_MARKETS = frozenset({"1X2", "DOUBLE_CHANCE", "OVER_UNDER", "MATCH_GOALS"})


def _slug(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (value or "").strip().lower()).strip("-")


def map_market_to_selection(
    market: str,
    selection: str,
    event: dict[str, Any],
) -> dict[str, Any] | None:
    market = (market or "").upper()
    selection = (selection or "").upper()
    event_id = event.get("event_id")
    if not event_id:
        return None
    if market.startswith("1X2_"):
        outcome = ONE_X_TWO_OUTCOMES.get(market.removeprefix("1X2_"))
        if not outcome:
            return None
        return {"eventId": event_id, "marketId": "1", "specifier": None, "outcomeId": outcome}
    if market.startswith("DOUBLE_CHANCE_"):
        outcome = DOUBLE_CHANCE_OUTCOMES.get(market.removeprefix("DOUBLE_CHANCE_"))
        if not outcome:
            return None
        return {"eventId": event_id, "marketId": "10", "specifier": None, "outcomeId": outcome}
    ou_match = re.fullmatch(r"(OVER|UNDER)_([0-9]+(?:\.[0-9]+)?)", market)
    if ou_match:
        side, line = ou_match.group(1), ou_match.group(2)
        totals = (event.get("totals") or {}).get(line, {})
        native = totals.get("over" if side == "OVER" else "under")
        if not native or native.get("market_id") != "18":
            return None
        return {
            "eventId": event_id,
            "marketId": str(native["market_id"]),
            "outcomeId": str(native["outcome_id"]),
            "specifier": str(native["specifier"]),
        }
    return None


class SportyBetBookingClient:
    def __init__(self, region: str | None = None, *, base_url: str | None = None, transport: Any = None) -> None:
        self.region = (region or settings.sportybet_region).lower()
        origin = (base_url or settings.sportybet_api_base_url).rstrip("/")
        self.http = ResilientHttpClient(
            origin,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                ),
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "Accept-Language": "en-US,en;q=0.9",
                "Current-Country": self.region.upper(),
                "Origin": origin,
                "Referer": f"{origin}/{self.region}/sport/soccer",
            },
            requests_per_minute=120,
            timeout=20.0,
            transport=transport,
        )

    async def create_code(self, selections: list[dict[str, Any]]) -> dict[str, Any]:
        if not selections:
            raise ValueError("Cannot create a SportyBet code without resolved selections")
        path = f"/api/{self.region}/orders/share"
        data = await self.http.post_json(path, {"selections": selections})
        share_code = (data.get("data") or {}).get("shareCode") if isinstance(data, dict) else None
        if not share_code:
            message = data.get("message") or data.get("innerMsg") if isinstance(data, dict) else None
            raise ValueError(f"SportyBet did not return a shareCode: {message or 'unknown error'}")
        return {"code": str(share_code), "selections": selections, "response": data}

    async def decode_code(self, code: str) -> dict[str, Any]:
        clean = (code or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{4,20}", clean):
            raise ValueError("Invalid SportyBet code format")
        path = f"/api/{self.region}/orders/share/{clean}"
        return await self.http.request_json(path)


async def resolve_picks_to_selections(
    session: AsyncSession,
    picks: list[StrategyPick],
    index: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    fixtures = (await session.execute(
        select(Fixture).where(Fixture.id.in_([p.fixture_id for p in picks]))
    )).scalars().all()
    fixture_map = {str(f.id): f for f in fixtures}
    teams = (await session.execute(
        select(Team).where(Team.id.in_([str(f.home_team_id) for f in fixtures] + [str(f.away_team_id) for f in fixtures]))
    )).scalars().all()
    team_names = {str(t.id): t.name for t in teams}
    events_by_pair: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for event in index.get("events", []):
        if event.get("sport") != "football":
            continue
        key = (_slug(event.get("home")), _slug(event.get("away")))
        events_by_pair.setdefault(key, []).append(event)

    resolved: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen_events: set[str] = set()
    for pick in picks:
        fixture = fixture_map.get(str(pick.fixture_id))
        if not fixture:
            rejected.append({"pick_id": str(pick.id), "reason": "Fixture not found"})
            continue
        home = _slug(team_names.get(str(fixture.home_team_id)))
        away = _slug(team_names.get(str(fixture.away_team_id)))
        candidates = events_by_pair.get((home, away), [])
        kickoff = fixture.kickoff_at.date().isoformat() if fixture.kickoff_at else None
        event = next((e for e in candidates if e.get("date") == kickoff), None)
        if event is None:
            rejected.append({
                "pick_id": str(pick.id),
                "market": pick.market,
                "reason": f"No live SportyBet event for {home} vs {away} on {kickoff}",
            })
            continue
        if event["event_id"] in seen_events:
            rejected.append({"pick_id": str(pick.id), "market": pick.market, "reason": "Duplicate SportyBet event"})
            continue
        selection = map_market_to_selection(str(pick.market), str(pick.selection), event)
        if selection is None:
            rejected.append({
                "pick_id": str(pick.id),
                "market": pick.market,
                "selection": pick.selection,
                "reason": "Market not currently available on SportyBet lite feed",
            })
            continue
        resolved.append(selection)
        seen_events.add(event["event_id"])
    return resolved, rejected


async def create_code_from_strategy(
    session: AsyncSession,
    *,
    limit: int = 12,
    provider: Any = None,
    client: SportyBetBookingClient | None = None,
) -> dict[str, Any]:
    picks = (await session.execute(
        select(StrategyPick).order_by(StrategyPick.created_at.desc()).limit(100)
    )).scalars().all()
    if not picks:
        raise ValueError("No strategy picks available to turn into a SportyBet code")
    if provider is None or not isinstance(provider, SportyBetProvider):
        provider = SportyBetProvider()
    index = await provider.get_event_index()
    selections, rejected = await resolve_picks_to_selections(session, picks[:limit], index)
    if not selections:
        raise ValueError("No strategy picks could be mapped to live SportyBet selections")
    booking_client = client or SportyBetBookingClient()
    async with booking_client.http.client:
        result = await booking_client.create_code(selections)
    result["resolved_count"] = len(selections)
    result["rejected"] = rejected
    return result
