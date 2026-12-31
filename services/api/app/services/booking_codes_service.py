from __future__ import annotations

import asyncio
import json
import math
import random
import re
import shutil
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.models import Competition, Fixture, Prediction, PredictionEvaluation, StrategyPick, StrategyRun, Team
from app.models.accumulators import Accumulator, AccumulatorLeg
from app.providers.base import ProviderError
from app.providers.http_client import ProviderAcceptedError
from app.providers.http_client import ResilientHttpClient
from app.providers.sportybet import SportyBetProvider
from app.services.selection_verification import IndependentSelectionVerifier

logger = get_logger("services.booking_codes")

DOUBLE_CHANCE_OUTCOMES = {"HOME_DRAW": "9", "HOME_AWAY": "10", "DRAW_AWAY": "11"}
DOUBLE_CHANCE_SIGNS = {"HOME_DRAW": "1X", "HOME_AWAY": "12", "DRAW_AWAY": "X2"}
ONE_X_TWO_OUTCOMES = {"HOME": "1", "DRAW": "2", "AWAY": "3"}
SUPPORTED_MARKETS = frozenset({"1X2", "DOUBLE_CHANCE", "OVER_UNDER", "MATCH_GOALS", "BTTS", "DNB", "CORNERS", "CARDS", "FOULS"})
MIN_LEG_ODDS = 1.06
MAX_OPTIMIZER_CANDIDATES = 60
MAX_ITERATIONS = 40000
TARGET_TOLERANCE = 0.10
MIN_SAMPLE_SIZE = 6
MAX_LEARNING_DELTA = 0.22
SAFE_MARKET_FACTORS = {
    "1X2": 1.00,
    "DOUBLE_CHANCE": 1.08,
    "OVER_UNDER": 1.03,
    "BTTS": 0.98,
    "DNB": 1.04,
    "MATCH_GOALS": 1.00,
    "CORNERS": 0.99,
    "CARDS": 0.94,
    "FOULS": 0.94,
}
CLUB_TOKEN = (
    r"fc|sc|cf|afc|cd|ca|cs|csd|cfc|ce|cp|fk|sk|ss|ssc|as|ac|usc|us|uv|sd|ud|rc|rcd|rca|rcb|"
    r"vfl|sv|tsg|fsv|bsc|ml|if|ik|ob|mb|spv|sge|aik|crr|ccc"
)
LEAD_TOKEN = r"[a-z]{2,4}"
PREFIX_RE = re.compile(rf"^(?:{LEAD_TOKEN}\s+)?(?:{CLUB_TOKEN})\s+")
SUFFIX_RE = re.compile(rf"\s+(?:{CLUB_TOKEN})$")
WOMENS_RE = re.compile(r"(^|\s)(w|women|woman|womens|femenina|femenino|ladies)(\s|$)")
WOMENS_TOKEN_RE = re.compile(r"^(w|women|woman|womens|femenina|femenino|ladies)$")
SQUAD_II_RE = re.compile(r"^(ii|2|b)$")
SQUAD_III_RE = re.compile(r"^(iii|3)$")
SQUAD_U_RE = re.compile(r"^u(1[6-9]|2[0-3])$")
SQUAD_WORD_RE = re.compile(r"^(reserves?|reservas?|castilla|nextgen|academy|academia|primavera|juvenil)$")
COUNTRY_CODES = {
    "URU": ("uruguay",), "COL": ("colombia",), "BRA": ("brazil", "brasil"),
    "BFA": ("brazil", "brasil"), "ARG": ("argentina",), "CHI": ("chile",),
    "PER": ("peru",), "PAR": ("paraguay",), "ECU": ("ecuador",), "BOL": ("bolivia",),
    "VEN": ("venezuela",), "MEX": ("mexico",), "USA": ("united states", "usa"),
    "CAN": ("canada",), "CRC": ("costa rica",), "PAN": ("panama",),
    "GUA": ("guatemala",), "HON": ("honduras",), "SLV": ("el salvador",),
    "NIC": ("nicaragua",), "COS": ("costa rica",), "JAM": ("jamaica",),
    "TRI": ("trinidad",), "HAI": ("haiti",), "DOM": ("dominican",),
    "ESP": ("spain",), "POR": ("portugal",), "FRA": ("france",), "GER": ("germany",),
    "ITA": ("italy",), "NED": ("netherlands",), "BEL": ("belgium",), "SUI": ("switzerland",),
    "AUT": ("austria",), "POL": ("poland",), "CZE": ("czech",), "SVK": ("slovakia",),
    "HUN": ("hungary",), "ROU": ("romania",), "BUL": ("bulgaria",), "SRB": ("serbia",),
    "CRO": ("croatia",), "GRE": ("greece",), "TUR": ("turkey",), "UKR": ("ukraine",),
    "RUS": ("russia",), "SWE": ("sweden",), "NOR": ("norway",), "DEN": ("denmark",),
    "FIN": ("finland",), "IRL": ("ireland",), "SCO": ("scotland",), "WAL": ("wales",),
    "ISL": ("iceland",), "ISR": ("israel",), "CYP": ("cyprus",), "LUX": ("luxembourg",),
    "RSA": ("south africa",), "EGY": ("egypt",), "MAR": ("morocco",), "TUN": ("tunisia",),
    "ALG": ("algeria",), "NGA": ("nigeria",), "GHA": ("ghana",), "CIV": ("ivory coast",),
    "SEN": ("senegal",), "MLI": ("mali",), "CMR": ("cameroon",), "COD": ("dr congo",),
    "AUS": ("australia",), "NZL": ("new zealand",), "JPN": ("japan",), "KOR": ("south korea",),
    "CHN": ("china",), "THA": ("thailand",), "VIE": ("vietnam",), "IDN": ("indonesia",),
    "PHI": ("philippines",), "MYS": ("malaysia",), "SGP": ("singapore",), "IND": ("india",),
    "UZB": ("uzbekistan",), "KAZ": ("kazakhstan",), "AZE": ("azerbaijan",), "GEO": ("georgia",),
    "ARM": ("armenia",), "LTU": ("lithuania",), "LVA": ("latvia",), "EST": ("estonia",),
    "BLR": ("belarus",), "MDA": ("moldova",), "ALB": ("albania",), "SVN": ("slovenia",),
    "BIH": ("bosnia",), "MKD": ("north macedonia",), "MNE": ("montenegro",),
    "KOS": ("kosovo",), "NIR": ("northern ireland",), "CYP2": ("cyprus",), "WAL2": ("wales",),
}


def _slug(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (value or "").strip().lower()).strip("-")


def _fold_name(name: str | None, apostrophe: str = " ") -> str:
    text = unicodedata.normalize("NFD", str(name or ""))
    text = "".join(char for char in text if unicodedata.category(char) != "Mn").lower()
    text = re.sub(r"[''`\u2019\u02bc]", apostrophe, text)
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _strip_club_tokens(value: str) -> str:
    result = value
    for _ in range(4):
        before = result
        result = SUFFIX_RE.sub("", PREFIX_RE.sub("", result)).strip()
        if result == before:
            break
    return result


def _strip_womens_tokens(value: str) -> str:
    return " ".join(token for token in value.split(" ") if token and not WOMENS_TOKEN_RE.match(token)).strip()


