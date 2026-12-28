from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.providers.api_football import APIFootballProvider
from app.providers.base import FootballProvider
from app.providers.football_data import FootballDataOrgProvider
from app.providers.sportmonks import SportmonksProvider

FACTORIES = {
    "api-football": (APIFootballProvider, "api_football_key"),
    "sportmonks": (SportmonksProvider, "sportmonks_api_key"),
    "football-data-org": (FootballDataOrgProvider, "football_data_api_key"),
}


def configured_provider_slugs() -> list[str]:
    return [slug for slug, (_cls, key_field) in FACTORIES.items() if getattr(settings, key_field)]


def create_provider(slug: str, *, transport: Any = None) -> FootballProvider:
    if slug not in FACTORIES:
        raise ValueError(f"Unknown provider: {slug}")
    cls, key_field = FACTORIES[slug]
    key = getattr(settings, key_field)
    if not key:
        raise ValueError(f"Credentials for {slug} are not configured")
    return cls(key, transport=transport)


def get_default_provider(*, transport: Any = None) -> FootballProvider:
    slug = settings.football_data_provider
    if slug not in configured_provider_slugs():
        available = configured_provider_slugs()
        if not available:
            raise ValueError("No football data provider credentials are configured")
        slug = available[0]
    return create_provider(slug, transport=transport)
