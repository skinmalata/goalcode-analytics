from __future__ import annotations

import asyncio
import csv
import io
import re
import time
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from typing import Any

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.providers.http_client import ResilientHttpClient
from packages.prediction_engine.markets.grading import MatchScore, grade_prediction

logger = get_logger("services.selection_verification")

TEAM_ALIASES: dict[str, str] = {
    "man utd": "Man United",
    "manchester united": "Man United",
    "man united": "Man United",
    "manchester city": "Man City",
    "man city": "Man City",
    "nottingham forest": "Nott'm Forest",
    "nott m forest": "Nott'm Forest",
    "nott'm forest": "Nott'm Forest",
    "tottenham hotspur": "Tottenham",
    "tottenham": "Tottenham",
    "spurs": "Tottenham",
    "brighton hove albion": "Brighton",
    "brighton & hove albion": "Brighton",
    "brighton": "Brighton",
    "wolverhampton wanderers": "Wolves",
    "wolves": "Wolves",
    "west ham united": "West Ham",
    "west ham": "West Ham",
    "newcastle united": "Newcastle",
    "newcastle": "Newcastle",
    "leicester city": "Leicester",
    "leicester": "Leicester",
    "southampton": "Southampton",
    "ipswich town": "Ipswich",
    "ipswich": "Ipswich",
    "coventry city": "Coventry",
    "coventry": "Coventry",
    "hull city": "Hull",
    "hull": "Hull",
    "leeds united": "Leeds",
    "leeds": "Leeds",
    "burnley": "Burnley",
    "sheffield united": "Sheffield United",
    "sunderland": "Sunderland",
    "crystal palace": "Crystal Palace",
    "aston villa": "Aston Villa",
    "bournemouth": "Bournemouth",
    "afc bournemouth": "Bournemouth",
    "arsenal": "Arsenal",
    "chelsea": "Chelsea",
    "everton": "Everton",
    "fulham": "Fulham",
    "liverpool": "Liverpool",
    "brentford": "Brentford",
    "nott forest": "Nott'm Forest",
}


