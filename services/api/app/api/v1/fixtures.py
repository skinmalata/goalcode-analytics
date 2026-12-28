from __future__ import annotations

from datetime import date, datetime
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.errors import NotFoundError
from app.models.football import Competition, Country, Fixture, FixtureStatistic, Team
from app.schemas.common import Paginated
from app.schemas.football import CompetitionOut, FixtureDetailOut, FixtureOut, FixtureStatisticOut, TeamOut

router = APIRouter(tags=["fixtures"])


def _parse_day(value: date) -> tuple[datetime, datetime]:
    start = datetime(value.year, value.month, value.day)
    return start, datetime(value.year, value.month, value.day, 23, 59, 59, 999999)


@router.get("/competitions", response_model=list[CompetitionOut])
async def list_competitions(session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(Competition).where(Competition.is_active.is_(True)).order_by(Competition.name))).scalars()
    return list(rows)


@router.get("/leagues", response_model=list[CompetitionOut])
async def list_leagues(session: AsyncSession = Depends(get_session)):
    return await list_competitions(session)


@router.get("/teams", response_model=list[TeamOut])
async def list_teams(competition_id: str | None = None, session: AsyncSession = Depends(get_session)):
    query = select(Team).order_by(Team.name)
    if competition_id:
        query = query.join(Fixture, or_(Fixture.home_team_id == Team.id, Fixture.away_team_id == Team.id)).where(Fixture.competition_id == competition_id).distinct()
    return list((await session.execute(query)).scalars())


@router.get("/fixtures", response_model=Paginated[FixtureOut])
async def list_fixtures(
    date_filter: date | None = Query(default=None, alias="date"),
    date_from: date | None = None,
    date_to: date | None = None,
    status: str | None = None,
    competition_id: str | None = None,
    search: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> Paginated[FixtureOut]:
    query = select(Fixture)
    count_query = select(func.count()).select_from(Fixture)
    if date_filter:
        start, end = _parse_day(date_filter)
        query = query.where(Fixture.kickoff_at >= start, Fixture.kickoff_at <= end)
        count_query = count_query.where(Fixture.kickoff_at >= start, Fixture.kickoff_at <= end)
    if date_from:
        start, _ = _parse_day(date_from)
        query = query.where(Fixture.kickoff_at >= start)
        count_query = count_query.where(Fixture.kickoff_at >= start)
    if date_to:
        _, end = _parse_day(date_to)
        query = query.where(Fixture.kickoff_at <= end)
        count_query = count_query.where(Fixture.kickoff_at <= end)
    if status:
        query = query.where(Fixture.status == status)
        count_query = count_query.where(Fixture.status == status)
    if competition_id:
        query = query.where(Fixture.competition_id == competition_id)
        count_query = count_query.where(Fixture.competition_id == competition_id)
    if search:
        pattern = f"%{search.strip()}%"
        query = query.join(Team, or_(Team.id == Fixture.home_team_id, Team.id == Fixture.away_team_id)).where(Team.name.ilike(pattern)).distinct()
        count_query = count_query.join(Team, or_(Team.id == Fixture.home_team_id, Team.id == Fixture.away_team_id)).where(Team.name.ilike(pattern)).distinct()

    total = (await session.execute(count_query)).scalar_one()
    rows = (await session.execute(query.order_by(Fixture.kickoff_at).offset(offset).limit(limit))).scalars().all()
    ids = [str(f.id) for f in rows]
    team_ids = {tid for f in rows for tid in (f.home_team_id, f.away_team_id)}
    comp_ids = {f.competition_id for f in rows}
    teams = {str(t.id): t for t in (await session.execute(select(Team).where(Team.id.in_(team_ids)))).scalars()} if team_ids else {}
    comps = {str(c.id): c for c in (await session.execute(select(Competition).where(Competition.id.in_(comp_ids)))).scalars()} if comp_ids else {}
    items = []
    for f in rows:
        item = FixtureOut.model_validate(f)
        item.home_team = TeamOut.model_validate(teams[str(f.home_team_id)]) if str(f.home_team_id) in teams else None
        item.away_team = TeamOut.model_validate(teams[str(f.away_team_id)]) if str(f.away_team_id) in teams else None
        item.competition = CompetitionOut.model_validate(comps[str(f.competition_id)]) if str(f.competition_id) in comps else None
        items.append(item)
    return Paginated(items=items, total=total, limit=limit, offset=offset)


@router.get("/fixtures/{fixture_id}", response_model=FixtureDetailOut)
async def get_fixture(fixture_id: str, session: AsyncSession = Depends(get_session)):
    fixture = (await session.execute(select(Fixture).where(Fixture.id == fixture_id))).scalar_one_or_none()
    if fixture is None:
        raise NotFoundError("Fixture not found")
    stats = (await session.execute(select(FixtureStatistic).where(FixtureStatistic.fixture_id == fixture.id))).scalars().all()
    teams = (await session.execute(select(Team).where(Team.id.in_([fixture.home_team_id, fixture.away_team_id])))).scalars().all()
    team_map = {str(t.id): TeamOut.model_validate(t) for t in teams}
    competition = (await session.execute(select(Competition).where(Competition.id == fixture.competition_id))).scalar_one_or_none()
    detail = FixtureDetailOut.model_validate(fixture)
    detail.home_team = team_map.get(str(fixture.home_team_id))
    detail.away_team = team_map.get(str(fixture.away_team_id))
    detail.competition = CompetitionOut.model_validate(competition) if competition else None
    detail.statistics = [FixtureStatisticOut.model_validate(s) for s in stats]
    return detail


@router.get("/fixtures/{fixture_id}/statistics", response_model=list[FixtureStatisticOut])
async def get_fixture_statistics(fixture_id: str, session: AsyncSession = Depends(get_session)):
    fixture = (await session.execute(select(Fixture.id).where(Fixture.id == fixture_id))).scalar_one_or_none()
    if fixture is None:
        raise NotFoundError("Fixture not found")
    rows = (await session.execute(select(FixtureStatistic).where(FixtureStatistic.fixture_id == fixture_id))).scalars()
    return [FixtureStatisticOut.model_validate(r) for r in rows]
