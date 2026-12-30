from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.core.logging import get_logger
from app.providers.base import ProviderError

logger = get_logger("providers.http")


class ProviderAcceptedError(ProviderError):
    """The provider accepted a request but did not complete it synchronously."""

    status_code = 202


class ResilientHttpClient:
    def __init__(
        self,
        base_url: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: float = 15.0,
        max_retries: int = 3,
        requests_per_minute: int = 30,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.client = httpx.AsyncClient(
            base_url=self.base_url,
            headers=headers or {},
            timeout=timeout,
            transport=transport,
            follow_redirects=True,
        )
        self.max_retries = max_retries
        self.min_interval = 60.0 / max(requests_per_minute, 1)
        self._last_request = 0.0
        self._lock = asyncio.Lock()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        await self.close()

    async def close(self) -> None:
        await self.client.aclose()

    async def _throttle(self) -> None:
        async with self._lock:
            elapsed = asyncio.get_event_loop().time() - self._last_request
            if elapsed < self.min_interval:
                await asyncio.sleep(self.min_interval - elapsed)
            self._last_request = asyncio.get_event_loop().time()

    async def _request(self, path: str, params: dict[str, Any] | None = None) -> httpx.Response:
        url = f"{self.base_url}/{path.lstrip('/')}"
        for attempt in range(self.max_retries + 1):
            await self._throttle()
            try:
                response = await self.client.get(path, params=params)
            except httpx.HTTPError as exc:
                if attempt >= self.max_retries:
                    raise ProviderError(f"Provider request failed: {type(exc).__name__}") from exc
                await asyncio.sleep(2 ** attempt)
                continue
            if response.status_code == 429:
                retry_after = float(response.headers.get("Retry-After", 2 ** (attempt + 1)))
                logger.warning("provider_rate_limited", url=url, attempt=attempt, retry_after=retry_after)
                if attempt >= self.max_retries:
                    raise ProviderError("Provider rate limit exceeded")
                await asyncio.sleep(min(retry_after, 60.0))
                continue
            if response.status_code in (202, 403):
                if attempt >= self.max_retries:
                    raise ProviderError(f"Provider blocked request {response.status_code} for {path}")
                await asyncio.sleep(2 ** attempt)
                continue
            if response.status_code >= 500:
                if attempt >= self.max_retries:
                    raise ProviderError(f"Provider server error {response.status_code}")
                await asyncio.sleep(2 ** attempt)
                continue
            if response.status_code >= 400:
                raise ProviderError(f"Provider client error {response.status_code} for {path}")
            return response
        raise ProviderError("Provider request exhausted retries")

    async def request_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        response = await self._request(path, params)
        content_type = (response.headers.get("content-type") or "").lower()
        try:
            return response.json()
        except ValueError as exc:
            snippet = " ".join(response.text[:200].split())
            raise ProviderError(
                f"Invalid JSON from provider at {path} (status={response.status_code}, content-type={content_type}, body={snippet!r})"
            ) from exc

    async def request_text(self, path: str, params: dict[str, Any] | None = None) -> str:
        response = await self._request(path, params)
        return response.text

    async def post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}/{path.lstrip('/')}"
        for attempt in range(self.max_retries + 1):
            await self._throttle()
            try:
                response = await self.client.post(path, json=payload)
            except httpx.HTTPError as exc:
                if attempt >= self.max_retries:
                    raise ProviderError(f"Provider request failed: {type(exc).__name__}") from exc
                await asyncio.sleep(2 ** attempt)
                continue
            if response.status_code == 429:
                retry_after = float(response.headers.get("Retry-After", 2 ** (attempt + 1)))
                if attempt >= self.max_retries:
                    raise ProviderError("Provider rate limit exceeded")
                await asyncio.sleep(min(retry_after, 60.0))
                continue
            if response.status_code == 202:
                raise ProviderAcceptedError(f"Provider accepted request but did not complete it (HTTP 202) for {path}")
            if response.status_code == 403:
                if attempt >= self.max_retries:
                    raise ProviderError(f"Provider blocked request {response.status_code} for {path}")
                await asyncio.sleep(2 ** attempt)
                continue
            if response.status_code >= 500:
                if attempt >= self.max_retries:
                    raise ProviderError(f"Provider server error {response.status_code}")
                await asyncio.sleep(2 ** attempt)
                continue
            if response.status_code >= 400:
                raise ProviderError(f"Provider client error {response.status_code} for {path}")
            try:
                return response.json()
            except ValueError as exc:
                snippet = " ".join(response.text[:200].split())
                raise ProviderError(
                    f"Invalid JSON from provider at {path} (status={response.status_code}, body={snippet!r})"
                ) from exc
        raise ProviderError("Provider request exhausted retries")
