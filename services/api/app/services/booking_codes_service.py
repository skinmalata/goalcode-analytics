from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from itertools import combinations
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.models import Competition, Fixture, Prediction, StrategyPick, StrategyRun, Team
from app.models.accumulators import Accumulator, AccumulatorLeg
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
        market_selection = market.removeprefix("1X2_")
        outcome = ONE_X_TWO_OUTCOMES.get(market_selection)
        if selection not in {market_selection, outcome}:
            return None
        if not outcome:
            return None
        return {"eventId": event_id, "marketId": "1", "specifier": None, "outcomeId": outcome}
    if market.startswith("DOUBLE_CHANCE_"):
        market_selection = market.removeprefix("DOUBLE_CHANCE_")
        outcome = DOUBLE_CHANCE_OUTCOMES.get(market_selection)
        if selection not in {market_selection, outcome}:
            return None
        if not outcome:
            return None
        return {"eventId": event_id, "marketId": "10", "specifier": None, "outcomeId": outcome}
    ou_match = re.fullmatch(r"(OVER|UNDER)_([0-9]+(?:\.[0-9]+)?)", market)
    if ou_match:
        side, line = ou_match.group(1), ou_match.group(2)
        if selection not in {side, "YES" if side == "OVER" else "NO"}:
            return None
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
        if not isinstance(data, dict):
            raise ValueError("SportyBet returned an invalid booking-code response")
        business_code = data.get("bizCode")
        if business_code is not None and str(business_code) != "10000":
            message = data.get("message") or data.get("innerMsg") or f"provider code {business_code}"
            raise ValueError(f"SportyBet rejected the selections: {message}")
        if data.get("isAvailable") is False:
            raise ValueError(f"SportyBet could not create a code: {data.get('message') or 'selections unavailable'}")
        response_data = data.get("data")
        share_code = response_data.get("shareCode") if isinstance(response_data, dict) else None
        if not share_code:
            message = data.get("message") or data.get("innerMsg")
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
    latest_run = (await session.execute(
        select(StrategyRun).order_by(StrategyRun.created_at.desc()).limit(1)
    )).scalars().first()
    if latest_run is None:
        raise ValueError("No strategy run is available to turn into a SportyBet code")
    picks = (await session.execute(
        select(StrategyPick)
        .where(StrategyPick.strategy_run_id == latest_run.id, StrategyPick.sport == "football")
        .order_by(StrategyPick.rank)
        .limit(limit)
    )).scalars().all()
    if not picks:
        raise ValueError("The latest strategy run has no supported football picks to turn into a SportyBet code")
    owns_provider = provider is None
    provider = provider or SportyBetProvider()
    try:
        index = await provider.get_event_index()
    finally:
        if owns_provider:
            await provider.http.close()
    selections, rejected = await resolve_picks_to_selections(session, picks, index)
    if not selections:
        raise ValueError("No strategy picks could be mapped to live SportyBet selections")
    if rejected:
        details = "; ".join(item["reason"] for item in rejected)
        raise ValueError(f"No code was created because some latest-run picks could not be matched. {details}")
    booking_client = client or SportyBetBookingClient()
    async with booking_client.http.client:
        result = await booking_client.create_code(selections)
    result["resolved_count"] = len(selections)
    result["rejected"] = rejected
    return result


async def create_code_from_accumulator(
    session: AsyncSession,
    accumulator: Accumulator,
    *,
    provider: Any = None,
    client: SportyBetBookingClient | None = None,
) -> dict[str, Any]:
    """Mint a SportyBet code only when every saved accumulator leg resolves."""
    legs = (await session.execute(
        select(AccumulatorLeg).where(AccumulatorLeg.accumulator_id == accumulator.id)
    )).scalars().all()
    if not legs:
        raise ValueError("This accumulator has no selections")
    owns_provider = provider is None
    provider = provider or SportyBetProvider()
    try:
        index = await provider.get_event_index()
    finally:
        if owns_provider:
            await provider.http.close()
    selections, rejected = await resolve_picks_to_selections(session, legs, index)
    if rejected:
        details = "; ".join(
            f"{item.get('market', 'selection')}: {item['reason']}" for item in rejected
        )
        raise ValueError(f"No code was created because {len(rejected)} selection(s) could not be matched. {details}")
    if len(selections) != len(legs):
        raise ValueError("No code was created because not all selections resolved")
    booking_client = client or SportyBetBookingClient()
    async with booking_client.http.client:
        result = await booking_client.create_code(selections)
    result["resolved_count"] = len(selections)
    result["rejected"] = []
    return result


def _selection_price(event: dict[str, Any], selection: dict[str, Any]) -> float | None:
    """Return the currently offered SportyBet price for one native selection."""
    for outcome in event.get("outcomes", []):
        if (
            str(outcome.get("market_id")) == str(selection.get("marketId"))
            and str(outcome.get("outcome_id")) == str(selection.get("outcomeId"))
        ):
            try:
                price = float(outcome.get("odds"))
                return price if price > 1 else None
            except (TypeError, ValueError):
                return None
    for lines in (event.get("totals") or {}).values():
        for outcome in lines.values():
            if (
                str(outcome.get("market_id")) == str(selection.get("marketId"))
                and str(outcome.get("outcome_id")) == str(selection.get("outcomeId"))
                and str(outcome.get("specifier")) == str(selection.get("specifier"))
            ):
                try:
                    price = float(outcome.get("odds"))
                    return price if price > 1 else None
                except (TypeError, ValueError):
                    return None
    return None


