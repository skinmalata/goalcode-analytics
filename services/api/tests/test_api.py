import asyncio

import pytest


@pytest.mark.asyncio
async def test_health_and_database(client):
    ac, _ids = client
    response = await ac.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"


@pytest.mark.asyncio
async def test_fixtures_and_competitions(client):
    ac, ids = client
    competitions = await ac.get("/api/v1/competitions")
    assert competitions.status_code == 200
    assert any(c["id"] == ids["competition"] for c in competitions.json())

    fixtures = await ac.get("/api/v1/fixtures", params={"status": "scheduled"})
    assert fixtures.status_code == 200
    assert fixtures.json()["total"] == 2
    fixture_id = fixtures.json()["items"][0]["id"]
    assert fixture_id == ids["upcoming"]

    detail = await ac.get(f"/api/v1/fixtures/{fixture_id}")
    assert detail.status_code == 200
    assert detail.json()["home_team"]["name"] == "Arsenal"
    assert detail.json()["statistics"] == []

    missing = await ac.get("/api/v1/fixtures/00000000-0000-0000-0000-000000000000")
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_auth_and_admin_authorisation(client):
    ac, _ids = client
    assert (await ac.get("/api/v1/auth/me")).json()["role"] == "anonymous"
    assert (await ac.get("/api/v1/admin/dashboard")).status_code == 403
    user_dashboard = await ac.get("/api/v1/admin/dashboard", headers={"x-test-role": "user"})
    assert user_dashboard.status_code == 403
    admin_dashboard = await ac.get("/api/v1/admin/dashboard", headers={"x-test-role": "admin"})
    assert admin_dashboard.status_code == 200
    assert admin_dashboard.json()["emergency_pause"] is False
    assert (await ac.get("/api/v1/auth/me", headers={"x-test-role": "admin"})).json()["is_admin"] is True


@pytest.mark.asyncio
async def test_validation_errors(client):
    ac, _ids = client
    bad = await ac.get("/api/v1/predictions", params={"min_probability": 1.5})
    assert bad.status_code == 422
    bad_acc = await ac.post("/api/v1/accumulators", json={"name": "Bad", "prediction_ids": []},
                            headers={"x-test-role": "user"})
    assert bad_acc.status_code == 422


@pytest.mark.asyncio
async def test_public_sporty_builder_returns_code_and_pool_selections(client, monkeypatch):
    from app.api.v1 import builder

    calls = []

    async def fake_generate(_session, *, target_odds, max_legs, sport='all', include_basketball=True, shuffle=False, seed=None):
        calls.append((target_odds, max_legs, shuffle))
        return {
            "code": "SB48POOL",
            "resolved_count": 2,
            "combined_odds": 5.12,
            "selections": [
                {"eventId": "sr:match:1", "marketId": "1", "outcomeId": "1"},
                {"eventId": "sr:match:2", "marketId": "18", "specifier": "total=2.5", "outcomeId": "12"},
            ],
            "matches": [
                {"home_team": "Arsenal", "away_team": "Chelsea", "market": "1X2_HOME", "selection": "HOME", "odds": 2.1, "evidence_sources": ["h2h"]},
                {"home_team": "Milan", "away_team": "Roma", "market": "OVER_2.5", "selection": "OVER", "odds": 2.44, "evidence_sources": ["recent_form"]},
            ],
        }

    monkeypatch.setattr(builder, "create_code_from_pool", fake_generate)
    response = await client[0].post("/api/v1/sporty-builder/generate", json={"target_odds": 5, "max_legs": 4})
    assert response.status_code == 200
    assert response.json()["code"] == "SB48POOL"
    assert response.json()["matches"][0]["evidence_sources"] == ["h2h"]
    assert calls == [(5.0, 4, False)]


