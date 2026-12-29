from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.providers.api_football import APIFootballProvider
from app.providers.base import FootballProvider
from app.providers.football_data import FootballDataOrgProvider
from app.providers.football_data_csv import FootballDataCsvProvider
from app.providers.manual import ManualProvider
from app.providers.sportmonks import SportmonksProvider
from app.providers.sportybet import SportyBetProvider

FACTORIES = {
    "api-football": (APIFootballProvider, "api_football_key"),
    "sportmonks": (SportmonksProvider, "sportmonks_api_key"),
    "football-data-org": (FootballDataOrgProvider, "football_data_api_key"),
    "sportybet": (SportyBetProvider, None),
    "football-data-csv": (FootballDataCsvProvider, None),
    "manual": (ManualProvider, None),
}

_shared_sportybet_provider: SportyBetProvider | None = None


def configured_provider_slugs() -> list[str]:
    return [slug for slug, (_cls, key_field) in FACTORIES.items() if key_field is None or getattr(settings, key_field)]


def create_provider(slug: str, *, transport: Any = None) -> FootballProvider:
    if slug not in FACTORIES:
        raise ValueError(f"Unknown provider: {slug}")
    cls, key_field = FACTORIES[slug]
    if key_field is None:
        return cls()
    key = getattr(settings, key_field)
    if not key:
        raise ValueError(f"Credentials for {slug} are not configured")
    return cls(key, transport=transport)


def get_default_provider(*, transport: Any = None) -> FootballProvider:
    slug = settings.football_data_provider
    if slug not in configured_provider_slugs():
        available = configured_provider_slugs()
        slug = available[0]
    return create_provider(slug, transport=transport)


def get_shared_sportybet_provider() -> SportyBetProvider:
    """Return the process-wide schedule resolver used by the builder and worker."""
    global _shared_sportybet_provider
    if _shared_sportybet_provider is None:
        _shared_sportybet_provider = SportyBetProvider()
    return _shared_sportybet_provider


async def close_shared_sportybet_provider() -> None:
    global _shared_sportybet_provider
    if _shared_sportybet_provider is not None:
        await _shared_sportybet_provider.close()
        _shared_sportybet_provider = None
