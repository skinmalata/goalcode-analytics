from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from bs4 import BeautifulSoup

from app.core.config import settings
from app.core.logging import get_logger
from app.providers.base import (
    Capability,
    FootballProvider,
    ProviderCompetition,
    ProviderCountry,
    ProviderFixture,
    ProviderOdds,
    ProviderSeason,
    ProviderTeam,
    ProviderError,
    normalise_status,
)
from app.providers.http_client import ResilientHttpClient

logger = get_logger("providers.sportybet")

SPORT_IDS = {"football": "sr:sport:1", "basketball": "sr:sport:2"}
LITE_PATHS = {
    "football": {
        "league_list": "/{region}/lite/condition/league?timeId=1&sportId=sr:sport:1",
        "events_main": "/{region}/lite/events?sportId=sr:sport:1&timeId=1&marketId=1&tournamentId=",
        "events_ou": "/{region}/lite/events?sportId=sr:sport:1&timeId=1&marketId=18&tournamentId=",
        "detail": "/{region}/lite/preMatch/detail?sportId=sr:sport:1&productId=3&marketGroupsName={group}&eventId=",
    },
    "basketball": {
        "league_list": "/{region}/lite/condition/league?timeId=1&sportId=sr:sport:2",
        "events_main": "/{region}/lite/events?sportId=sr:sport:2&timeId=1&tournamentId=",
        "events_ou": "/{region}/lite/events?sportId=sr:sport:2&timeId=1&marketId=18&tournamentId=",
        "detail": "/{region}/lite/preMatch/detail?sportId=sr:sport:2&productId=3&marketGroupsName={group}&eventId=",
    },
}
FOOTBALL_OUTCOME_SIGN = {"1": "1", "2": "X", "3": "2"}
BASKETBALL_OUTCOME_SIGN = {"4": "1", "5": "2", "1": "1", "3": "2"}
INDEX_TTL_SECONDS = 20 * 60
INDEX_MAX_AGE_SECONDS = 24 * 60 * 60
DETAIL_TTL_SECONDS = 5 * 60
LEAGUE_CONCURRENCY = 4
MAX_LEAGUES = 400
UPCOMING_PAGE_SIZE = 100
MAX_UPCOMING_PAGES = 20
UPCOMING_MARKET_IDS = "1,18,10,29,11,26,36,14"
ALT_API_ORIGIN = "https://mobile.sportybet.com"


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-") or "unknown"


def _parse_day_title(text: str) -> tuple[int, int] | None:
    match = re.search(r"(\d{2})/(\d{2})", text or "")
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def _day_to_date(day: tuple[int, int] | None, now: datetime | None = None) -> str | None:
    if day is None:
        return None
    today = (now or datetime.now(timezone.utc)).date()
    year = today.year
    try:
        candidate = datetime(year, day[1], day[0]).date()
    except ValueError:
        return None
    if candidate < today:
        year += 1
        try:
            candidate = datetime(year, day[1], day[0]).date()
        except ValueError:
            return None
    return candidate.isoformat()


def _kickoff_iso(date_str: str | None, time_str: str | None) -> str:
    if not date_str:
        date_str = datetime.now(timezone.utc).date().isoformat()
    try:
        hour, minute = (int(x) for x in (time_str or "12:00").split(":")[:2])
        dt = datetime.fromisoformat(date_str).replace(hour=hour, minute=minute, tzinfo=timezone.utc)
    except (ValueError, TypeError):
        dt = datetime.fromisoformat(date_str).replace(hour=12, minute=0, tzinfo=timezone.utc)
    return (dt - timedelta(hours=1)).isoformat()


def split_league_title(title: str) -> tuple[str, str]:
    title = title.strip()
    if " - " in title:
        country, competition = title.split(" - ", 1)
        return country.strip(), competition.strip()
    return "International", title