def test_public_builder_mode_has_no_management_routes():
    from fastapi import FastAPI
    from app.main import register_api_routes

    public_app = FastAPI()
    register_api_routes(public_app, builder_only=True)
    paths = set(public_app.openapi()["paths"])
    assert "/api/v1/sporty-builder/generate" in paths
    assert "/api/v1/health" in paths
    assert not any(path.startswith("/api/v1/admin") for path in paths)
    assert not any(path.startswith("/api/v1/auth") for path in paths)
    assert "/api/v1/strategy/run" not in paths
    assert "/api/v1/strategy/guard" not in paths
    assert not any(path.startswith("/api/v1/accumulators") for path in paths)


@pytest.mark.asyncio
async def test_builder_refreshes_empty_pool_in_background_without_management_endpoint(client, monkeypatch):
    from app.api.v1 import builder

    calls = {"generate": 0, "refresh": 0}

    async def fake_generate(_session, *, target_odds, max_legs, sport='all', include_basketball=True, shuffle=False, seed=None):
        calls["generate"] += 1
        if calls["generate"] == 1:
            raise ValueError("No evidence-qualified selections are available in the next 48 hours")
        return {"code": "LIVEPOOL", "target_odds": target_odds, "max_legs": max_legs}

    async def fake_refresh(_session, *, refresh):
        assert refresh is True
        calls["refresh"] += 1

    monkeypatch.setattr(builder, "create_code_from_pool", fake_generate)
    monkeypatch.setattr(builder, "run_strategy", fake_refresh)
    first = await client[0].post("/api/v1/sporty-builder/generate", json={"target_odds": 5, "max_legs": 4})
    assert first.status_code == 202
    await asyncio.sleep(0)
    response = await client[0].post("/api/v1/sporty-builder/generate", json={"target_odds": 5, "max_legs": 4})

    assert response.status_code == 200
    assert response.json()["code"] == "LIVEPOOL"
    assert calls == {"generate": 2, "refresh": 1}


@pytest.mark.asyncio
async def test_prediction_generation_publishing_and_grading(client):
    ac, _ids = client
    generated = await ac.post("/api/v1/admin/predictions/generate", headers={"x-test-role": "admin"})
    assert generated.status_code == 200
    assert generated.json()["created"] > 0

    preds = await ac.get("/api/v1/predictions", params={"published_only": False, "target_odds_min": 3.0, "target_odds_max": 5.0, "evidence_only": True})
    assert preds.status_code == 200
    items = preds.json()["items"]
    assert len(items) > 0
    assert all(p["is_published"] is False for p in items)
    assert all(0 <= p["calibrated_probability"] <= 1 for p in items)
    assert all(p["fair_odds"] > 0 for p in items)
    prediction_id = items[0]["id"]

    unpublished_publish = await ac.post("/api/v1/admin/predictions/publish",
                                        json={"prediction_ids": [prediction_id]},
                                        headers={"x-test-role": "user"})
    assert unpublished_publish.status_code == 403

    published = await ac.post("/api/v1/admin/predictions/publish",
                              json={"prediction_ids": [prediction_id]},
                              headers={"x-test-role": "admin"})
    assert published.status_code == 200
    assert published.json()["published"] == 1
    public = await ac.get("/api/v1/predictions", params={"published_only": True})
    assert public.json()["total"] == 1

    markets = await ac.get("/api/v1/markets")
    assert markets.status_code == 200 and len(markets.json()) > 50
    one = await ac.get("/api/v1/markets/1X2_HOME")
    assert one.json()["category"] == "1X2"

    assert (await ac.get("/api/v1/predictions/performance")).status_code == 200