def _name_variants(name: str | None) -> list[str]:
    variants: set[str] = set()
    for apostrophe in ("", " "):
        folded = _strip_womens_tokens(_fold_name(name, apostrophe))
        stripped = _strip_womens_tokens(_strip_club_tokens(folded))
        if stripped:
            variants.add(stripped)
        if folded and folded != stripped:
            variants.add(folded)
    return list(variants)


def _sporty_key(name: str | None) -> str:
    variants = _name_variants(name)
    return variants[0] if variants else ""


def _token_set(value: str) -> set[str]:
    return set(value.split(" ")) - {""}


def _same_club(a: str | None, b: str | None) -> bool:
    a_variants = _name_variants(a)
    b_variants = _name_variants(b)
    if set(a_variants) & set(b_variants):
        return True
    a_tokens = _token_set(_strip_club_tokens(a_variants[0])) if a_variants else set()
    b_tokens = _token_set(_strip_club_tokens(b_variants[0])) if b_variants else set()
    if not a_tokens or not b_tokens:
        return False
    return a_tokens.issubset(b_tokens) or b_tokens.issubset(a_tokens)


def _is_womens(name: str | None) -> bool:
    return bool(WOMENS_RE.search(_fold_name(name, " ")))


def _fore_country_names(name: str | None) -> tuple[str, ...] | None:
    match = re.search(r"\(([a-z]{2,4})\)", str(name or ""), re.IGNORECASE)
    if not match:
        return None
    return COUNTRY_CODES.get(match.group(1).upper())


def _sporty_country(league: str | None) -> str | None:
    first = str(league or "").split(" - ")[0].strip()
    return first if first and first.lower() != "international" else None


def _countries_compatible(name: str | None, league: str | None) -> bool:
    names = _fore_country_names(name)
    country = _sporty_country(league)
    if not names or not country:
        return True
    hay = country.lower()
    return any(candidate in hay for candidate in names)


def _squad_level(name: str | None) -> str:
    for token in _fold_name(name, " ").split(" "):
        if SQUAD_U_RE.match(token):
            return token
        if SQUAD_II_RE.match(token):
            return "ii"
        if SQUAD_III_RE.match(token):
            return "iii"
        if SQUAD_WORD_RE.match(token):
            return token
    return ""


def _is_womens_league(league: str | None) -> bool:
    return bool(re.search(r"women|femenina|ladies", str(league or ""), re.IGNORECASE))


