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


def _optional_int(value: Any) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None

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
    clean = clean.removeprefix("afc ").removeprefix("fc ").removesuffix(" fc").removesuffix(" afc").removesuffix(" srl").strip()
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
    recent_home_matches: list[dict[str, Any]] | None = None
    recent_away_matches: list[dict[str, Any]] | None = None
    h2h_matches: list[dict[str, Any]] | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class IndependentSelectionVerifier:
    """Re-check pool selections against independent football-data.co.uk results,
    falling back to openfootball/football.json when a match is not covered.

    The prediction pool's stored evidence can disagree with current form or H2H.
    Every leg is graded on the last five results of each side (oriented to the
    upcoming home/away role) plus recent H2H meetings before a code is minted.
    When independent results are unavailable for a team, verification falls back
    to the stored GoalCode evidence label.
    """

    def __init__(self, *, transport: Any = None) -> None:
        self.http = ResilientHttpClient(
            settings.history_csv_base_url,
            headers={"Accept": "text/csv,text/plain,*/*"},
            requests_per_minute=120,
            timeout=20.0,
            transport=transport,
        )
        self.openfootball_http = ResilientHttpClient(
            settings.openfootball_base_url,
            headers={"Accept": "application/json,*/*"},
            requests_per_minute=1200,
            timeout=20.0,
            transport=transport,
        )
        self._cache: tuple[float, list[dict[str, Any]]] | None = None
        self._known: set[str] | None = None
        self._openfootball_cache: tuple[float, list[dict[str, Any]]] | None = None
        self._openfootball_known: set[str] | None = None
        self._lock = asyncio.Lock()
        self._ttl = 30 * 60.0

    async def close(self) -> None:
        await self.http.close()
        await self.openfootball_http.close()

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
                        home_yellow = _optional_int(raw.get("HY"))
                        away_yellow = _optional_int(raw.get("AY"))
                        home_red = _optional_int(raw.get("HR"))
                        away_red = _optional_int(raw.get("AR"))
                        cards = None
                        if None not in (home_yellow, away_yellow, home_red, away_red):
                            cards = home_yellow + away_yellow + home_red + away_red
                        rows.append({
                            "date": self._parse_date(raw["Date"]),
                            "league": league,
                            "home": raw["HomeTeam"].strip(),
                            "away": raw["AwayTeam"].strip(),
                            "home_goals": home_goals,
                            "away_goals": away_goals,
                            "half_time_home_goals": _optional_int(raw.get("HTHG")),
                            "half_time_away_goals": _optional_int(raw.get("HTAG")),
                            "home_corners": _optional_int(raw.get("HC")),
                            "away_corners": _optional_int(raw.get("AC")),
                            "home_fouls": _optional_int(raw.get("HF")),
                            "away_fouls": _optional_int(raw.get("AF")),
                            "total_cards": cards,
                        })
            rows.sort(key=lambda item: item["date"])
            self._cache = (time.monotonic(), rows)
            self._known = {name for row in rows for name in (row["home"], row["away"])}
            return rows

    @staticmethod
    def _openfootball_seasons() -> list[str]:
        configured = [item.strip() for item in settings.openfootball_seasons.split(",") if item.strip()]
        if configured:
            return configured
        now = time.gmtime()
        start = now.tm_year if now.tm_mon >= 8 else now.tm_year - 1
        return [f"{start}-{str((start + 1) % 100):02d}", f"{start - 1}-{str(start % 100):02d}"]

    @staticmethod
    def _openfootball_date(value: str) -> tuple[int, int, int]:
        try:
            year, month, day = value.strip().split("-")
            return int(year), int(month), int(day)
        except (ValueError, AttributeError):
            return 0, 0, 0

    async def _load_openfootball_matches(self) -> list[dict[str, Any]]:
        if self._openfootball_cache and time.monotonic() - self._openfootball_cache[0] < self._ttl:
            return self._openfootball_cache[1]
        async with self._lock:
            if self._openfootball_cache and time.monotonic() - self._openfootball_cache[0] < self._ttl:
                return self._openfootball_cache[1]
            leagues = [x.strip() for x in settings.openfootball_leagues.split(",") if x.strip()]
            rows: list[dict[str, Any]] = []
            for season in self._openfootball_seasons():
                for league in leagues:
                    try:
                        payload = await self.openfootball_http.request_json(f"{season}/{league}.json")
                    except Exception as exc:
                        logger.debug("independent_verification_openfootball_failed", season=season, league=league, error=str(exc))
                        continue
                    for raw in payload.get("matches") or []:
                        score = raw.get("score")
                        if isinstance(score, dict):
                            ft = score.get("ft")
                            ht = score.get("ht")
                        else:
                            ft, ht = score, None
                        try:
                            home_goals, away_goals = (int(x) for x in ft)
                        except (TypeError, ValueError):
                            continue
                        home = str(raw.get("team1") or "").strip()
                        away = str(raw.get("team2") or "").strip()
                        if not home or not away or not raw.get("date"):
                            continue
                        try:
                            ht_home, ht_away = (int(x) for x in ht)
                        except (TypeError, ValueError):
                            ht_home = ht_away = None
                        rows.append({
                            "date": self._openfootball_date(raw["date"]),
                            "league": league,
                            "home": home,
                            "away": away,
                            "home_goals": home_goals,
                            "away_goals": away_goals,
                            "half_time_home_goals": ht_home,
                            "half_time_away_goals": ht_away,
                            "home_corners": None,
                            "away_corners": None,
                            "home_fouls": None,
                            "away_fouls": None,
                            "total_cards": None,
                        })
            rows.sort(key=lambda item: item["date"])
            self._openfootball_cache = (time.monotonic(), rows)
            self._openfootball_known = {name for row in rows for name in (row["home"], row["away"])}
            return rows

    @staticmethod
    def _grade(market: str, selection: str, score: MatchScore) -> str:
        return grade_prediction(market, selection, score).outcome

    @staticmethod
    def _oriented_score(row: dict[str, Any], *, subject: str, subject_role: str) -> MatchScore:
        subject_was_home = row["home"] == subject
        own = {key: row.get(f"home_{key}") if subject_was_home else row.get(f"away_{key}")
               for key in ("goals", "corners", "fouls")}
        opp = {key: row.get(f"away_{key}") if subject_was_home else row.get(f"home_{key}")
               for key in ("goals", "corners", "fouls")}
        own_ht = row.get("half_time_home_goals" if subject_was_home else "half_time_away_goals")
        opp_ht = row.get("half_time_away_goals" if subject_was_home else "half_time_home_goals")
        if subject_role == "home":
            home, away = own, opp
            home_ht, away_ht = own_ht, opp_ht
        else:
            home, away = opp, own
            home_ht, away_ht = opp_ht, own_ht
        return MatchScore(
            home_score=home["goals"],
            away_score=away["goals"],
            half_time_home_score=home_ht,
            half_time_away_score=away_ht,
            home_corners=home["corners"],
            away_corners=away["corners"],
            home_fouls=home["fouls"],
            away_fouls=away["fouls"],
            total_cards=row.get("total_cards"),
        )

    def _evaluate_rows(
        self,
        rows: list[dict[str, Any]],
        *,
        home_name: str,
        away_name: str,
        market: str,
        selection: str,
        source: str,
    ) -> VerificationResult | None:
        home_recent: list[MatchScore] = []
        away_recent: list[MatchScore] = []
        h2h: list[MatchScore] = []
        for row in rows:
            h, a = row["home"], row["away"]
            if {h, a} == {home_name, away_name}:
                h2h.append(self._oriented_score(row, subject=home_name, subject_role="home"))
            elif h == home_name:
                home_recent.append(self._oriented_score(row, subject=home_name, subject_role="home"))
            elif a == home_name:
                home_recent.append(self._oriented_score(row, subject=home_name, subject_role="home"))
            elif h == away_name:
                away_recent.append(self._oriented_score(row, subject=away_name, subject_role="away"))
            elif a == away_name:
                away_recent.append(self._oriented_score(row, subject=away_name, subject_role="away"))

        home_recent = home_recent[-5:]
        away_recent = away_recent[-5:]
        h2h = h2h[-6:]
        if len(home_recent) < 3 or len(away_recent) < 3:
            return None

        home_grades = [self._grade(market, selection, score) for score in home_recent]
        away_grades = [self._grade(market, selection, score) for score in away_recent]
        home_hits = sum(grade == "won" for grade in home_grades)
        away_hits = sum(grade == "won" for grade in away_grades)
        form_hits = home_hits + away_hits
        form_trials = len(home_recent) + len(away_recent)

        h2h_grades = [self._grade(market, selection, score) for score in h2h]
        h2h_hits = sum(grade == "won" for grade in h2h_grades)
        h2h_trials = len(h2h)

        def pack(score: MatchScore, grade: str) -> dict[str, Any]:
            return {
                "home_score": score.home_score,
                "away_score": score.away_score,
                "half_time_home_score": score.half_time_home_score,
                "half_time_away_score": score.half_time_away_score,
                "home_corners": score.home_corners,
                "away_corners": score.away_corners,
                "home_fouls": score.home_fouls,
                "away_fouls": score.away_fouls,
                "total_cards": score.total_cards,
                "grade": grade,
            }
        recent_home_matches = [pack(score, grade) for score, grade in zip(home_recent, home_grades)]
        recent_away_matches = [pack(score, grade) for score, grade in zip(away_recent, away_grades)]
        h2h_matches = [pack(score, grade) for score, grade in zip(h2h, h2h_grades)]

        result = VerificationResult(
            verified=True,
            reason="",
            source=source,
            form_hits=form_hits,
            form_trials=form_trials,
            home_form_hits=home_hits,
            away_form_hits=away_hits,
            h2h_hits=h2h_hits,
            h2h_trials=h2h_trials,
            recent_home_matches=recent_home_matches,
            recent_away_matches=recent_away_matches,
            h2h_matches=h2h_matches,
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

    async def verify(
        self,
        *,
        home: str,
        away: str,
        market: str,
        selection: str,
    ) -> VerificationResult:
        csv_rows = await self._load_matches()
        csv_known = self._known or {name for row in csv_rows for name in (row["home"], row["away"])}
        csv_home = _canonical(home, csv_known)
        csv_away = _canonical(away, csv_known)
        csv_mapped = bool(csv_home and csv_away and csv_home != csv_away)
        if csv_mapped:
            result = self._evaluate_rows(
                csv_rows,
                home_name=csv_home,
                away_name=csv_away,
                market=market,
                selection=selection,
                source="football-data.co.uk",
            )
            if result is not None:
                return result

        openfootball_rows = await self._load_openfootball_matches()
        openfootball_known = self._openfootball_known or {
            name for row in openfootball_rows for name in (row["home"], row["away"])
        }
        openfootball_home = _canonical(home, openfootball_known)
        openfootball_away = _canonical(away, openfootball_known)
        openfootball_mapped = bool(openfootball_home and openfootball_away and openfootball_home != openfootball_away)
        if openfootball_mapped:
            result = self._evaluate_rows(
                openfootball_rows,
                home_name=openfootball_home,
                away_name=openfootball_away,
                market=market,
                selection=selection,
                source="openfootball/football.json",
            )
            if result is not None:
                return result

        if csv_mapped or openfootball_mapped:
            return VerificationResult(False, "Insufficient independent recent form (fewer than three matches per side)")
        return VerificationResult(
            True,
            f"Independent football-data match unavailable for {home} vs {away}; using GoalCode H2H/recent-form evidence",
            source="goalcode_evidence",
        )
