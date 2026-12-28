"""Live API integration harness. Set INTEGRATION_API_URL to enable."""

from __future__ import annotations

import os

import httpx
import pytest

BASE_URL = os.environ.get("INTEGRATION_API_URL", "").rstrip("/")

pytestmark = pytest.mark.skipif(not BASE_URL, reason="INTEGRATION_API_URL is not configured")


@pytest.fixture
def client():
    with httpx.Client(base_url=BASE_URL, timeout=20.0) as c:
        yield c


def test_health_and_markets(client):
    assert client.get("/health").status_code == 200
    markets = client.get("/api/v1/markets")
    assert markets.status_code == 200
    codes = {m["market_id"] for m in markets.json()}
    assert "TEAM_TO_SCORE_HOME" in codes and "BK_TOTAL_OVER_215.5" in codes


def test_evidence_picks_and_strategy_pool(client):
    picks = client.get("/api/v1/predictions", params={
        "published_only": True, "evidence_only": True,
        "target_odds_min": 3.0, "target_odds_max": 5.0,
    })
    assert picks.status_code == 200
    for item in picks.json()["items"]:
        assert 3.0 <= item["fair_odds"] <= 5.0
        assert item["is_statistically_supported"] is True

    status = client.get("/api/v1/strategy/status")
    assert status.status_code == 200
    pool = status.json()["pool"]
    assert pool["horizon_hours"] <= 48
    assert pool["status"] in {"healthy", "thin", "empty"}

    saved = client.get("/api/v1/strategy/picks")
    assert saved.status_code == 200
    assert isinstance(saved.json()["picks"], list)