def _normalize(name: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()
    clean = clean.removesuffix(" fc").removesuffix(" srl").strip()
    return clean


def _canonical(name: str, known: set[str]) -> str | None:
    if not name:
        return None
    key = _normalize(name)
    if not key:
        return None
    alias = TEAM_ALIASES.get(key)
    if alias and alias in known:
        return alias
    known_lower = {_normalize(item): item for item in known}
    if key in known_lower:
        return known_lower[key]
    scored = sorted(
        ((SequenceMatcher(None, key, candidate).ratio(), original) for candidate, original in known_lower.items()),
        reverse=True,
    )
    if scored and scored[0][0] >= 0.92:
        return scored[0][1]
    return None


@dataclass
class VerificationResult:
    verified: bool
    reason: str
    source: str = "football-data.co.uk"
    form_hits: int = 0
    form_trials: int = 0
    home_form_hits: int = 0
    away_form_hits: int = 0
    h2h_hits: int = 0
    h2h_trials: int = 0

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class IndependentSelectionVerifier:
    """Re-check pool selections against independent football-data.co.uk results.

    The prediction pool's stored evidence can disagree with current form or H2H.
    Every leg is graded on the last five results of each side (oriented to the
    upcoming home/away role) plus recent H2H meetings before a code is minted.
    When independent results are unavailable for a team, verification fails
    closed instead of trusting the stored evidence label.
    """

    def __init__(self, *, transport: Any = None) -> None:
        self.http = ResilientHttpClient(
            settings.history_csv_base_url,
            headers={"Accept": "text/csv,text/plain,*/*"},
            requests_per_minute=120,
            timeout=20.0,
            transport=transport,
        )
        self._cache: tuple[float, list[dict[str, Any]]] | None = None
        self._lock = asyncio.Lock()
        self._ttl = 30 * 60.0

    async def close(self) -> None:
        await self.http.close()

    @staticmethod
    def _seasons() -> list[str]:
        configured = [item.strip() for item in settings.history_csv_seasons.split(",") if item.strip()]
        if configured:
            return configured
        now = time.gmtime()
        start = now.tm_year if now.tm_mon >= 8 else now.tm_year - 1
        return [f"{start % 100:02d}{(start + 1) % 100:02d}", f"{(start - 1) % 100:02d}{start % 100:02d}"]

    @staticmethod
    def _parse_date(value: str) -> tuple[int, int, int]:
        try:
            day, month, year = value.strip().split("/")
            return int(year), int(month), int(day)
        except (ValueError, AttributeError):
            return 0, 0, 0

    async def _load_matches(self) -> list[dict[str, Any]]:
        if self._cache and time.monotonic() - self._cache[0] < self._ttl:
            return self._cache[1]
        async with self._lock:
            if self._cache and time.monotonic() - self._cache[0] < self._ttl:
                return self._cache[1]
            leagues = [x.strip() for x in settings.history_csv_leagues.split(",") if x.strip()]
            rows: list[dict[str, Any]] = []
            for season in self._seasons():
                for league in leagues:
                    try:
                        text = await self.http.request_text(f"/mmz4281/{season}/{league}.csv")
                    except Exception as exc:
                        logger.debug("independent_verification_csv_failed", season=season, league=league, error=str(exc))
                        continue
                    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
                    for raw in reader:
                        try:
                            home_goals = int(float(raw.get("FTHG") or ""))
                            away_goals = int(float(raw.get("FTAG") or ""))
                        except ValueError:
                            continue
                        if not raw.get("HomeTeam") or not raw.get("AwayTeam") or not raw.get("Date"):
                            continue
                        rows.append({
                            "date": self._parse_date(raw["Date"]),
                            "league": league,
                            "home": raw["HomeTeam"].strip(),
                            "away": raw["AwayTeam"].strip(),
                            "home_goals": home_goals,
                            "away_goals": away_goals,
                        })
            rows.sort(key=lambda item: item["date"])
            self._cache = (time.monotonic(), rows)
            return rows

    @staticmethod
    def _grade(market: str, selection: str, home_goals: int, away_goals: int) -> str:
        return grade_prediction(market, selection, MatchScore(home_goals, away_goals)).outcome

    async def verify(
        self,
        *,
        home: str,
        away: str,
        market: str,
        selection: str,
    ) -> VerificationResult:
        rows = await self._load_matches()
        known = {name for row in rows for name in (row["home"], row["away"])}
        home_name = _canonical(home, known)
        away_name = _canonical(away, known)
        if not home_name or not away_name or home_name == away_name:
            return VerificationResult(False, f"Independent results unavailable for {home} vs {away}")

        home_recent: list[tuple[int, int]] = []
        away_recent: list[tuple[int, int]] = []
        h2h: list[tuple[int, int]] = []
        for row in rows:
            h, a = row["home"], row["away"]
            hg, ag = row["home_goals"], row["away_goals"]
            if {h, a} == {home_name, away_name}:
                h2h.append((hg, ag) if h == home_name else (ag, hg))
            elif h == home_name:
                home_recent.append((hg, ag))
            elif a == home_name:
                home_recent.append((ag, hg))
            elif h == away_name:
                away_recent.append((ag, hg))
            elif a == away_name:
                away_recent.append((hg, ag))

        home_recent = home_recent[-5:]
        away_recent = away_recent[-5:]
        h2h = h2h[-6:]
        if len(home_recent) < 3 or len(away_recent) < 3:
            return VerificationResult(False, "Insufficient independent recent form (fewer than three matches per side)")

        home_grades = [self._grade(market, selection, hg, ag) for hg, ag in home_recent]
        away_grades = [self._grade(market, selection, hg, ag) for hg, ag in away_recent]
        home_hits = sum(grade == "won" for grade in home_grades)
        away_hits = sum(grade == "won" for grade in away_grades)
        form_hits = home_hits + away_hits
        form_trials = len(home_recent) + len(away_recent)

        h2h_grades = [self._grade(market, selection, hg, ag) for hg, ag in h2h]
        h2h_hits = sum(grade == "won" for grade in h2h_grades)
        h2h_trials = len(h2h)

        result = VerificationResult(
            verified=True,
            reason="",
            form_hits=form_hits,
            form_trials=form_trials,
            home_form_hits=home_hits,
            away_form_hits=away_hits,
            h2h_hits=h2h_hits,
            h2h_trials=h2h_trials,
        )
        if form_hits / form_trials < 0.60:
            result.verified = False
            result.reason = f"Independent recent form does not support {market}/{selection} ({form_hits}/{form_trials})"
        elif home_hits < 2 or away_hits < 2:
            result.verified = False
            result.reason = (
                f"Independent recent form is one-sided against {market}/{selection} "
                f"(home {home_hits}/{len(home_recent)}, away {away_hits}/{len(away_recent)})"
            )
        elif h2h_trials >= 2 and h2h_hits / h2h_trials < 0.50:
            result.verified = False
            result.reason = f"Independent H2H contradicts {market}/{selection} ({h2h_hits}/{h2h_trials})"
        else:
            result.reason = (
                f"Independently verified by recent form ({form_hits}/{form_trials})"
                + (f" and H2H ({h2h_hits}/{h2h_trials})" if h2h_trials else "")
            )
        return result