def build_event_index(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_date: dict[str, dict[str, Any]] = {}
    for event in events:
        date = event.get("date") or ""
        if not date:
            continue
        bucket = by_date.setdefault(date, {"keys": set(), "events": []})
        for home in _name_variants(event.get("home")):
            for away in _name_variants(event.get("away")):
                bucket["keys"].add(f"{home} | {away}")
        league = event.get("league") or ""
        bucket["events"].append({
            "event": event,
            "league": league,
            "country": _sporty_country(league),
            "womens": _is_womens_league(league) or _is_womens(event.get("home")) or _is_womens(event.get("away")),
            "home_level": _squad_level(event.get("home")),
            "away_level": _squad_level(event.get("away")),
            "home_variants": _name_variants(event.get("home")),
            "away_variants": _name_variants(event.get("away")),
        })
    return by_date


def find_event(
    by_date: dict[str, dict[str, Any]],
    date: str | None,
    home: str | None,
    away: str | None,
) -> dict[str, Any] | None:
    if not date or not home or not away:
        return None
    bucket = by_date.get(date)
    if not bucket:
        return None
    womens = _is_womens(home) or _is_womens(away)
    home_level = _squad_level(home)
    away_level = _squad_level(away)

    def compatible(item: dict[str, Any]) -> bool:
        return (
            item["womens"] == womens
            and item["home_level"] == home_level
            and item["away_level"] == away_level
            and _countries_compatible(home, item["league"])
            and _countries_compatible(away, item["league"])
        )

    home_variants = _name_variants(home)
    away_variants = _name_variants(away)
    for h in home_variants:
        for a in away_variants:
            if f"{h} | {a}" not in bucket["keys"]:
                continue
            for item in bucket["events"]:
                if h in item["home_variants"] and a in item["away_variants"] and compatible(item):
                    return item["event"]

    hits = [
        item["event"] for item in bucket["events"]
        if compatible(item) and _same_club(home, item["event"].get("home")) and _same_club(away, item["event"].get("away"))
    ]
    return hits[0] if len(hits) == 1 else None


def _market_family(market: str) -> str:
    market = (market or "").upper()
    if market.startswith("DOUBLE_CHANCE") or market.startswith("DC_"):
        return "DOUBLE_CHANCE"
    if market.startswith("1X2") or market.startswith("MONEYLINE") or market.startswith("HT_") or market.startswith("HTFT_"):
        return "1X2"
    if market.startswith("BTTS") or market.startswith("GG_NG") or market.startswith("BOTH_TEAMS"):
        return "BTTS"
    if market.startswith("DNB") or "DRAW_NO_BET" in market:
        return "DNB"
    if market.startswith("TOTAL_CORNERS") or market.startswith("TEAM_CORNERS") or "CORNER" in market:
        return "CORNERS"
    if market.startswith("CARDS_"):
        return "CARDS"
    if "FOULS" in market:
        return "FOULS"
    if re.fullmatch(r"(OVER|UNDER)_[0-9]+(?:\.[0-9]+)?", market) or "GOALS" in market or market.startswith("TEAM_TO_SCORE") or market.startswith("CLEAN_SHEET") or market.startswith("FIRST_HALF_"):
        return "OVER_UNDER"
    return "OTHER"


def _event_native_map(event: dict[str, Any]) -> dict[tuple[str, str | None], dict[str, Any]]:
    markets = event.get("markets") or {}
    rows: dict[tuple[str, str | None], dict[str, Any]] = {}
    for lines in markets.get("over_under", {}).values():
        for side_row in lines.values():
            rows[(str(side_row["market_id"]), str(side_row.get("specifier")))] = side_row
    for family in ("double_chance", "btts", "draw_no_bet", "corners", "bookings", "corners_1x2", "highest_scoring_half"):
        for row in (markets.get(family) or {}).values():
            if isinstance(row, dict) and row.get("market_id") and row.get("outcome_id"):
                rows[(str(row["market_id"]), str(row.get("specifier")))] = row
    return rows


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
    markets = event.get("markets") or {}
    if market.startswith("1X2_"):
        market_selection = market.removeprefix("1X2_")
        outcome = ONE_X_TWO_OUTCOMES.get(market_selection)
        if selection not in {market_selection, outcome} or not outcome:
            return None
        return {"eventId": event_id, "marketId": "1", "specifier": None, "outcomeId": outcome}
    if market.startswith("DOUBLE_CHANCE_"):
        market_selection = market.removeprefix("DOUBLE_CHANCE_")
        outcome = DOUBLE_CHANCE_OUTCOMES.get(market_selection)
        sign = DOUBLE_CHANCE_SIGNS.get(market_selection)
        if selection not in {market_selection, outcome, sign} or not outcome:
            return None
        native = (markets.get("double_chance") or {}).get(sign)
        if native:
            return {
                "eventId": event_id,
                "marketId": str(native["market_id"]),
                "specifier": None,
                "outcomeId": str(native["outcome_id"]),
            }
        return {"eventId": event_id, "marketId": "10", "specifier": None, "outcomeId": outcome}
    ou_match = re.fullmatch(r"(OVER|UNDER)_([0-9]+(?:\.[0-9]+)?)", market)
    if ou_match:
        side, line = ou_match.group(1), ou_match.group(2)
        if selection not in {side, "YES" if side == "OVER" else "NO"}:
            return None
        key = "over" if side == "OVER" else "under"
        native = (event.get("totals") or {}).get(line, {}).get(key)
        if not native:
            native = (markets.get("over_under") or {}).get(f"total={line}", {}).get(key)
        if not native or str(native.get("market_id")) not in {"18", "225"}:
            return None
        return {
            "eventId": event_id,
            "marketId": str(native["market_id"]),
            "outcomeId": str(native["outcome_id"]),
            "specifier": str(native["specifier"]),
        }
    if market in {"BTTS_YES", "BTTS_NO", "GG_YES", "GG_NO", "BOTH_TEAMS_TO_SCORE_YES", "BOTH_TEAMS_TO_SCORE_NO"}:
        side = "no" if market.endswith("_NO") else "yes"
        native = (markets.get("btts") or {}).get(side)
        if native:
            return {"eventId": event_id, "marketId": str(native["market_id"]), "specifier": None, "outcomeId": str(native["outcome_id"])}
    if market in {"DNB_HOME", "DNB_AWAY", "DRAW_NO_BET_HOME", "DRAW_NO_BET_AWAY"}:
        side = "2" if market.endswith("AWAY") else "1"
        native = (markets.get("draw_no_bet") or {}).get(side)
        if native:
            return {"eventId": event_id, "marketId": str(native["market_id"]), "specifier": None, "outcomeId": str(native["outcome_id"])}
    corner_total = re.fullmatch(r"TOTAL_CORNERS_(OVER|UNDER)_([0-9]+(?:\.[0-9]+)?)", market)
    if corner_total:
        side, line = corner_total.groups()
        key = side.lower()
        native = (markets.get("corners") or {}).get(f"total={line}", {}).get(key)
        if native:
            return {"eventId": event_id, "marketId": str(native["market_id"]), "outcomeId": str(native["outcome_id"]), "specifier": str(native["specifier"])}
    return None


def event_native_candidates(event: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    """Enumerate SportyBet-native markets that can be independently graded."""
    markets = event.get("markets") or {}
    results: list[tuple[str, str, dict[str, Any]]] = []
    seen: set[tuple[str, str, str | None]] = set()

    def add(market: str, selection: str, native: dict[str, Any] | None) -> None:
        if not native or not native.get("market_id") or not native.get("outcome_id"):
            return
        key = (str(native["market_id"]), str(native.get("outcome_id")), str(native.get("specifier")))
        if key in seen:
            return
        seen.add(key)
        results.append((market, selection, {
            "eventId": str(event["event_id"]),
            "marketId": str(native["market_id"]),
            "outcomeId": str(native["outcome_id"]),
            "specifier": native.get("specifier"),
        }))

    sport = str(event.get("sport") or "football")
    if sport == "basketball":
        moneyline = (markets.get("moneyline") or {})
        for side, sign, key in (("HOME", "1", "home"), ("AWAY", "2", "away")):
            native = moneyline.get(key)
            if not native:
                # fallback: find market 1 outcome by odds sign
                try:
                    has_price = float((event.get("odds") or {}).get(sign) or 0) > 1
                except (TypeError, ValueError):
                    has_price = False
                if has_price:
                    # try to locate actual outcome id from outcomes list
                    outcome_id = None
                    for o in (event.get("outcomes") or []):
                        if str(o.get("market_id")) == "1":
                            # map by desc/heuristic not available here; use common basketball ids
                            pass
                    if side == "HOME":
                        native = {"market_id": "1", "outcome_id": "1", "specifier": None}
                    else:
                        native = {"market_id": "1", "outcome_id": "2", "specifier": None}
            if native:
                add(f"1X2_{side}", side, native)
        for side, key in (("OVER", "over"), ("UNDER", "under")):
            for line, row in (event.get("totals") or {}).items():
                add(f"{side}_{line}", side, row.get(key))
        return results
    for side, sign in (("HOME", "1"), ("DRAW", "X"), ("AWAY", "2")):
        try:
            has_price = float((event.get("odds") or {}).get(sign) or 0) > 1
        except (TypeError, ValueError):
            has_price = False
        if has_price:
            add(f"1X2_{side}", side, {"market_id": "1", "outcome_id": ONE_X_TWO_OUTCOMES[side], "specifier": None})
    for market_selection, sign in DOUBLE_CHANCE_SIGNS.items():
        add(f"DOUBLE_CHANCE_{market_selection}", market_selection, (markets.get("double_chance") or {}).get(sign))
    for side, key in (("HOME", "1"), ("AWAY", "2")):
        add(f"DNB_{side}", side, (markets.get("draw_no_bet") or {}).get(key))
    for side, key in (("YES", "yes"), ("NO", "no")):
        add(f"BTTS_{side}", side, (markets.get("btts") or {}).get(key))
    for side, key in (("OVER", "over"), ("UNDER", "under")):
        for line, row in (event.get("totals") or {}).items():
            add(f"{side}_{line}", side, row.get(key))
        for specifier, row in (markets.get("over_under") or {}).items():
            if specifier.startswith("total="):
                add(f"{side}_{specifier.removeprefix('total=')}", side, row.get(key))
        for specifier, row in (markets.get("corners") or {}).items():
            if specifier.startswith("total="):
                add(f"TOTAL_CORNERS_{side}_{specifier.removeprefix('total=')}", side, row.get(key))
        for specifier, row in (markets.get("bookings") or {}).items():
            if specifier.startswith("total=") and "point" not in str(specifier).lower():
                add(f"CARDS_{side}_{specifier.removeprefix('total=')}", side, row.get(key))
        for specifier, row in (markets.get("fouls") or {}).items():
            if specifier.startswith("total="):
                add(f"TOTAL_FOULS_{side}_{specifier.removeprefix('total=')}", side, row.get(key))
        for team_side in ("home", "away"):
            for specifier, row in ((markets.get("team_corners") or {}).get(team_side) or {}).items():
                if specifier.startswith("total="):
                    add(f"TEAM_CORNERS_{side}_{specifier.removeprefix('total=')}_{team_side.upper()}", side, row.get(key))
    return results


class SportyBetBookingClient:
    def __init__(self, region: str | None = None, *, base_url: str | None = None, transport: Any = None) -> None:
        self.region = (region or settings.sportybet_region).lower()
        origin = (base_url or settings.sportybet_api_base_url).rstrip("/")
        self._origins = [origin]
        alt = "https://mobile.sportybet.com"
        if alt not in self._origins:
            self._origins.append(alt)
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
        self.http = self._client_for(origin, self._headers)

    def _client_for(self, origin: str, headers: dict[str, str]) -> ResilientHttpClient:
        return ResilientHttpClient(
            origin,
            headers={**headers, "Origin": origin, "Referer": f"{origin}/{self.region}/sport/soccer"},
            requests_per_minute=120,
            timeout=20.0,
            transport=self._transport,
        )

    async def _with_origins(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        last_error: Exception | None = None
        for origin in self._origins:
            client = self.http if origin == self.http.base_url else self._client_for(origin, self._headers)
            try:
                if method == "post":
                    if self._transport is not None:
                        return await client.post_json(path, payload or {})
                    return await self._post_with_node(origin, path, payload or {})
                return await client.request_json(path)
            except ProviderAcceptedError:
                # SportyBet's 202 is not a completed booking-code response.
                # Do not replay the same slip at another origin; allow the
                # caller's combination healing to try a different selection set.
                raise
            except Exception as exc:
                last_error = exc
                logger.warning("sportybet_booking_origin_failed", origin=origin, path=path, error=str(exc))
            finally:
                if client is not self.http:
                    await client.close()
        raise last_error or ProviderError("SportyBet could not complete the booking request")

    async def _post_with_node(self, origin: str, path: str, payload: dict[str, Any]) -> Any:
        """Use the same Node/Axios request stack as WinFullTime for share creation."""
        node = shutil.which("node")
        script = Path(__file__).resolve().parents[2] / "sportybet_share.js"
        if not node or not script.is_file():
            raise ProviderError("Node/Axios SportyBet share transport is unavailable")

        process = await asyncio.create_subprocess_exec(
            node,
            str(script),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        body = json.dumps({
            "url": f"{origin}{path}",
            "payload": payload,
            "headers": self._headers | {
                "Origin": origin,
                "Referer": f"{origin}/{self.region}/sport/soccer",
            },
        }).encode("utf-8")
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(body), timeout=25)
        except TimeoutError as exc:
            process.kill()
            await process.wait()
            raise ProviderError("SportyBet share request timed out") from exc
        if process.returncode != 0:
            detail = stderr.decode("utf-8", errors="replace")[:240].strip()
            raise ProviderError(f"SportyBet Node/Axios request failed: {detail or 'unknown error'}")
        try:
            response = json.loads(stdout)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ProviderError("SportyBet Node/Axios returned an invalid response") from exc

        status = int(response.get("status") or 0)
        if status == 202:
            raise ProviderAcceptedError(f"Provider accepted request but did not complete it (HTTP 202) for {path}")
        if status == 429:
            raise ProviderError("Provider rate limit exceeded")
        if status == 403:
            raise ProviderError(f"Provider blocked request 403 for {path}")
        if status >= 500:
            raise ProviderError(f"Provider server error {status}")
        if status >= 400 or status < 200:
            raise ProviderError(f"Provider client error {status} for {path}")
        return response.get("data")

    async def create_code(self, selections: list[dict[str, Any]]) -> dict[str, Any]:
        if not selections:
            raise ValueError("Cannot create a SportyBet code without resolved selections")
        path = f"/api/{self.region}/orders/share"
        data = await self._with_origins("post", path, {"selections": selections})
        if not isinstance(data, dict):
            raise ValueError("SportyBet returned an invalid booking-code response")
        inner_message = str(data.get("innerMsg") or "").strip().lower()
        if "invalid" in inner_message:
            raise ValueError(f"SportyBet rejected the selections: {data.get('innerMsg')}")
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
        return await self._with_origins("get", path)

    async def close(self) -> None:
        await self.http.close()


def _pick_reason(item: dict[str, Any]) -> str:
    market = str(item.get("market") or "")
    selection = str(item.get("selection") or "")
    ev = item.get("independent_verification") or {}
    reason = str(ev.get("reason") or "").strip()
    parts: list[str] = []
    base = f"{market.replace('_', ' ').title()} - {selection.replace('_', ' ').title()}"
    if reason:
        parts.append(f"{base} was selected. {reason}.")
    else:
        parts.append(f"{base} was selected from the qualified evidence pool.")
    odds = item.get("odds")
    if odds:
        parts.append(f"Current SportyBet odds: {float(odds):.2f}.")
    sources = [str(x).replace('_', ' ') for x in (item.get("evidence_sources") or []) if str(x)]
    if sources:
        parts.append("Evidence: " + ", ".join(sources) + ".")
    return " ".join(parts)


def _selection_price(event: dict[str, Any], selection: dict[str, Any]) -> float | None:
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
    for row in _event_native_map(event).values():
        if (
            str(row.get("market_id")) == str(selection.get("marketId"))
            and str(row.get("outcome_id")) == str(selection.get("outcomeId"))
            and str(row.get("specifier") or "") == str(selection.get("specifier") or "")
        ):
            try:
                price = float(row.get("odds")) if row.get("odds") is not None else 0.0
                return price if price > 1 else None
            except (TypeError, ValueError):
                return None
    return None


def _calculate_double_chance_odds(odds: dict[str, float], sign: str) -> float | None:
    try:
        home, draw, away = float(odds["1"]), float(odds["X"]), float(odds["2"])
    except (KeyError, TypeError, ValueError):
        return None
    if min(home, draw, away) <= 1:
        return None
    probabilities = {"1": 1 / home, "X": 1 / draw, "2": 1 / away}
    signs = {"1X": ("1", "X"), "12": ("1", "2"), "X2": ("X", "2")}
    combined = sum(probabilities[key] for key in signs[sign])
    return round(1 / combined, 2) if combined > 0 else None


async def _enrich_event(event: dict[str, Any], provider: Any) -> dict[str, Any]:
    if event.get("markets") is not None or not hasattr(provider, "get_event_markets"):
        return event
    try:
        markets = await provider.get_event_markets(str(event["event_id"]), event.get("sport") or "football")
    except Exception as exc:
        logger.debug("sportybet_event_markets_unavailable", event_id=event.get("event_id"), error=str(exc))
        markets = {}
    enriched = dict(event)
    enriched["markets"] = markets
    return enriched


async def resolve_picks_to_selections(
    session: AsyncSession,
    picks: list[StrategyPick],
    index: dict[str, Any],
    *,
    provider: Any = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    fixtures = (await session.execute(
        select(Fixture).where(Fixture.id.in_([p.fixture_id for p in picks]))
    )).scalars().all()
    fixture_map = {str(f.id): f for f in fixtures}
    teams = (await session.execute(
        select(Team).where(Team.id.in_([str(f.home_team_id) for f in fixtures] + [str(f.away_team_id) for f in fixtures]))
    )).scalars().all()
    team_names = {str(t.id): t.name for t in teams}
    by_date = build_event_index([
        event for event in index.get("events", []) if event.get("sport") == "football"
    ])

    resolved: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen_events: set[str] = set()
    for pick in picks:
        fixture = fixture_map.get(str(pick.fixture_id))
        if not fixture:
            rejected.append({"pick_id": str(pick.id), "reason": "Fixture not found"})
            continue
        home = team_names.get(str(fixture.home_team_id), "")
        away = team_names.get(str(fixture.away_team_id), "")
        kickoff = fixture.kickoff_at.date().isoformat() if fixture.kickoff_at else None
        event = find_event(by_date, kickoff, home, away)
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
        if selection is None and provider is not None:
            event = await _enrich_event(event, provider)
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


async def _mint_with_healing(
    booking_client: SportyBetBookingClient,
    options: list[tuple[float, list[dict[str, Any]], float]],
    *,
    max_attempts: int = 8,
) -> tuple[dict[str, Any], list[dict[str, Any]], float]:
    last_error: Exception | None = None
    for _, chosen, combined_odds in options[:max_attempts]:
        selections = [item["native"] for item in chosen]
        try:
            result = await booking_client.create_code(selections)
            return result, chosen, combined_odds
        except (ValueError, RuntimeError) as exc:
            last_error = exc
            logger.info("SportyBet rejected a generated combination; trying another: %s", exc)
    raise ValueError(f"SportyBet rejected the available live combinations: {last_error or 'unknown provider error'}")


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
        selections, rejected = await resolve_picks_to_selections(session, picks, index, provider=provider)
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
    finally:
        if owns_provider:
            await provider.http.close()


async def create_code_from_accumulator(
    session: AsyncSession,
    accumulator: Accumulator,
    *,
    provider: Any = None,
    client: SportyBetBookingClient | None = None,
) -> dict[str, Any]:
    legs = (await session.execute(
        select(AccumulatorLeg).where(AccumulatorLeg.accumulator_id == accumulator.id)
    )).scalars().all()
    if not legs:
        raise ValueError("This accumulator has no selections")
    owns_provider = provider is None
    provider = provider or SportyBetProvider()
    try:
        index = await provider.get_event_index()
        selections, rejected = await resolve_picks_to_selections(session, legs, index, provider=provider)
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
    finally:
        if owns_provider:
            await provider.http.close()


def _implied_probability(odds: float | None) -> float:
    try:
        value = float(odds or 0)
        return 1 / value if value > 1 else 1e-9
    except (TypeError, ValueError):
        return 1e-9


def selection_accuracy_score(candidate: dict[str, Any]) -> float:
    price_probability = _implied_probability(candidate.get("odds"))
    forecast = candidate.get("forecast_probability")
    if forecast is None or not (0 < float(forecast) <= 1):
        return price_probability
    return 0.75 * price_probability + 0.25 * float(forecast)


def selection_safety_factor(candidate: dict[str, Any]) -> float:
    family = _market_family(str(candidate.get("market") or ""))
    factor = SAFE_MARKET_FACTORS.get(family, 1.0)
    quality = max(0.55, min(0.95, float(candidate.get("quality_score") or 0.72)))
    confidence = max(0.40, min(0.95, float(candidate.get("confidence") or _implied_probability(candidate.get("odds")))))
    odds = float(candidate.get("odds") or 1.0)
    odds_penalty = math.exp(-0.18 * (odds - 1.95)) if odds > 1.95 else 1.0
    return factor * (0.94 + quality * 0.03 + confidence * 0.03) * odds_penalty


async def get_learning_weights(session: AsyncSession) -> dict[str, float]:
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=30)
    rows = (await session.execute(
        select(Prediction.market, Prediction.fair_odds, PredictionEvaluation.observed_outcome)
        .join(PredictionEvaluation, PredictionEvaluation.prediction_id == Prediction.id)
        .where(PredictionEvaluation.observed_outcome.is_not(None), PredictionEvaluation.evaluated_at >= cutoff)
    )).all()
    buckets: dict[str, list[tuple[float, float]]] = {"global": []}
    for market, fair_odds, won in rows:
        expected = _implied_probability(fair_odds)
        observed = 1.0 if won else 0.0
        buckets["global"].append((expected, observed))
        family_key = f"market:{_market_family(str(market or ''))}"
        buckets.setdefault(family_key, []).append((expected, observed))
    weights: dict[str, float] = {}
    for key, samples in buckets.items():
        if len(samples) < MIN_SAMPLE_SIZE:
            continue
        expected_mean = sum(item[0] for item in samples) / len(samples)
        observed_mean = sum(item[1] for item in samples) / len(samples)
        weight = len(samples) / (len(samples) + MIN_SAMPLE_SIZE)
        delta = (observed_mean - expected_mean) * weight
        weights[key] = max(-MAX_LEARNING_DELTA, min(MAX_LEARNING_DELTA, delta))
    return weights


def learning_adjustment(candidate: dict[str, Any], weights: dict[str, float]) -> float:
    family = _market_family(str(candidate.get("market") or ""))
    return max(-MAX_LEARNING_DELTA, min(MAX_LEARNING_DELTA, weights.get("global", 0.0) + weights.get(f"market:{family}", 0.0)))


def score_candidate(candidate: dict[str, Any], target_odds: float, weights: dict[str, float]) -> float:
    odds = float(candidate.get("odds") or 0)
    target_leg_odds = (
        min(5.00, max(1.50, target_odds ** (1 / 3)))
        if target_odds >= 5
        else min(3.00, max(1.35, target_odds ** 0.25))
    )
    odds_fit = math.exp(-abs(math.log(odds / target_leg_odds))) if odds > 1 else 0.0
    odds_focus = 0.75 if target_odds >= 20 else 0.45 if target_odds >= 10 else 0.30 if target_odds >= 5 else 0.15
    learned = learning_adjustment(candidate, weights)
    safety = selection_safety_factor(candidate)
    accuracy = selection_accuracy_score(candidate)
    return max(1e-6, min(1.5, (accuracy * (1 - odds_focus) + odds_fit * odds_focus) * (1 + learned) * safety))


def find_optimal_combination(
    candidates: list[dict[str, Any]],
    target_odds: float,
    *,
    max_legs: int,
    weights: dict[str, float] | None = None,
    min_legs: int = 2,
    exclude_event_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    weights = weights or {}
    excluded = exclude_event_ids or set()
    available = [
        item for item in candidates
        if str(item["event"]["event_id"]) not in excluded and float(item["odds"]) >= MIN_LEG_ODDS
    ]
    scored = sorted(
        available,
        key=lambda item: score_candidate(item, target_odds, weights),
        reverse=True,
    )
    unique_per_fixture: dict[str, dict[str, Any]] = {}
    for item in scored:
        key = str(item["event"]["event_id"])
        unique_per_fixture.setdefault(key, item)
    ranked = list(unique_per_fixture.values())[:MAX_OPTIMIZER_CANDIDATES]
    if len(ranked) < min_legs:
        return []

    min_acceptable = target_odds * (1 - TARGET_TOLERANCE)
    max_acceptable = target_odds * (1 + TARGET_TOLERANCE)
    best: list[dict[str, Any]] | None = None
    best_diff = float("inf")
    closest: list[dict[str, Any]] | None = None
    closest_diff = float("inf")
    iterations = 0

    def backtrack(start: int, legs: list[dict[str, Any]], odds: float) -> None:
        nonlocal iterations, best, best_diff, closest, closest_diff
        if iterations > MAX_ITERATIONS:
            return
        iterations += 1
        if len(legs) >= min_legs:
            diff = abs(odds - target_odds)
            if diff < closest_diff:
                closest_diff = diff
                closest = list(legs)
            if min_acceptable <= odds <= max_acceptable:
                if best is None or len(legs) < len(best) or (len(legs) == len(best) and diff < best_diff):
                    best = list(legs)
                    best_diff = diff
        if len(legs) >= min(max_legs, len(ranked)):
            return
        for idx in range(start, len(ranked)):
            if iterations > MAX_ITERATIONS:
                return
            next_odds = odds * float(ranked[idx]["odds"])
            if next_odds > max(max_acceptable * 1.25, target_odds * 1.35):
                continue
            legs.append(ranked[idx])
            backtrack(idx + 1, legs, next_odds)
            legs.pop()

    backtrack(0, [], 1.0)
    if best:
        return best
    greedy: list[dict[str, Any]] = []
    accumulated = 1.0
    for item in ranked:
        if len(greedy) >= max_legs:
            break
        if len(greedy) >= min_legs and accumulated * float(item["odds"]) > target_odds * 1.18:
            break
        greedy.append(item)
        accumulated *= float(item["odds"])
        if len(greedy) >= max_legs or accumulated >= target_odds * 0.85:
            break
    if len(greedy) >= min_legs:
        return greedy
    return closest or ranked[:min(max_legs, len(ranked))]


def _native_candidates_for_prediction(
    prediction: Prediction,
    event: dict[str, Any],
    odds: dict[str, float],
) -> list[tuple[str, str, dict[str, Any], float | None]]:
    market = str(prediction.market or "").upper()
    selection = str(prediction.selection or "").upper()
    direct = map_market_to_selection(market, selection, event)
    results: list[tuple[str, str, dict[str, Any], float | None]] = []
    if direct:
        calculated = None
        if market.startswith("DOUBLE_CHANCE_"):
            sign = DOUBLE_CHANCE_SIGNS.get(market.removeprefix("DOUBLE_CHANCE_"))
            if sign:
                calculated = _calculate_double_chance_odds(odds, sign)
        results.append((market, selection, direct, calculated))

    derived: list[tuple[str, str, str | None, float | None]] = []
    if selection == "HOME" or market in {"TEAM_TO_SCORE_HOME", "CLEAN_SHEET_AWAY", "DNB_HOME"}:
        derived.append(("DOUBLE_CHANCE_HOME_DRAW", "HOME_DRAW", DOUBLE_CHANCE_OUTCOMES["HOME_DRAW"], _calculate_double_chance_odds(odds, "1X")))
        derived.append(("DOUBLE_CHANCE_HOME_AWAY", "HOME_AWAY", DOUBLE_CHANCE_OUTCOMES["HOME_AWAY"], _calculate_double_chance_odds(odds, "12")))
        derived.append(("1X2_HOME", "HOME", ONE_X_TWO_OUTCOMES["HOME"], None))
    elif selection == "AWAY" or market in {"TEAM_TO_SCORE_AWAY", "CLEAN_SHEET_HOME", "DNB_AWAY"}:
        derived.append(("DOUBLE_CHANCE_DRAW_AWAY", "DRAW_AWAY", DOUBLE_CHANCE_OUTCOMES["DRAW_AWAY"], _calculate_double_chance_odds(odds, "X2")))
        derived.append(("DOUBLE_CHANCE_HOME_AWAY", "HOME_AWAY", DOUBLE_CHANCE_OUTCOMES["HOME_AWAY"], _calculate_double_chance_odds(odds, "12")))
        derived.append(("1X2_AWAY", "AWAY", ONE_X_TWO_OUTCOMES["AWAY"], None))
    elif selection == "DRAW":
        derived.append(("DOUBLE_CHANCE_HOME_DRAW", "HOME_DRAW", DOUBLE_CHANCE_OUTCOMES["HOME_DRAW"], _calculate_double_chance_odds(odds, "1X")))
        derived.append(("DOUBLE_CHANCE_DRAW_AWAY", "DRAW_AWAY", DOUBLE_CHANCE_OUTCOMES["DRAW_AWAY"], _calculate_double_chance_odds(odds, "X2")))

    totals_match = re.fullmatch(r"(OVER|UNDER)_([0-9]+(?:\.[0-9]+)?)", market)
    if totals_match:
        side, line = totals_match.group(1), totals_match.group(2)
        derived.append((f"{side}_{line}", side, None, None))
        if side == "OVER" and line == "2.5":
            derived.append(("OVER_1.5", "OVER", None, None))
        if side == "UNDER" and line == "2.5":
            derived.append(("UNDER_3.5", "UNDER", None, None))

    for derived_market, derived_selection, outcome, calculated_price in derived:
        native = map_market_to_selection(derived_market, derived_selection, event)
        if not native:
            continue
        if outcome and str(native["marketId"]) == "10" and str(native["outcomeId"]) != outcome:
            continue
        if calculated_price is not None and calculated_price < MIN_LEG_ODDS:
            continue
        results.append((derived_market, derived_selection, native, calculated_price))
    return results


def _is_mappable_market(market: str) -> bool:
    market = (market or "").upper()
    return (
        market.startswith("1X2_")
        or market.startswith("DOUBLE_CHANCE_")
        or market.startswith("BTTS_")
        or market.startswith("DNB_")
        or bool(re.fullmatch(r"(OVER|UNDER)_[0-9]+(?:\.[0-9]+)?", market))
    )


async def create_code_from_pool(
    session: AsyncSession,
    *,
    target_odds: float = 5.0,
    max_legs: int = 6,
    sport: str = "all",
    include_basketball: bool = True,
    provider: Any = None,
    client: SportyBetBookingClient | None = None,
    verifier: Any = None,
    shuffle: bool = False,
    seed: int | None = None,
) -> dict[str, Any]:
    sport = (sport or "all").lower()
    if sport not in {"all", "football", "basketball"}:
        raise ValueError("sport must be all, football, or basketball")
    if sport == "football":
        include_basketball = False
    elif sport == "basketball":
        include_basketball = True
    if not 2 <= max_legs <= 10:
        raise ValueError("Choose between 2 and 10 matches")
    if not 2 <= target_odds <= 50:
        raise ValueError("Target odds must be between 2 and 50")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    horizon_hours = min(max(settings.pool_horizon_hours, 24), 48)
    end = now + timedelta(hours=horizon_hours)
    rows = (await session.execute(
        select(Prediction, Fixture)
        .join(Fixture, Fixture.id == Prediction.fixture_id)
        .where(
            Prediction.is_statistically_supported.is_(True),
            Fixture.sport == "football",
            Fixture.kickoff_at >= now,
            Fixture.kickoff_at <= end,
        )
        .order_by(Prediction.calibrated_probability.desc(), Fixture.kickoff_at)
        .limit(1200)
    )).all()

    fixtures = [fixture for _, fixture in rows]
    team_ids = {str(team_id) for fixture in fixtures for team_id in (fixture.home_team_id, fixture.away_team_id)}
    teams = (await session.execute(select(Team).where(Team.id.in_(team_ids)))).scalars().all() if team_ids else []
    team_names = {str(team.id): team.name for team in teams}
    competition_ids = {str(fixture.competition_id) for fixture in fixtures}
    competitions = (await session.execute(select(Competition).where(Competition.id.in_(competition_ids)))).scalars().all() if competition_ids else []
    competition_names = {str(comp.id): comp.name for comp in competitions}
    weights = await get_learning_weights(session)

    owns_provider = provider is None
    provider = provider or SportyBetProvider()
    try:
        index = await provider.get_event_index()
        if include_basketball and not any(e.get("sport") == "basketball" for e in index.get("events", [])):
            try:
                index = await provider.get_event_index(force=True)
            except Exception:
                pass
        by_date = build_event_index([
            event for event in index.get("events", []) if event.get("sport") == "football"
        ])
        candidates: list[dict[str, Any]] = []
        seen_pairs: set[tuple[str, str, str, str]] = set()
        matched_events: dict[str, tuple[dict[str, Any], Fixture | None, str, str]] = {}
        for prediction, fixture in rows:
            if sport == "basketball":
                continue
            evidence_sources = [
                str(source) for source in (prediction.evidence_sources or [])
                if str(source).lower() in {"h2h", "recent_form"}
            ]
            if not evidence_sources:
                continue
            home = team_names.get(str(fixture.home_team_id), "")
            away = team_names.get(str(fixture.away_team_id), "")
            fixture_day = fixture.kickoff_at.date().isoformat() if fixture.kickoff_at else None
            event = find_event(by_date, fixture_day, home, away)
            if not event:
                continue
            if not event.get("markets") or not (event.get("totals") or {}):
                event = await _enrich_event(event, provider)
            matched_events[str(event["event_id"])] = (event, fixture, competition_names.get(str(fixture.competition_id), event.get("competition", "")), fixture.kickoff_at.isoformat())
            odds = event.get("odds") or {}
            for market, selection, native, calculated_price in _native_candidates_for_prediction(prediction, event, odds):
                price = _selection_price(event, native) or calculated_price
                if not price or price < MIN_LEG_ODDS:
                    continue
                key = (str(event["event_id"]), str(native["marketId"]), str(native["outcomeId"]), str(native.get("specifier")))
                if key in seen_pairs:
                    continue
                seen_pairs.add(key)
                candidates.append({
                    "prediction": prediction,
                    "fixture": fixture,
                    "event": event,
                    "native": native,
                    "odds": price,
                    "market": market,
                    "selection": selection,
                    "forecast_probability": prediction.calibrated_probability,
                    "quality_score": 0.55 + min(0.40, len(evidence_sources) * 0.20),
                    "confidence": prediction.confidence_score,
                    "evidence_sources": evidence_sources,
                    "home": home,
                    "away": away,
                    "kickoff_at": fixture.kickoff_at.isoformat(),
                    "competition": competition_names.get(str(fixture.competition_id), event.get("competition", "")),
                })
        # Add SportyBet upcoming events across all available leagues so the pool is
        # not limited to DB/top-league prediction rows. Independent verification still
        # gates every candidate.
        now_date = now.date().isoformat()
        end_date = end.date().isoformat()
        by_league: dict[str, list[dict[str, Any]]] = {}
        for event in index.get("events", []):
            event_sport = str(event.get("sport") or "")
            if event_sport not in {"football", "basketball"}:
                continue
            if sport == "football" and event_sport != "football":
                continue
            if sport == "basketball" and event_sport != "basketball":
                continue
            if event_sport == "basketball" and not include_basketball:
                continue
            event_id = str(event.get("event_id") or "")
            if not event_id or event_id in matched_events:
                continue
            date_str = str(event.get("date") or "")
            if not date_str or date_str < now_date or date_str > end_date:
                continue
            league = str(event.get("league") or event.get("competition") or "Other")
            by_league.setdefault(league, []).append(event)
        # Round-robin by league for broad coverage.
        league_names = list(by_league.keys())
        added = 0
        basketball_added = 0
        while league_names and added < 220:
            next_round = []
            for league in league_names:
                bucket = by_league.get(league) or []
                if not bucket:
                    continue
                event = bucket.pop(0)
                event_id = str(event.get("event_id") or "")
                if not event_id or event_id in matched_events:
                    if bucket:
                        next_round.append(league)
                    continue
                sport = event.get("sport")
                if sport == "basketball":
                    if basketball_added >= 40:
                        if bucket:
                            next_round.append(league)
                        continue
                    basketball_added += 1
                kickoff_at = str(event.get("kickoff_at") or "")
                matched_events[event_id] = (event, None, event.get("competition") or event.get("league") or "", kickoff_at)
                added += 1
                if bucket:
                    next_round.append(league)
                if added >= 220:
                    break
            league_names = next_round
        preferred_markets = {"1X2_HOME","1X2_AWAY","DOUBLE_CHANCE_HOME_DRAW","DOUBLE_CHANCE_DRAW_AWAY","DNB_HOME","DNB_AWAY","BTTS_YES","BTTS_NO","OVER_1.5","OVER_2.5","UNDER_3.5","UNDER_4.5","TOTAL_CORNERS_OVER_8.5","TOTAL_CORNERS_OVER_9.5","TOTAL_CORNERS_UNDER_10.5","CARDS_OVER_3.5","CARDS_UNDER_5.5"}
        for event, _fixture, competition, kickoff_at in matched_events.values():
            sport = str(event.get("sport") or "football")
            for market, selection, native in event_native_candidates(event):
                if sport == "basketball":
                    if not (market.startswith("1X2_") or market.startswith("OVER_") or market.startswith("UNDER_")):
                        continue
                elif market not in preferred_markets and not market.startswith("DOUBLE_CHANCE_") and market not in {"OVER_2.5","UNDER_3.5","BTTS_YES","DNB_HOME","DNB_AWAY"}:
                    # keep common lines only to avoid verifying thousands of long-tail markets
                    if not (market.startswith("OVER_") or market.startswith("UNDER_") or market.startswith("TOTAL_CORNERS_") or market.startswith("CARDS_")):
                        continue
                    if market not in {"OVER_1.5","OVER_2.5","OVER_3.5","UNDER_2.5","UNDER_3.5","UNDER_4.5","TOTAL_CORNERS_OVER_8.5","TOTAL_CORNERS_OVER_9.5","TOTAL_CORNERS_UNDER_9.5","TOTAL_CORNERS_UNDER_10.5","CARDS_OVER_2.5","CARDS_OVER_3.5","CARDS_OVER_4.5","CARDS_UNDER_4.5","CARDS_UNDER_5.5"}:
                        continue
                price = _selection_price(event, native)
                if not price or price < MIN_LEG_ODDS or price > 3.5:
                    continue
                key = (str(event["event_id"]), str(native["marketId"]), str(native["outcomeId"]), str(native.get("specifier") or ""))
                if key in seen_pairs:
                    continue
                seen_pairs.add(key)
                candidates.append({
                    "prediction": None,
                    "fixture": _fixture,
                    "event": event,
                    "native": native,
                    "odds": price,
                    "market": market,
                    "selection": selection,
                    "forecast_probability": None,
                    "quality_score": 0.72,
                    "confidence": _implied_probability(price),
                    "evidence_sources": [],
                    "home": event.get("home") or "",
                    "away": event.get("away") or "",
                    "kickoff_at": kickoff_at,
                    "competition": competition,
                })
        # Pre-rank and cap before expensive verification, reserving basketball slots.
        rank = lambda c: (0 if c.get("prediction") else 1, abs(float(c.get("odds") or 0) - min(2.2, max(1.35, target_odds ** 0.35))), -(float(c.get("quality_score") or 0)))
        football_candidates = [c for c in candidates if str((c.get("event") or {}).get("sport") or "football") != "basketball"]
        basketball_candidates = [c for c in candidates if str((c.get("event") or {}).get("sport") or "football") == "basketball"]
        football_candidates.sort(key=rank)
        basketball_candidates.sort(key=rank)
        # Keep league diversity in the football slice.
        picked_football: list[dict[str, Any]] = []
        seen_leagues: set[str] = set()
        for c in football_candidates:
            league = str((c.get("event") or {}).get("league") or (c.get("event") or {}).get("competition") or "")
            if league and league in seen_leagues:
                continue
            picked_football.append(c)
            if league:
                seen_leagues.add(league)
            if len(picked_football) >= 45:
                break
        for c in football_candidates:
            if c in picked_football:
                continue
            picked_football.append(c)
            if len(picked_football) >= 45:
                break
        football_candidates = picked_football
        basketball_quota = 15 if (include_basketball and basketball_candidates) else 0
        football_slots = max(0, 60 - basketball_quota)
        if len(football_candidates) < football_slots:
            basketball_quota = min(len(basketball_candidates), 60 - len(football_candidates))
            football_slots = 60 - basketball_quota
        candidates = football_candidates[:football_slots] + basketball_candidates[:basketball_quota]
        if sport == "basketball" and not basketball_candidates:
            logger.warning("basketball_pool_empty", index_events=len(index.get("events") or []))
            raise ValueError(
                "No basketball events are available in the current 48-hour window. "
                "Try Football or All sports."
            )
    finally:
        if owns_provider:
            await provider.http.close()

        logger.info("independent_verification_started", candidates=len(candidates))
        had_basketball_candidates = any(str((item.get("event") or {}).get("sport") or "football") == "basketball" for item in candidates)
        owns_verifier = verifier is None
        verifier = verifier or IndependentSelectionVerifier()
        verification_cache: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        verified_candidates: list[dict[str, Any]] = []
        try:
            for item in candidates:
                item_sport = str((item.get("event") or {}).get("sport") or "football")
                key = (item_sport, item["home"], item["away"], item["market"], item["selection"])
                if key not in verification_cache:
                    if item_sport == "basketball":
                        verification = await verifier.verify_basketball(
                            home=item["home"],
                            away=item["away"],
                            market=item["market"],
                            selection=item["selection"],
                        )
                    else:
                        verification = await verifier.verify(
                            home=item["home"],
                            away=item["away"],
                            market=item["market"],
                            selection=item["selection"],
                        )
                    verification_cache[key] = verification.as_dict() if hasattr(verification, "as_dict") else dict(verification)
                details = verification_cache[key]
                if not details.get("verified"):
                    logger.info(
                        "independent_verification_rejected",
                        home=item["home"],
                        away=item["away"],
                        market=item["market"],
                        selection=item["selection"],
                        reason=details.get("reason"),
                    )
                    continue
                item["independent_verification"] = details
                if not item.get("evidence_sources"):
                    sources = []
                    if "recent form" in details.get("reason", "").lower():
                        sources.append("recent_form")
                    if "h2h" in details.get("reason", "").lower():
                        sources.append("h2h")
                    item["evidence_sources"] = sources or ["recent_form"]
                verified_candidates.append(item)
        finally:
            if owns_verifier:
                await verifier.close()
        candidates = verified_candidates

        if len({str(item["event"]["event_id"]) for item in candidates}) < 2:
            logger.warning("independent_verification_empty", verified=len(candidates), cache=len(verification_cache), had_basketball=had_basketball_candidates)
            if sport == "basketball" or (had_basketball_candidates and sport != "football" and not candidates):
                raise ValueError(
                    "No independently verified basketball picks are available right now. "
                    "Basketball selections require independent SportScore recent-form/H2H results, so only verified picks are minted."
                )
            raise ValueError(
                "No independently verified selections are available right now. "
                "Try again shortly or use Shuffle after the next pool refresh (only matches passing independent recent-form/H2H checks are minted)."
            )

    options: list[tuple[float, list[dict[str, Any]], float]] = []
    seen_combos: set[tuple[str, ...]] = set()

    def add_option(chosen: list[dict[str, Any]]) -> None:
        if len(chosen) < 2:
            return
        signature = tuple(sorted(
            f"{item['event']['event_id']}:{item['native'].get('specifier')}:{item['native']['outcomeId']}"
            for item in chosen
        ))
        if signature in seen_combos:
            return
        seen_combos.add(signature)
        combined = 1.0
        for item in chosen:
            combined *= float(item["odds"])
        options.append((abs(combined - target_odds), chosen, combined))

    primary = find_optimal_combination(candidates, target_odds, max_legs=max_legs, weights=weights)
    add_option(primary)
    for item in primary:
        add_option(find_optimal_combination(
            candidates,
            target_odds,
            max_legs=max_legs,
            weights=weights,
            exclude_event_ids={str(item["event"]["event_id"])},
        ))
    ranked_candidates = sorted(candidates, key=lambda c: score_candidate(c, target_odds, weights), reverse=True)
    for excluded_count in range(1, 6):
        exclude = {str(item["event"]["event_id"]) for item in ranked_candidates[:excluded_count]}
        add_option(find_optimal_combination(
            candidates,
            target_odds,
            max_legs=max_legs,
            weights=weights,
            exclude_event_ids=exclude,
        ))
    basketball_items = [c for c in candidates if str((c.get("event") or {}).get("sport") or "football") == "basketball"] if include_basketball else []
    if not shuffle and basketball_items:
        rng_plain = random.Random()
        football_events = [str(item["event"]["event_id"]) for item in candidates if str((item.get("event") or {}).get("sport") or "football") != "basketball"]
        for b in basketball_items[:5]:
            remaining = [c for c in candidates if str(c["event"]["event_id"]) not in {str(b["event"]["event_id"])} and str(c["event"]["event_id"]) in set(football_events)]
            combo = find_optimal_combination(
                remaining,
                target_odds / max(float(b["odds"]), 1.01),
                max_legs=max(1, max_legs - 1),
                weights=weights,
            )
            if combo:
                add_option([b] + combo)
    if shuffle:
        rng = random.Random(seed if seed is not None else None)
        by_event: dict[str, list[dict[str, Any]]] = {}
        for item in candidates:
            by_event.setdefault(str(item["event"]["event_id"]), []).append(item)
        event_ids = list(by_event)
        for _ in range(120):
            count = rng.randint(2, min(max_legs, 6, len(event_ids)))
            chosen = [rng.choice(by_event[event_id]) for event_id in rng.sample(event_ids, count)]
            combined = 1.0
            for item in chosen:
                combined *= float(item["odds"])
            if target_odds * 0.70 <= combined <= target_odds * 1.35:
                add_option(chosen)
        # Ensure basketball is represented in the option pool when available.
        football_events = [eid for eid, items in by_event.items() if str((items[0].get("event") or {}).get("sport") or "football") != "basketball"]
        if basketball_items and football_events:
            for _ in range(60):
                b = rng.choice(basketball_items)
                count = rng.randint(1, min(max_legs - 1, 5, len(football_events)))
                chosen = [b] + [rng.choice(by_event[eid]) for eid in rng.sample(football_events, count)]
                combined = 1.0
                for item in chosen:
                    combined *= float(item["odds"])
                if target_odds * 0.70 <= combined <= target_odds * 1.35:
                    add_option(chosen)
        options.sort(key=lambda entry: abs(entry[2] - target_odds) * rng.uniform(0.35, 1.65) * (0.75 if basketball_items and any(str((i.get("event") or {}).get("sport") or "football") == "basketball" for i in entry[1]) else 1.0))
    if not options:
        raise ValueError(
            "The live pool does not contain a valid two-match combination near the requested odds. Lower the target or allow more matches."
        )

    booking_client = client or SportyBetBookingClient()
    async with booking_client.http.client:
        result, chosen, combined_odds = await _mint_with_healing(booking_client, options)
    result["resolved_count"] = len(chosen)
    result["combined_odds"] = round(float(combined_odds), 2)
    result["matches"] = [
        {
            "home_team": item["home"],
            "away_team": item["away"],
            "competition": item.get("competition") or competition_names.get(str(getattr(item.get("fixture"), "competition_id", "")), item["event"].get("competition", "")),
            "sport": str((item.get("event") or {}).get("sport") or "football"),
            "kickoff_at": item.get("kickoff_at") or (item["fixture"].kickoff_at.isoformat() if item.get("fixture") is not None else ""),
            "market": item["market"],
            "selection": item["selection"],
            "odds": item["odds"],
            "forecast_probability": item.get("forecast_probability"),
            "confidence": item.get("confidence"),
            "quality_score": item.get("quality_score"),
            "evidence_sources": item["evidence_sources"],
            "independent_verification": item.get("independent_verification"),
            "pick_reason": _pick_reason(item),
        }
        for item in chosen
    ]
    return result