async def create_code_from_pool(
    session: AsyncSession,
    *,
    target_odds: float = 5.0,
    max_legs: int = 6,
    provider: Any = None,
    client: SportyBetBookingClient | None = None,
) -> dict[str, Any]:
    """Build a ticket from published, evidence-qualified football picks in the rolling 48h pool."""
    if not 2 <= max_legs <= 10:
        raise ValueError("Choose between 2 and 10 matches")
    if not 2 <= target_odds <= 50:
        raise ValueError("Target odds must be between 2 and 50")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    end = now + timedelta(hours=min(settings.pool_horizon_hours, 48))
    rows = (await session.execute(
        select(Prediction, Fixture)
        .join(Fixture, Fixture.id == Prediction.fixture_id)
        .where(
            Prediction.is_published.is_(True),
            Prediction.is_statistically_supported.is_(True),
            Fixture.sport == "football",
            Fixture.kickoff_at >= now,
            Fixture.kickoff_at <= end,
        )
        .order_by(Prediction.calibrated_probability.desc(), Fixture.kickoff_at)
        .limit(500)
    )).all()
    if not rows:
        raise ValueError("No evidence-qualified selections are available in the next 48 hours")

    fixtures = [fixture for _, fixture in rows]
    team_ids = {str(team_id) for fixture in fixtures for team_id in (fixture.home_team_id, fixture.away_team_id)}
    teams = (await session.execute(select(Team).where(Team.id.in_(team_ids)))).scalars().all()
    team_names = {str(team.id): team.name for team in teams}
    competition_ids = {str(fixture.competition_id) for fixture in fixtures}
    competitions = (await session.execute(select(Competition).where(Competition.id.in_(competition_ids)))).scalars().all()
    competition_names = {str(comp.id): comp.name for comp in competitions}

    owns_provider = provider is None
    provider = provider or SportyBetProvider()
    try:
        index = await provider.get_event_index()
    finally:
        if owns_provider:
            await provider.http.close()

    events_by_pair: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for event in index.get("events", []):
        if event.get("sport") != "football":
            continue
        events_by_pair.setdefault((_slug(event.get("home")), _slug(event.get("away"))), []).append(event)

    candidates: list[dict[str, Any]] = []
    seen_events: set[str] = set()
    for prediction, fixture in rows:
        home = team_names.get(str(fixture.home_team_id), "")
        away = team_names.get(str(fixture.away_team_id), "")
        fixture_day = fixture.kickoff_at.date().isoformat() if fixture.kickoff_at else None
        event = next((item for item in events_by_pair.get((_slug(home), _slug(away)), []) if item.get("date") == fixture_day), None)
        if not event or event.get("event_id") in seen_events:
            continue
        native = map_market_to_selection(prediction.market, prediction.selection, event)
        if not native:
            continue
        price = _selection_price(event, native)
        if not price:
            continue
        seen_events.add(str(event["event_id"]))
        evidence_sources = [
            str(source) for source in (prediction.evidence_sources or [])
            if str(source).lower() in {"h2h", "recent_form"}
        ]
        # Keep the pool's defining gate explicit at the point of use as well as
        # relying on the upstream supported flag. This prevents stale or
        # partially migrated rows from entering a generated ticket.
        if not evidence_sources:
            continue
        candidates.append({
            "prediction": prediction,
            "fixture": fixture,
            "event": event,
            "native": native,
            "odds": price,
            "evidence_sources": evidence_sources,
            "home": home,
            "away": away,
        })

    if len(candidates) < 2:
        raise ValueError("Fewer than two pool selections currently match SportyBet fixtures and markets")

    # Search small, high-quality combinations instead of blindly multiplying
    # the first picks. The bounded candidate window keeps request cost steady.
    ranked = candidates[:12]
    options: list[tuple[float, list[dict[str, Any]], float]] = []
    for leg_count in range(2, min(max_legs, len(ranked)) + 1):
        for combo in combinations(ranked, leg_count):
            odds = 1.0
            for item in combo:
                odds *= item["odds"]
            # Prefer a result near target, with a small preference for fewer legs.
            options.append((abs(odds - target_odds) + (leg_count - 2) * 0.015, list(combo), odds))
    if not options:
        raise ValueError(
            "The live pool does not contain a valid two-match combination near the requested odds. Lower the target or allow more matches."
        )
    options.sort(key=lambda option: option[0])

    booking_client = client or SportyBetBookingClient()
    async with booking_client.http.client:
        last_error: Exception | None = None
        result = None
        # SportyBet can invalidate a leg between schedule fetch and mint. Try
        # several alternate evidence-qualified combinations before returning.
        for _, chosen, combined_odds in options[:8]:
            try:
                result = await booking_client.create_code([item["native"] for item in chosen])
                break
            except (ValueError, RuntimeError) as exc:
                last_error = exc
                logger.info("SportyBet rejected a generated combination; trying another: %s", exc)
        if result is None:
            raise ValueError(f"SportyBet rejected the available live combinations: {last_error or 'unknown provider error'}")
    result["resolved_count"] = len(chosen)
    result["combined_odds"] = round(combined_odds, 2)
    result["matches"] = [
        {
            "home_team": item["home"],
            "away_team": item["away"],
            "competition": competition_names.get(str(item["fixture"].competition_id), item["event"].get("competition", "")),
            "kickoff_at": item["fixture"].kickoff_at.isoformat(),
            "market": item["prediction"].market,
            "selection": item["prediction"].selection,
            "odds": item["odds"],
            "evidence_sources": item["evidence_sources"],
        }
        for item in chosen
    ]
    return result