@pytest.mark.asyncio
async def test_evidence_gated_target_odds_filters(client):
    ac, _ids = client
    generated = await ac.post("/api/v1/admin/predictions/generate", headers={"x-test-role": "admin"})
    assert generated.status_code == 200 and generated.json()["created"] > 0

    picks = await ac.get("/api/v1/predictions", params={
        "published_only": False, "target_odds_min": 3.0, "target_odds_max": 5.0,
        "evidence_only": True, "within_pool": True,
    })
    assert picks.status_code == 200
    items = picks.json()["items"]
    assert len(items) > 0
    for item in items:
        assert 3.0 <= item["fair_odds"] <= 5.0
        assert item["is_statistically_supported"] is True
        assert item["selection_family"] in {"team_to_score", "combo", "match_goals", "winner", "double_chance", "dnb"}
        assert item["evidence_sources"]
        assert item["evidence_detail"]["reason"]

    families = await ac.get("/api/v1/predictions", params={
        "published_only": False, "evidence_only": True, "selection_family": "winner",
    })
    assert all(i["selection_family"] == "winner" for i in families.json()["items"])

    markets = await ac.get("/api/v1/markets")
    codes = {m["market_id"] for m in markets.json()}
    assert {"TEAM_TO_SCORE_HOME", "TEAM_TO_SCORE_AWAY", "COMBO_TTS_HOME_OV2", "COMBO_BTTS_OV2", "OVER_2.5", "1X2_HOME", "DOUBLE_CHANCE_HOME_DRAW", "DNB_HOME", "BK_ML_HOME", "BK_TOTAL_OVER_215.5", "BK_COMBO_HOME_ML_TOTAL_OVER_215_5"} <= codes
    bk_market = await ac.get("/api/v1/markets/BK_TOTAL_OVER_215.5")
    assert bk_market.status_code == 200 and bk_market.json()["model_family"] == "basketball_points"


@pytest.mark.asyncio
async def test_accumulator_and_manual_booking_flow(client, monkeypatch):
    ac, _ids = client
    await ac.post("/api/v1/admin/predictions/generate", headers={"x-test-role": "admin"})
    preds = (await ac.get("/api/v1/predictions", params={"published_only": False, "target_odds_min": 3.0, "target_odds_max": 5.0, "evidence_only": True})).json()["items"]
    assert len(preds) >= 2
    await ac.post("/api/v1/admin/predictions/publish",
                  json={"prediction_ids": [p["id"] for p in preds[:2]]},
                  headers={"x-test-role": "admin"})

    created = await ac.post("/api/v1/accumulators",
                            json={"name": "Test slip", "prediction_ids": [p["id"] for p in preds[:2]]},
                            headers={"x-test-role": "user"})
    assert created.status_code == 200
    acc = created.json()
    assert acc["legs_count"] == 2
    assert 0 <= acc["combined_probability"] <= 1
    assert acc["independence_warning"] is True or acc["independence_warning"] is False

    listed = await ac.get("/api/v1/accumulators", headers={"x-test-role": "user"})
    assert listed.json()["total"] == 1
    assert (await ac.get("/api/v1/accumulators", headers={"x-test-role": "anonymous"})).status_code == 401

    integrations = await ac.get("/api/v1/booking/integrations")
    assert integrations.status_code == 200
    assert integrations.json()[0]["mode"] == "manual"

    booking = await ac.post("/api/v1/booking/requests", params={"accumulator_id": acc["id"]},
                            headers={"x-test-role": "user"})
    assert booking.status_code == 200
    assert "has not generated or verified" in booking.json()["notice"]

    async def fake_create_code(_session, _accumulator):
        return {
            "code": "SB12345", "resolved_count": 2,
            "selections": [
                {"eventId": "sr:match:1", "marketId": "1", "outcomeId": "1"},
                {"eventId": "sr:match:2", "marketId": "18", "specifier": "total=2.5", "outcomeId": "12"},
            ],
        }

    monkeypatch.setattr("app.api.v1.accumulators.create_code_from_accumulator", fake_create_code)
    generated = await ac.post(f"/api/v1/accumulators/{acc['id']}/booking-code", headers={"x-test-role": "user"})
    assert generated.status_code == 200
    assert generated.json()["code"] == "SB12345"
    assert generated.json()["resolved_count"] == 2

    code = await ac.post("/api/v1/booking/codes",
                         params={"booking_request_id": booking.json()["id"]},
                         json={"code": "EXT-12345"}, headers={"x-test-role": "user"})
    assert code.status_code == 200
    assert code.json()["is_verified"] is False and code.json()["source"] == "user_entered"

    deleted = await ac.delete(f"/api/v1/accumulators/{acc['id']}", headers={"x-test-role": "user"})
    assert deleted.status_code == 204
