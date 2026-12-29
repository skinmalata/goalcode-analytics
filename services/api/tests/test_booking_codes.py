from __future__ import annotations

import json

import httpx
import pytest

from app.services.booking_codes_service import SportyBetBookingClient

CREATE_PAYLOAD = {"bizCode": 10000, "isAvailable": True, "data": {"shareCode": "KA6J7J"}}
DECODE_PAYLOAD = {
    "bizCode": 10000,
    "isAvailable": True,
    "message": "Success",
    "data": {
        "shareCode": "KA6J7J",
        "ticket": {"selections": [{"eventId": "sr:match:72221546", "marketId": "1", "outcomeId": "1"}]},
    },
}


@pytest.mark.asyncio
async def test_sportybet_booking_code_mint_and_decode():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.headers["current-country"] == "NG"
        if request.method == "POST":
            assert request.url.path == "/api/ng/orders/share"
            return httpx.Response(200, json=CREATE_PAYLOAD)
        return httpx.Response(200, json=DECODE_PAYLOAD)

    client = SportyBetBookingClient(transport=httpx.MockTransport(handler))
    selections = [{"eventId": "sr:match:72221546", "marketId": "1", "specifier": None, "outcomeId": "1"}]
    async with client.http.client:
        created = await client.create_code(selections)
        decoded = await client.decode_code("ka6j7j")

    assert created["code"] == "KA6J7J"
    assert json.loads(seen[0].content) == {"selections": selections}
    assert seen[1].url.path == "/api/ng/orders/share/KA6J7J"
    assert decoded["data"]["ticket"]["selections"][0]["eventId"] == "sr:match:72221546"


@pytest.mark.asyncio
async def test_sportybet_booking_code_rejects_failed_provider_response():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"bizCode": 5000, "message": "Selection unavailable"})

    client = SportyBetBookingClient(transport=httpx.MockTransport(handler))
    async with client.http.client:
        with pytest.raises(ValueError, match="Selection unavailable"):
            await client.create_code([{"eventId": "sr:match:1", "marketId": "1", "outcomeId": "1"}])
