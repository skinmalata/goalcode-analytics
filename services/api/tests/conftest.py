from __future__ import annotations

import sys
import os
from pathlib import Path
from datetime import datetime, timedelta, timezone
from uuid import uuid4

API_ROOT = Path(__file__).resolve().parents[1]
ROOT = API_ROOT.parents[1]
os.environ.setdefault("PUBLIC_BUILDER_ONLY", "false")
for path in (str(API_ROOT), str(ROOT / "packages")):
    if path not in sys.path:
        sys.path.insert(0, path)


import httpx
import pytest
import pytest_asyncio
from fastapi import Request

from app.core.database import Base, SessionLocal, engine, get_session
from app.main import app
from app import models
from app.models.admin import AutomationJob, Profile, SystemSetting, UserRole
from app.models.basketball import (
    BasketballCompetition, BasketballFixture, BasketballHeadToHead, BasketballTeam,
)
from app.models.football import Competition, DataProvider, Fixture, Team
from app.models.predictions import ModelVersion
from app.security.auth import AuthContext, get_auth_context
from app.services.grading_service import grade_completed_fixtures
from app.services.prediction_service import run_prediction_pipeline

ADMIN_ID = str(uuid4())
USER_ID = str(uuid4())


@pytest_asyncio.fixture
async def client():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async with SessionLocal() as session:
        provider = DataProvider(id=str(uuid4()), name="Test Provider", slug="api-football",
                                base_url="https://example.com", api_key_env_var="API_FOOTBALL_KEY",
                                is_active=True, capabilities={"fixtures": True})
        comp = Competition(id=str(uuid4()), provider_id=provider.id, external_id="1", name="Premier League")
        teams = [Team(id=str(uuid4()), provider_id=provider.id, external_id=str(i), name=name)
                 for i, name in enumerate(["Arsenal", "Chelsea", "Liverpool", "Everton"], start=1)]
        model = ModelVersion(id=str(uuid4()), name="Baseline", version="test-1.0.0", algorithm="poisson_dixon_coles",
                             is_active=True, config={"rho": -0.13, "min_sample_matches": 5})
        for uid, role in ((ADMIN_ID, "admin"), (USER_ID, "user")):
            session.add(Profile(id=uid, email=f"{role}@example.com", display_name=role))
            session.add(UserRole(id=str(uuid4()), user_id=uid, role=role))
        for name, job_type in (("ingestion", "ingestion"), ("predictions", "predictions"), ("grading", "grading")):
            session.add(AutomationJob(id=str(uuid4()), name=name, job_type=job_type, enabled=True))
        session.add(SystemSetting(key="emergency_pause", value={"enabled": False}))
        session.add(SystemSetting(key="auto_publish_predictions", value={"enabled": False}))
        session.add(SystemSetting(key="prediction_min_probability", value=0.20))
        session.add(SystemSetting(key="target_odds_min", value=3.0))
        session.add(SystemSetting(key="target_odds_max", value=5.0))
        session.add_all([provider, comp, model, *teams])

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        scores_a = [(3, 2), (0, 0), (2, 2), (3, 1), (1, 1), (0, 1), (3, 2), (1, 1), (2, 1), (1, 0)]
        scores_b = [(2, 2), (1, 1), (3, 2), (0, 0), (2, 1), (1, 1), (2, 2), (0, 1), (3, 1), (1, 0)]
        scores_c = [(1, 2), (2, 2), (0, 3), (1, 1), (2, 1), (1, 1), (1, 3), (0, 0), (2, 2), (1, 0)]
        scores_d = [(2, 2), (1, 1), (0, 3), (1, 2), (1, 1), (2, 1), (0, 2), (1, 1), (2, 2), (1, 0)]
        for i in range(10):
            day = now - timedelta(days=(i + 1) * 2)
            for suffix, home, away, (hs, as_) in (
                ("a", teams[0], teams[2], scores_a[i]),
                ("b", teams[1], teams[3], scores_b[i]),
                ("c", teams[2], teams[1], scores_c[i]),
                ("d", teams[3], teams[0], scores_d[i]),
            ):
                session.add(Fixture(id=str(uuid4()), provider_id=provider.id, external_id=f"past-{i}-{suffix}",
                                    competition_id=comp.id, home_team_id=home.id, away_team_id=away.id,
                                    kickoff_at=day, status="finished", home_score=hs, away_score=as_,
                                    half_time_home_score=hs // 2, half_time_away_score=as_ // 2))
        for i, (hs, as_) in enumerate([(3, 2), (2, 2), (3, 1), (2, 2), (3, 0)]):
            session.add(Fixture(id=str(uuid4()), provider_id=provider.id, external_id=f"h2h-{i}",
                                competition_id=comp.id, home_team_id=teams[0].id, away_team_id=teams[1].id,
                                kickoff_at=now - timedelta(days=(i + 1) * 5), status="finished",
                                home_score=hs, away_score=as_, half_time_home_score=hs // 2, half_time_away_score=as_ // 2))
        kickoff = now + timedelta(hours=6)
        upcoming = Fixture(id=str(uuid4()), provider_id=provider.id, external_id="upcoming-1",
                           competition_id=comp.id, home_team_id=teams[0].id, away_team_id=teams[1].id,
                           kickoff_at=kickoff, status="scheduled", statistics_last_synced_at=now)
        upcoming2 = Fixture(id=str(uuid4()), provider_id=provider.id, external_id="upcoming-2",
                            competition_id=comp.id, home_team_id=teams[1].id, away_team_id=teams[3].id,
                            kickoff_at=kickoff + timedelta(hours=3), status="scheduled", statistics_last_synced_at=now)
        session.add_all([upcoming, upcoming2])

        bcomp = BasketballCompetition(id=str(uuid4()), provider_id=provider.id, external_id="NBA", name="NBA")
        bteams = [BasketballTeam(id=str(uuid4()), provider_id=provider.id, external_id=str(i), name=name)
                  for i, name in enumerate(["Lakers", "Celtics", "Warriors", "Bulls"], start=1)]
        b_upcoming = []
        for i in range(3):
            b_upcoming.append(BasketballFixture(
                id=str(uuid4()), provider_id=provider.id, external_id=f"bk-upcoming-{i}",
                competition_id=bcomp.id, home_team_id=bteams[i].id, away_team_id=bteams[i + 1].id,
                kickoff_at=now + timedelta(hours=8 + i * 6), status="scheduled",
                statistics_last_synced_at=now,
            ))
        session.add_all([bcomp, *bteams, *b_upcoming])
        for i in range(10):
            day = now - timedelta(days=i + 1)
            for j, (home, away) in enumerate(((bteams[0], bteams[1]), (bteams[1], bteams[2]),
                                              (bteams[2], bteams[3]), (bteams[3], bteams[0]))):
                session.add(BasketballHeadToHead(
                    home_team_id=home.id, away_team_id=away.id, played_at=day,
                    home_score=120 + (i % 3), away_score=104 - (i % 2), status="finished",
                ))
        for i in range(5):
            session.add(BasketballHeadToHead(
                home_team_id=bteams[0].id, away_team_id=bteams[1].id,
                played_at=now - timedelta(days=20 + i), home_score=122, away_score=105, status="finished",
            ))
        await session.commit()
        ids = {"provider": provider.id, "competition": comp.id, "teams": [str(t.id) for t in teams],
               "upcoming": upcoming.id, "basketball_fixtures": [str(f.id) for f in b_upcoming]}

    async def override_session():
        async with SessionLocal() as s:
            yield s

    def override_auth(request: Request):
        if request.headers.get("x-test-role") == "admin":
            return AuthContext(user_id=ADMIN_ID, role="admin")
        if request.headers.get("x-test-role") == "user":
            return AuthContext(user_id=USER_ID, role="user")
        return AuthContext(user_id=None, role="anonymous")

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_auth_context] = override_auth

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac, ids

    app.dependency_overrides.clear()