def parse_league_list(html: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    # The Lite page has moved these links outside .m-filter-league in some
    # layouts. Match SportyBuilder's broader href scan and validate the
    # tournament id instead of relying on one wrapper class.
    for anchor in soup.select("a[href]"):
        href = anchor.get("href", "")
        match = re.search(r"tournamentId=(sr:tournament:\d+)", href)
        if not match:
            continue
        tid = match.group(1)
        if tid in seen:
            continue
        seen.add(tid)
        name = " ".join(anchor.get_text(" ", strip=True).split())
        country, competition = split_league_title(name)
        items.append({"tid": tid, "name": name, "country": country, "competition": competition})
    return items


def parse_event_index(html: str, sport: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    outcome_sign = BASKETBALL_OUTCOME_SIGN if sport == "basketball" else FOOTBALL_OUTCOME_SIGN
    now = datetime.now(timezone.utc)
    events: list[dict[str, Any]] = []
    for block in soup.select(".m-event-list-item"):
        league = " ".join(block.select_one(".m-item-title").get_text(" ", strip=True).split()) if block.select_one(".m-item-title") else ""
        country, competition = split_league_title(league)
        current_day: tuple[int, int] | None = None
        for node in block.select(".m-day-title, .m-event"):
            if "m-day-title" in (node.get("class") or []):
                current_day = _parse_day_title(node.get_text(" ", strip=True))
                continue
            left = node.select_one(".m-event-left")
            href = left.get("href", "") if left else ""
            match = re.search(r"eventId=(sr:match:\d+)", href)
            home_node = node.select_one(".m-home-team .m-team-name")
            away_node = node.select_one(".m-away-team .m-team-name")
            home = " ".join(home_node.get_text(" ", strip=True).split()) if home_node else ""
            away = " ".join(away_node.get_text(" ", strip=True).split()) if away_node else ""
            if not (match and home and away):
                continue
            time_node = node.select_one(".m-event-time")
            time_str = time_node.get_text(" ", strip=True) if time_node else None
            date_str = _day_to_date(current_day, now)
            odds: dict[str, float] = {}
            outcomes: list[dict[str, Any]] = []
            for outcome in node.select(".m-outcome"):
                out_href = outcome.get("href", "")
                m_out = re.search(r"outcomeId=(\d+)", out_href)
                m_market = re.search(r"marketId=(\d+)", out_href)
                m_odds = re.search(r"odds=([0-9.]+)", out_href)
                if not (m_out and m_market and m_odds):
                    continue
                try:
                    price = float(m_odds.group(1))
                except ValueError:
                    continue
                sign = outcome_sign.get(m_out.group(1))
                if sign:
                    odds[sign] = price
                outcomes.append({
                    "market_id": m_market.group(1),
                    "outcome_id": m_out.group(1),
                    "odds": price,
                })
            events.append({
                "event_id": match.group(1),
                "home": home,
                "away": away,
                "time": time_str,
                "date": date_str,
                "kickoff_at": _kickoff_iso(date_str, time_str),
                "league": league,
                "country": country,
                "competition": competition,
                "sport": sport,
                "odds": odds,
                "outcomes": outcomes,
                "totals": {},
            })
    return events


def parse_totals_markets(html: str) -> dict[str, dict[str, dict[str, dict[str, Any]]]]:
    soup = BeautifulSoup(html, "html.parser")
    totals: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}
    for node in soup.select(".m-event"):
        left = node.select_one(".m-event-left")
        href = left.get("href", "") if left else ""
        match = re.search(r"eventId=(sr:match:\d+)", href)
        if not match:
            continue
        for outcome in node.select(".m-outcome"):
            out_href = outcome.get("href", "")
            m_market = re.search(r"marketId=(\d+)", out_href)
            m_out = re.search(r"outcomeId=(\d+)", out_href)
            m_spec = re.search(r"specifier=total%3D([0-9.]+)", out_href)
            m_odds = re.search(r"odds=([0-9.]+)", out_href)
            if not (m_market and m_out and m_spec and m_odds):
                continue
            outcome_id = m_out.group(1)
            if outcome_id not in ("12", "13"):
                continue
            try:
                price = float(m_odds.group(1))
            except ValueError:
                continue
            if price <= 1:
                continue
            total = m_spec.group(1)
            key = "over" if outcome_id == "12" else "under"
            event_totals = totals.setdefault(match.group(1), {})
            line = event_totals.setdefault(total, {})
            existing = line.get(key)
            if not existing or existing["market_id"] != "18":
                line[key] = {
                    "market_id": m_market.group(1),
                    "outcome_id": outcome_id,
                    "specifier": f"total={total}",
                    "odds": price,
                }
    return totals


def _double_chance_sign(desc: str) -> str | None:
    text = re.sub(r"[^a-z0-9]", "", (desc or "").lower())
    if text in ("homeordraw", "1x"):
        return "1X"
    if text in ("homeoraway", "12"):
        return "12"
    if text in ("draworaway", "x2"):
        return "X2"
    return None


def _outcome_row(outcome: Any, *, outcome_id: str | None = None, specifier: str | None = None) -> dict[str, Any] | None:
    href = outcome.get("href", "")
    m_market = re.search(r"marketId=(\d+)", href)
    m_out = re.search(r"outcomeId=(\d+)", href)
    if not (m_market and (m_out or outcome_id)):
        return None
    m_odds = re.search(r"odds=([0-9.]+)", href)
    price = None
    if m_odds:
        try:
            price = float(m_odds.group(1))
        except ValueError:
            price = None
    return {
        "market_id": m_market.group(1),
        "outcome_id": outcome_id or m_out.group(1),
        "specifier": specifier,
        "odds": price,
    }


def parse_event_markets(html: str, sport: str = "football") -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    markets: dict[str, Any] = {
        "over_under": {},
        "corners": {},
        "corners_1x2": {},
        "team_corners": {"home": {}, "away": {}},
        "bookings": {},
        "moneyline": {},
        "double_chance": {},
        "btts": {},
        "highest_scoring_half": {},
        "draw_no_bet": {},
    }
    for node in soup.select(".m-market-item"):
        title = " ".join(node.select_one(".m-market-item-title").get_text(" ", strip=True).split()).lower() if node.select_one(".m-market-item-title") else ""
        if not title or "1st half" in title or "first half" in title:
            continue
        if sport == "basketball" and title.startswith("winner"):
            for outcome in node.select("a.m-outcome"):
                row = _outcome_row(outcome)
                if not row or not row["odds"]:
                    continue
                side = "home" if row["outcome_id"] == "4" else "away" if row["outcome_id"] == "5" else None
                if side:
                    markets["moneyline"]["market_id"] = row["market_id"]
                    markets["moneyline"][side] = row
            continue
        if title == "double chance":
            for outcome in node.select("a.m-outcome"):
                row = _outcome_row(outcome)
                desc = " ".join(outcome.select_one(".m-desc").get_text(" ", strip=True).split()) if outcome.select_one(".m-desc") else ""
                sign = _double_chance_sign(desc)
                if row and sign:
                    markets["double_chance"][sign] = row
            continue
        if title == "gg/ng":
            for outcome in node.select("a.m-outcome"):
                row = _outcome_row(outcome)
                desc = " ".join(outcome.select_one(".m-desc").get_text(" ", strip=True).split()).lower() if outcome.select_one(".m-desc") else ""
                if row and desc in ("yes", "no"):
                    markets["btts"][desc] = row
            continue
        if title == "draw no bet":
            for outcome in node.select("a.m-outcome"):
                row = _outcome_row(outcome)
                desc = " ".join(outcome.select_one(".m-desc").get_text(" ", strip=True).split()).lower() if outcome.select_one(".m-desc") else ""
                if row and desc in ("home", "1"):
                    markets["draw_no_bet"]["1"] = row
                elif row and desc in ("away", "2"):
                    markets["draw_no_bet"]["2"] = row
            continue
        if title == "highest scoring half":
            for outcome in node.select("a.m-outcome"):
                row = _outcome_row(outcome)
                desc = " ".join(outcome.select_one(".m-desc").get_text(" ", strip=True).split()).lower() if outcome.select_one(".m-desc") else ""
                if not row:
                    continue
                key = "1H" if "1st" in desc else "2H" if "2nd" in desc else "equal" if ("equal" in desc or "draw" in desc) else None
                if key:
                    markets["highest_scoring_half"][key] = row
            continue

        team_side = "home" if "home team total corners" in title else "away" if "away team total corners" in title else None
        corners_1x2 = "corner" in title and "1x2" in title
        booking_total = title.startswith("bookings") and ("over/under" in title or "over under" in title) and "point" not in title
        corner_total = title.startswith("corner") and ("over/under" in title or "over under" in title) and "team" not in title and "point" not in title
        standard_total = title.startswith("over/under") or title.startswith("over under")
        if not (team_side or corners_1x2 or booking_total or corner_total or standard_total):
            continue
        for outcome in node.select("a.m-outcome"):
            href = outcome.get("href", "")
            m_spec = re.search(r"specifier=total%3D([0-9.]+)", href)
            if not m_spec:
                continue
            specifier = f"total={m_spec.group(1)}"
            if corners_1x2:
                row = _outcome_row(outcome)
                code = {"1": "1", "2": "X", "3": "2"}.get(row["outcome_id"]) if row else None
                if row and code:
                    markets["corners_1x2"][code] = row
                continue
            m_out = re.search(r"outcomeId=(\d+)", href)
            if not m_out:
                continue
            is_over = outcome_id_over(m_out.group(1))
            if is_over is None:
                continue
            row = _outcome_row(outcome, outcome_id=m_out.group(1), specifier=specifier)
            if not row:
                continue
            key = "over" if is_over else "under"
            if team_side:
                target = markets["team_corners"][team_side].setdefault(specifier, {})
            elif booking_total:
                target = markets["bookings"].setdefault(specifier, {})
            elif corner_total:
                target = markets["corners"].setdefault(specifier, {})
            else:
                target = markets["over_under"].setdefault(specifier, {})
            existing = target.get(key)
            if not existing or (existing["market_id"] != "18" and row["market_id"] == "18"):
                target[key] = row
    return markets


def outcome_id_over(outcome_id: str) -> bool | None:
    if outcome_id in ("12", "30"):
        return True
    if outcome_id in ("13", "31"):
        return False
    return None


def parse_upcoming_events(payload: dict[str, Any]) -> dict[str, Any]:
    if str(payload.get("bizCode")) != "10000":
        raise ValueError(f"Upcoming-events feed returned bizCode {payload.get('bizCode')}")
    data = payload.get("data") or {}
    events: list[dict[str, Any]] = []
    leagues: list[dict[str, Any]] = []
    seen_events: set[str] = set()
    seen_leagues: set[str] = set()

    for tournament in data.get("tournaments") or []:
        tid = str(tournament.get("id") or "")
        if not tid:
            continue
        for raw in tournament.get("events") or []:
            event_id = raw.get("eventId")
            home = raw.get("homeTeamName")
            away = raw.get("awayTeamName")
            if not (event_id and home and away):
                continue
            event_id = str(event_id)
            if event_id in seen_events:
                continue
            sport_id = ((raw.get("sport") or {}).get("id")) or "sr:sport:1"
            sport = "basketball" if sport_id == "sr:sport:2" else "football"
            if sport not in {"football", "basketball"}:
                continue
            seen_events.add(event_id)

            category = (raw.get("sport") or {}).get("category") or {}
            country = category.get("name") or tournament.get("categoryName") or "International"
            competition = tournament.get("name") or (category.get("tournament") or {}).get("name") or tid
            league = f"{country} - {competition}" if country != "International" else str(competition)
            start_ms = raw.get("estimateStartTime")
            try:
                start_utc = datetime.fromtimestamp(float(start_ms) / 1000, timezone.utc)
                local = start_utc + timedelta(hours=1)
                date_str = local.date().isoformat()
                time_str = local.strftime("%H:%M")
                kickoff_at = start_utc.isoformat()
            except (TypeError, ValueError, OverflowError, OSError):
                date_str = datetime.now(timezone.utc).date().isoformat()
                time_str = None
                kickoff_at = _kickoff_iso(date_str, time_str)

            odds: dict[str, float] = {}
            outcomes: list[dict[str, Any]] = []
            totals: dict[str, dict[str, dict[str, Any]]] = {}
            markets: dict[str, Any] = {
                "over_under": {},
                "corners": {},
                "corners_1x2": {},
                "team_corners": {"home": {}, "away": {}},
                "bookings": {},
                "moneyline": {},
                "double_chance": {},
                "btts": {},
                "highest_scoring_half": {},
                "draw_no_bet": {},
            }
            for market in raw.get("markets") or []:
                if market.get("banned") or market.get("status") not in (None, 0):
                    continue
                market_id = str(market.get("id") or "")
                specifier = market.get("specifier") or None
                desc = str(market.get("desc") or market.get("name") or "").strip().lower()
                if not market_id:
                    continue
                for outcome in market.get("outcomes") or []:
                    if outcome.get("isActive") == 0 or outcome.get("banned"):
                        continue
                    try:
                        price = float(outcome.get("odds"))
                    except (TypeError, ValueError):
                        continue
                    if price <= 1:
                        continue
                    outcome_id = str(outcome.get("id") or "")
                    if not outcome_id:
                        continue
                    o_desc = str(outcome.get("desc") or "").strip()
                    row = {
                        "market_id": market_id,
                        "outcome_id": outcome_id,
                        "specifier": specifier,
                        "odds": price,
                    }
                    if not specifier:
                        outcomes.append({"market_id": market_id, "outcome_id": outcome_id, "odds": price})
                        if market_id == "1":
                            sign = (FOOTBALL_OUTCOME_SIGN if sport == "football" else BASKETBALL_OUTCOME_SIGN).get(outcome_id)
                            if not sign and sport == "basketball":
                                low = o_desc.lower()
                                if low in ("home", "1", "w1"): sign = "1"
                                elif low in ("away", "2", "w2"): sign = "2"
                            if sign:
                                odds[sign] = price
                                if sport == "basketball":
                                    markets.setdefault("moneyline", {})["home" if sign == "1" else "away"] = {**row, "market_id": market_id, "outcome_id": outcome_id}
                        elif market_id == "10":
                            sign = _double_chance_sign(o_desc)
                            if sign:
                                markets["double_chance"][sign] = row
                        elif market_id == "29" and o_desc.lower() in ("yes", "no"):
                            markets["btts"][o_desc.lower()] = row
                        elif market_id == "11" and o_desc.lower() in ("home", "away"):
                            markets["draw_no_bet"]["1" if o_desc.lower() == "home" else "2"] = row
                        continue

                    line = specifier.split("=", 1)[1] if specifier.startswith("total=") else None
                    if not line:
                        continue
                    is_over = outcome_id_over(outcome_id)
                    if is_over is None:
                        continue
                    key = "over" if is_over else "under"
                    total_row = {**row, "specifier": f"total={line}"}
                    if market_id == "18":
                        totals.setdefault(line, {})[key] = total_row
                        markets["over_under"].setdefault(f"total={line}", {})[key] = total_row
                    elif market_id == "225" and "corner" in desc:
                        markets["corners"].setdefault(f"total={line}", {})[key] = total_row
                    elif desc.startswith("bookings"):
                        markets["bookings"].setdefault(f"total={line}", {})[key] = total_row

            events.append({
                "event_id": event_id,
                "home": home,
                "away": away,
                "time": time_str,
                "date": date_str,
                "kickoff_at": kickoff_at,
                "league": league,
                "country": country,
                "competition": str(competition),
                "sport": sport,
                "odds": odds,
                "outcomes": outcomes,
                "totals": totals,
                "markets": markets,
                "tid": tid,
            })

        if tid not in seen_leagues:
            seen_leagues.add(tid)
            country = str(tournament.get("categoryName") or "International")
            competition = str(tournament.get("name") or tid)
            leagues.append({
                "tid": tid,
                "name": f"{country} - {competition}" if country != "International" else competition,
                "country": country,
                "competition": competition,
                "sport": "football",
            })

    return {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "leagues": leagues,
        "events": events,
    }


class SportyBetScheduleStore:
    """Optional Supabase Storage snapshot so Render restarts reuse the last good index."""

    def __init__(self) -> None:
        self.url = settings.supabase_url.rstrip("/") if settings.supabase_url else ""
        self.key = settings.supabase_service_role_key
        self.bucket = settings.sportybet_schedule_cache_bucket
        self.object_path = settings.sportybet_schedule_cache_object
        self.enabled = bool(self.url and self.key)
        self._client: Any = None

    def _headers(self) -> dict[str, str]:
        return {"apikey": self.key, "Authorization": f"Bearer {self.key}"}

    @staticmethod
    def _storage_error_code(response: Any) -> str:
        try:
            body = response.json()
        except Exception:
            return ""
        if isinstance(body, dict):
            return str(body.get("statusCode") or body.get("code") or body.get("error") or "")
        return ""

    async def _ensure_bucket(self) -> bool:
        import httpx

        if self._client is None:
            self._client = httpx.AsyncClient(base_url=self.url, timeout=20.0)
        try:
            existing = await self._client.get(
                f"/storage/v1/bucket/{self.bucket}",
                headers=self._headers(),
            )
            if existing.status_code == 200:
                return True
            created = await self._client.post(
                "/storage/v1/bucket",
                json={"id": self.bucket, "name": self.bucket, "public": False},
                headers=self._headers(),
            )
            if created.status_code in (200, 201):
                return True
            code = self._storage_error_code(created)
            if created.status_code in (400, 409) and code in ("", "409", "Duplicate", "BucketAlreadyExists"):
                return True
            logger.warning("sportybet_schedule_bucket_failed", status=created.status_code, code=code, body=created.text[:160])
        except Exception as exc:
            logger.warning("sportybet_schedule_bucket_failed", error=str(exc))
        return False

    def _load_local_seed(self) -> dict[str, Any] | None:
        seed = (getattr(settings, "sportybet_seed_file", "") or "").strip()
        if not seed:
            return None
        from pathlib import Path

        raw = Path(seed)
        candidates = [raw]
        if not raw.is_absolute():
            root = Path(__file__).resolve().parents[4]
            candidates.extend([
                Path.cwd() / raw,
                root / raw,
                Path(__file__).resolve().parents[3] / raw,
                Path("/app") / raw,
            ])
        path = next((p for p in candidates if p.exists()), None)
        if path is None:
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("sportybet_seed_load_failed", path=str(path), error=str(exc))
            return None
        if isinstance(data, dict) and isinstance(data.get("events"), list):
            data["_seed"] = True
            return data
        return None

    async def load(self) -> dict[str, Any] | None:
        remote_missing = False
        if self.enabled:
            import httpx

            if await self._ensure_bucket():
                try:
                    if self._client is None:
                        self._client = httpx.AsyncClient(base_url=self.url, timeout=20.0)
                    response = await self._client.get(
                        f"/storage/v1/object/{self.bucket}/{self.object_path}",
                        headers=self._headers(),
                    )
                    if response.status_code == 200:
                        data = response.json()
                        if isinstance(data, dict) and isinstance(data.get("events"), list):
                            local = self._load_local_seed()
                            if local and local.get("events"):
                                remote_sports = {event.get("sport") for event in data["events"]}
                                local_basketball = [
                                    event for event in local["events"] if event.get("sport") == "basketball"
                                ]
                                if local_basketball and "basketball" not in remote_sports:
                                    existing_tids = {
                                        str(league.get("tid")) for league in data.get("leagues") or []
                                    }
                                    local_leagues = [
                                        league
                                        for league in local.get("leagues") or []
                                        if league.get("sport") == "basketball"
                                        and str(league.get("tid")) not in existing_tids
                                    ]
                                    data = {
                                        **data,
                                        "leagues": (data.get("leagues") or []) + local_leagues,
                                        "events": data["events"] + local_basketball,
                                    }
                                    logger.info(
                                        "sportybet_snapshot_basketball_merged",
                                        events=len(local_basketball),
                                    )
                            return data
                        logger.warning("sportybet_snapshot_invalid_payload")
                    elif response.status_code in (400, 404):
                        code = self._storage_error_code(response)
                        if code in ("", "404", "NoSuchKey", "not_found"):
                            remote_missing = True
                        else:
                            logger.warning("sportybet_snapshot_load_status", status=response.status_code, code=code, body=response.text[:120])
                    else:
                        logger.warning("sportybet_snapshot_load_status", status=response.status_code, body=response.text[:120])
                except Exception as exc:
                    logger.warning("sportybet_snapshot_load_failed", error=str(exc))
        local = self._load_local_seed()
        if local and local.get("events"):
            logger.info("sportybet_seed_loaded", events=len(local["events"]))
            if remote_missing:
                await self.save({key: value for key, value in local.items() if key != "_seed"})
            return local
        return None

    async def save(self, index: dict[str, Any]) -> None:
        if not self.enabled:
            return
        import httpx

        if not await self._ensure_bucket():
            return
        try:
            response = await self._client.post(
                f"/storage/v1/object/{self.bucket}/{self.object_path}",
                content=json.dumps(index).encode("utf-8"),
                headers={**self._headers(), "Content-Type": "application/json", "x-upsert": "true"},
            )
            if response.status_code >= 400:
                logger.warning(
                    "sportybet_snapshot_save_failed",
                    status=response.status_code,
                    code=self._storage_error_code(response),
                    body=response.text[:120],
                )
        except Exception as exc:
            logger.warning("sportybet_snapshot_save_failed", error=str(exc))


class SportyBetProvider(FootballProvider):
    slug = "sportybet"
    name = "SportyBet"
    capabilities = frozenset(
        {
            Capability.COUNTRIES,
            Capability.COMPETITIONS,
            Capability.SEASONS,
            Capability.TEAMS,
            Capability.FIXTURES,
            Capability.ODDS,
        }
    )

    def __init__(
        self,
        region: str | None = None,
        *,
        base_url: str | None = None,
        transport: Any = None,
        snapshot_store: Any = None,
    ) -> None:
        self.region = (region or settings.sportybet_region).lower()
        origin = (base_url or settings.sportybet_api_base_url).rstrip("/")
        self._transport = transport
        self._headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Accept-Language": "en-US,en;q=0.9",
            "Current-Country": self.region.upper(),
            "Origin": origin,
            "Referer": f"{origin}/{self.region}/sport/soccer",
        }
        self.http = ResilientHttpClient(
            origin,
            headers=self._headers,
            requests_per_minute=1200,
            timeout=20.0,
            transport=transport,
        )
        self.snapshot_store = snapshot_store
        self._index: dict[str, Any] | None = None
        self._index_at = 0.0
        self._detail_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._build_lock = asyncio.Lock()
        self._refresh_task: asyncio.Task[dict[str, Any]] | None = None
        self._blocked_until = 0.0

    def _merge_seed_basketball(self, index: dict[str, Any]) -> dict[str, Any]:
        if not index.get("events") or any(event.get("sport") == "basketball" for event in index["events"]):
            return index
        if self.snapshot_store is not None and not isinstance(self.snapshot_store, SportyBetScheduleStore):
            return index
        seed = SportyBetScheduleStore()._load_local_seed()
        local_basketball = [
            event for event in (seed or {}).get("events") or [] if event.get("sport") == "basketball"
        ]
        if not local_basketball:
            return index
        existing_tids = {str(league.get("tid")) for league in index.get("leagues") or []}
        local_leagues = [
            league
            for league in (seed or {}).get("leagues") or []
            if league.get("sport") == "basketball" and str(league.get("tid")) not in existing_tids
        ]
        merged = {
            **index,
            "leagues": (index.get("leagues") or []) + local_leagues,
            "events": index["events"] + local_basketball,
        }
        logger.info("sportybet_seed_basketball_merged", events=len(local_basketball))
        return merged

    async def get_event_index(self, *, force: bool = False) -> dict[str, Any]:
        now = asyncio.get_event_loop().time()
        if not force and self._index is not None and now - self._index_at < INDEX_TTL_SECONDS:
            return self._merge_seed_basketball(self._index)
        if not force and self._index is None:
            store = self.snapshot_store or SportyBetScheduleStore()
            snapshot = await store.load()
            age = self._snapshot_age(snapshot) if snapshot is not None else None
            max_age = INDEX_MAX_AGE_SECONDS * 30 if snapshot and snapshot.get("_seed") else INDEX_MAX_AGE_SECONDS
            if snapshot is not None and age is not None and age <= max_age and snapshot.get("events"):
                self._index = self._merge_seed_basketball(snapshot)
                # Seed snapshots should trigger an immediate refresh attempt but remain usable.
                self._index_at = (now - age) if not snapshot.get("_seed") else 0.0

        if self._refresh_task is not None and not self._refresh_task.done():
            if self._index is not None and not force:
                return self._merge_seed_basketball(self._index)
            return self._merge_seed_basketball(await self._refresh_task)

        self._refresh_task = asyncio.create_task(self._refresh_index())
        if self._index is not None and not force:
            # Match WinFullTime's stale-while-revalidate behavior. Code
            # generation can immediately match against the last good schedule
            # while a fresh scrape runs in the background.
            self._refresh_task.add_done_callback(self._log_background_refresh)
            return self._merge_seed_basketball(self._index)
        return self._merge_seed_basketball(await self._refresh_task)

    @staticmethod
    def _snapshot_age(snapshot: dict[str, Any]) -> float | None:
        try:
            fetched_at = datetime.fromisoformat(str(snapshot["fetched_at"]).replace("Z", "+00:00"))
            if fetched_at.tzinfo is None:
                fetched_at = fetched_at.replace(tzinfo=timezone.utc)
            return max(0.0, (datetime.now(timezone.utc) - fetched_at.astimezone(timezone.utc)).total_seconds())
        except (KeyError, TypeError, ValueError):
            return None

    def _log_background_refresh(self, task: asyncio.Task[dict[str, Any]]) -> None:
        try:
            task.result()
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.warning("sportybet_background_refresh_failed", error=str(exc))

    async def _refresh_index(self) -> dict[str, Any]:
        async with self._build_lock:
            index = await self._build_index()
            if not index.get("events"):
                if self._index and self._index.get("events"):
                    logger.warning("sportybet_refresh_empty_retaining_memory", cached_events=len(self._index["events"]))
                    return self._merge_seed_basketball(self._index)
                store = self.snapshot_store or SportyBetScheduleStore()
                snapshot = await store.load()
                if snapshot and snapshot.get("events"):
                    logger.warning("sportybet_refresh_empty_restored_snapshot", cached_events=len(snapshot["events"]))
                    self._index = self._merge_seed_basketball(snapshot)
                    self._index_at = 0.0
                    return self._index
                detail = "; ".join(index.get("build_errors") or [])
                suffix = f" ({detail})" if detail else ""
                raise ProviderError(f"SportyBet returned no scheduled events{suffix}")
            self._index = index
            self._index_at = asyncio.get_event_loop().time()
            store = self.snapshot_store or SportyBetScheduleStore()
            await store.save(index)
            return index

    async def close(self) -> None:
        if self._refresh_task is not None and not self._refresh_task.done():
            self._refresh_task.cancel()
            await asyncio.gather(self._refresh_task, return_exceptions=True)
        await self.http.close()

    async def get_event_markets(
        self,
        event_id: str,
        sport: str = "football",
        groups: tuple[str, ...] = ("Main",),
    ) -> dict[str, Any]:
        key = f"{event_id}::{sport}::{','.join(groups)}"
        now = asyncio.get_event_loop().time()
        cached = self._detail_cache.get(key)
        if cached and now - cached[0] < DETAIL_TTL_SECONDS:
            return cached[1]
        paths = LITE_PATHS.get(sport, LITE_PATHS["football"])
        template = paths["detail"].format(region=self.region, group="{group}")
        combined: dict[str, Any] = parse_event_markets("", sport)
        for group in groups:
            try:
                html = await self.http.request_text(template.format(group=group) + event_id)
            except Exception as exc:
                logger.debug("sportybet_event_detail_failed", event_id=event_id, group=group, error=str(exc))
                continue
            parsed = parse_event_markets(html, sport)
            for name in combined:
                if isinstance(combined[name], dict):
                    combined[name].update(parsed[name])
        if len(self._detail_cache) > 400:
            self._detail_cache.clear()
        self._detail_cache[key] = (now, combined)
        return combined

    async def _fetch_upcoming_events(self, client: ResilientHttpClient, *, sport_id: str = "sr:sport:1", timeline: int = 720, max_pages: int = MAX_UPCOMING_PAGES, market_ids: str | None = UPCOMING_MARKET_IDS) -> dict[str, Any]:
        path = f"/api/{self.region}/factsCenter/pcUpcomingEvents"
        params = {
            "sportId": sport_id,
            "pageSize": UPCOMING_PAGE_SIZE,
            "pageNum": 1,
            "todayGames": "false",
            "timeline": timeline,
            "_t": int(time.time() * 1000),
        }
        if market_ids:
            params["marketId"] = market_ids
        first = await client.request_json(path, params=params)
        if str(first.get("bizCode")) != "10000":
            raise ProviderError(f"Upcoming-events feed rejected request: {first.get('message') or first.get('innerMsg')}")
        data = first.get("data") or {}
        total = int(data.get("totalNum") or 0)
        pages = min(max_pages, max(1, (total + UPCOMING_PAGE_SIZE - 1) // UPCOMING_PAGE_SIZE))
        tournaments = list(data.get("tournaments") or [])
        if pages > 1:
            semaphore = asyncio.Semaphore(3)

            async def fetch_page(page: int) -> dict[str, Any]:
                async with semaphore:
                    return await client.request_json(
                        path,
                        params={**params, "pageNum": page, "_t": int(time.time() * 1000)},
                    )

            rest = await asyncio.gather(
                *(fetch_page(page) for page in range(2, pages + 1)),
                return_exceptions=True,
            )
            for item in rest:
                if isinstance(item, Exception):
                    logger.debug("sportybet_upcoming_events_page_failed", error=str(item), sport_id=sport_id)
                    continue
                if str(item.get("bizCode")) == "10000":
                    tournaments.extend((item.get("data") or {}).get("tournaments") or [])
        return {"bizCode": 10000, "data": {"totalNum": total, "tournaments": tournaments}}

    async def _fetch_basketball_index(self, client: ResilientHttpClient, origin: str) -> dict[str, Any]:
        for market_ids, timeline, max_pages in (
            (UPCOMING_MARKET_IDS, 72, 4),
            ("1,18", 120, 3),
        ):
            try:
                payload = await self._fetch_upcoming_events(
                    client, sport_id="sr:sport:2", timeline=timeline,
                    max_pages=max_pages, market_ids=market_ids,
                )
                index = parse_upcoming_events(payload)
                basketball_events = [event for event in index.get("events") or [] if event.get("sport") == "basketball"]
                if basketball_events:
                    return {
                        "leagues": index.get("leagues") or [],
                        "events": basketball_events,
                    }
            except Exception as exc:
                logger.warning("sportybet_basketball_json_index_failed", origin=origin, market_ids=market_ids, error=str(exc))
        return {"leagues": [], "events": []}

    async def _build_index_from_json(self) -> dict[str, Any]:
        origins = [self.http.base_url]
        if ALT_API_ORIGIN not in origins:
            origins.append(ALT_API_ORIGIN)
        last_error: Exception | None = None
        football_index: dict[str, Any] | None = None
        basketball_index: dict[str, Any] = {"leagues": [], "events": []}
        for origin in origins:
            client = (
                self.http
                if origin == self.http.base_url
                else ResilientHttpClient(
                    origin,
                    headers=self._headers,
                    requests_per_minute=180,
                    timeout=20.0,
                    max_retries=self.http.max_retries,
                    transport=self._transport,
                )
            )
            try:
                if football_index is None:
                    football_payload = await self._fetch_upcoming_events(client, sport_id="sr:sport:1", timeline=720, max_pages=MAX_UPCOMING_PAGES)
                    football_index = parse_upcoming_events(football_payload)
                candidate = await self._fetch_basketball_index(client, origin)
                if candidate.get("events"):
                    basketball_index = candidate
                    break
            except Exception as exc:
                last_error = exc
                logger.warning("sportybet_json_index_failed", origin=origin, error=str(exc))
            finally:
                if client is not self.http:
                    await client.close()
        if football_index and not basketball_index.get("events"):
            try:
                html_basketball = await self._build_index_from_html(sports=("basketball",))
                html_events = [event for event in html_basketball.get("events") or [] if event.get("sport") == "basketball"]
                if html_events:
                    basketball_index = {"events": html_events, "leagues": html_basketball.get("leagues") or []}
            except Exception as exc:
                logger.warning("sportybet_basketball_html_index_failed", error=str(exc))
        events = (football_index.get("events") or []) + (basketball_index.get("events") or []) if football_index else []
        leagues = (football_index.get("leagues") or []) + (basketball_index.get("leagues") or []) if football_index else []
        if events:
            return {"fetched_at": datetime.now(timezone.utc).isoformat(), "leagues": leagues, "events": events}
        raise last_error or ProviderError("Upcoming-events feed unavailable")

    async def _build_index_from_html(self, *, sports: tuple[str, ...] | None = None) -> dict[str, Any]:
        events: list[dict[str, Any]] = []
        leagues: list[dict[str, Any]] = []
        semaphore = asyncio.Semaphore(LEAGUE_CONCURRENCY)
        league_failures = 0

        async def fetch_text(path: str) -> str:
            async with semaphore:
                return await self.http.request_text(path)

        for sport, paths in LITE_PATHS.items():
            if sports is not None and sport not in sports:
                continue
            league_path = paths["league_list"].format(region=self.region)
            try:
                league_html = await self.http.request_text(league_path)
            except Exception as exc:
                logger.warning("sportybet_league_list_failed", sport=sport, error=str(exc))
                continue
            sport_leagues = parse_league_list(league_html)[:MAX_LEAGUES]
            for league in sport_leagues:
                league["sport"] = sport
            leagues.extend(sport_leagues)

            async def load_league(league: dict[str, Any]) -> list[dict[str, Any]]:
                nonlocal league_failures
                tid = league["tid"]
                try:
                    html = await fetch_text(paths["events_main"].format(region=self.region) + tid)
                    parsed = parse_event_index(html, sport)
                except Exception as exc:
                    league_failures += 1
                    logger.debug("sportybet_events_failed", tid=tid, error=str(exc))
                    return []
                try:
                    ou_html = await fetch_text(paths["events_ou"].format(region=self.region) + tid)
                    totals = parse_totals_markets(ou_html)
                except Exception:
                    totals = {}
                for event in parsed:
                    event["tid"] = tid
                    event["totals"] = totals.get(event["event_id"], {})
                return parsed

            results = await asyncio.gather(*(load_league(item) for item in sport_leagues))
            for batch in results:
                events.extend(batch)
        return {
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "leagues": leagues,
            "events": events,
            "league_failures": league_failures,
        }

    async def _build_index(self) -> dict[str, Any]:
        now = asyncio.get_event_loop().time()
        if now < self._blocked_until:
            logger.warning("sportybet_refresh_skipped_waf_cooldown", remaining=round(self._blocked_until - now))
            return {"fetched_at": datetime.now(timezone.utc).isoformat(), "leagues": [], "events": [], "build_errors": ["waf:cooldown"]}
        errors: list[str] = []
        try:
            index = await self._build_index_from_json()
            if index.get("events"):
                self._blocked_until = 0.0
                logger.info(
                    "sportybet_index_built",
                    source="json",
                    leagues=len(index["leagues"]),
                    events=len(index["events"]),
                )
                return index
            errors.append("json:empty")
            logger.warning("sportybet_json_index_empty")
        except Exception as exc:
            errors.append(f"json:{type(exc).__name__}:{exc}")
            logger.warning("sportybet_json_index_failed", error=str(exc))
        if any("202" in err for err in errors):
            try:
                html_after_202 = await self._build_index_from_html()
                if html_after_202.get("events"):
                    logger.info(
                        "sportybet_index_built",
                        source="html_after_json_202",
                        leagues=len(html_after_202["leagues"]),
                        events=len(html_after_202["events"]),
                        league_failures=html_after_202.get("league_failures", 0),
                    )
                    return html_after_202
                errors.extend(html_after_202.get("build_errors") or [])
            except Exception as exc:
                errors.append(f"html:{type(exc).__name__}:{exc}")
                logger.warning("sportybet_html_index_failed", error=str(exc))
            self._blocked_until = asyncio.get_event_loop().time() + 300.0
            return {"fetched_at": datetime.now(timezone.utc).isoformat(), "leagues": [], "events": [], "build_errors": errors}
        index = await self._build_index_from_html()
        logger.info(
            "sportybet_index_built",
            source="html",
            leagues=len(index["leagues"]),
            events=len(index["events"]),
            league_failures=index.get("league_failures", 0),
        )
        if not index.get("events") and errors:
            index["build_errors"] = errors
        if any("202" in err for err in index.get("build_errors", [])):
            self._blocked_until = asyncio.get_event_loop().time() + 300.0
        return index

    def _competitions(self, index: dict[str, Any]) -> list[dict[str, Any]]:
        seen: dict[str, dict[str, Any]] = {}
        for league in index.get("leagues", []):
            if league.get("sport") != "football":
                continue
            tid = str(league["tid"])
            country = _slug(league.get("country") or "International")
            seen.setdefault(tid, {
                "external_id": tid,
                "name": league.get("competition") or league.get("name") or tid,
                "country": league.get("country") or "International",
                "country_external_id": country,
                "short_name": None,
                "competition_type": "league",
            })
        for event in self._football_events(index):
            tid = str(event.get("tid") or "")
            if not tid:
                continue
            country = event.get("country") or "International"
            seen.setdefault(tid, {
                "external_id": tid,
                "name": event.get("competition") or event.get("league") or tid,
                "country": country,
                "country_external_id": _slug(country),
                "short_name": None,
                "competition_type": "league",
            })
        return list(seen.values())

    def _football_events(self, index: dict[str, Any]) -> list[dict[str, Any]]:
        return [e for e in index.get("events", []) if e.get("sport") == "football"]

    def _team_id(self, name: str) -> str:
        return f"sbteam:{_slug(name)}"

    @staticmethod
    def _season_id(competition_id: str, kickoff_at: str) -> str:
        return f"{competition_id}:{kickoff_at[:4]}"

    async def get_countries(self) -> list[ProviderCountry]:
        index = await self.get_event_index()
        seen: dict[str, str] = {}
        for comp in self._competitions(index):
            country_id = comp["country_external_id"] or "unknown"
            seen.setdefault(country_id, comp.get("country") or country_id.replace("-", " ").title())
        return sorted(
            [ProviderCountry(external_id=key, name=name, code=name[:3].upper()) for key, name in seen.items()],
            key=lambda c: c.name,
        )

    async def get_competitions(self, country_external_id: str | None = None) -> list[ProviderCompetition]:
        index = await self.get_event_index()
        items = self._competitions(index)
        if country_external_id is not None:
            items = [c for c in items if c["country_external_id"] == country_external_id]
        return [ProviderCompetition(**{k: v for k, v in c.items() if k != "country"}) for c in items]

    async def get_seasons(self, competition_external_id: str) -> list[ProviderSeason]:
        year = datetime.now(timezone.utc).year
        return [
            ProviderSeason(
                external_id=f"{competition_external_id}:{year}",
                competition_external_id=competition_external_id,
                name=str(year),
                year=year,
                is_current=True,
            )
        ]

    async def get_teams(self, competition_external_id: str, season_external_id: str | None = None) -> list[ProviderTeam]:
        index = await self.get_event_index()
        seen: dict[str, str] = {}
        for event in self._football_events(index):
            if str(event.get("tid") or "") != str(competition_external_id):
                continue
            for name in (event["home"], event["away"]):
                seen[self._team_id(name)] = name
        return [ProviderTeam(external_id=key, name=name) for key, name in seen.items()]

    async def get_fixtures(
        self,
        *,
        date: str | None = None,
        competition_external_id: str | None = None,
        season_external_id: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> list[ProviderFixture]:
        index = await self.get_event_index()
        items: list[ProviderFixture] = []
        for event in self._football_events(index):
            tid = event.get("tid")
            if not tid:
                continue
            comp_id = str(tid)
            kickoff = event.get("kickoff_at") or ""
            season_id = self._season_id(comp_id, kickoff)
            if competition_external_id and comp_id != str(competition_external_id):
                continue
            if season_external_id and season_id != str(season_external_id):
                continue
            if date and kickoff[:10] != date:
                continue
            if from_date and kickoff[:10] < from_date:
                continue
            if to_date and kickoff[:10] > to_date:
                continue
            raw = {
                "event_id": event["event_id"],
                "league": event.get("league"),
                "odds": event.get("odds") or {},
                "outcomes": event.get("outcomes") or [],
                "totals": event.get("totals") or {},
                "kickoff_at": kickoff,
            }
            items.append(
                ProviderFixture(
                    external_id=event["event_id"],
                    competition_external_id=comp_id,
                    season_external_id=season_id,
                    home_team_external_id=self._team_id(event["home"]),
                    away_team_external_id=self._team_id(event["away"]),
                    kickoff_at=kickoff,
                    status=normalise_status(event.get("status")) if event.get("status") else "scheduled",
                    raw=raw,
                )
            )
        return items

    async def get_odds(self, fixture_external_id: str) -> list[ProviderOdds]:
        index = await self.get_event_index()
        captured_at = datetime.now(timezone.utc).isoformat()
        result: list[ProviderOdds] = []
        for event in self._football_events(index):
            if event["event_id"] != str(fixture_external_id):
                continue
            for outcome in event.get("outcomes") or []:
                result.append(
                    ProviderOdds(
                        fixture_external_id=fixture_external_id,
                        market=str(outcome["market_id"]),
                        selection=str(outcome["outcome_id"]),
                        odds=float(outcome["odds"]),
                        bookmaker=self.name,
                        captured_at=captured_at,
                    )
                )
            for line, sides in (event.get("totals") or {}).items():
                for side in sides.values():
                    result.append(
                        ProviderOdds(
                            fixture_external_id=fixture_external_id,
                            market=str(side["market_id"]),
                            selection=f"{'Over' if side['outcome_id'] == '12' else 'Under'} {line}",
                            odds=float(side["odds"]),
                            bookmaker=self.name,
                            captured_at=captured_at,
                        )
                    )
        return result
