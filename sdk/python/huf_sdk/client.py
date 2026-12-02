"""Sync and async clients for the Huf public API v1."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx

from . import _core, catalogue, resources
from .auth import resolve_api_key
from .errors import HufConnectionError
from .streaming import StreamEvent, aparse_sse, parse_sse

DEFAULT_TIMEOUT = 60.0


class _Base:
    def __init__(self, base_url: str | None, api_key: str | None, timeout: float, max_retries: int,
                 backoff: float):
        import os
        base_url = base_url or os.environ.get("HUF_SITE")
        if not base_url:
            raise ValueError("base_url is required (or set HUF_SITE)")
        self.base_url = base_url.rstrip("/")
        self.api_key = resolve_api_key(api_key)
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff

    def _prep(self, method, path, params, json, headers, idem):
        h = _core.request_headers(method, idem, json is not None, headers)
        return dict(method=method, url=_core.build_url(path), params=_core.clean_params(params), json=json, headers=h)


class Huf(_Base):
    """Synchronous client.

        huf = Huf("https://my.site", api_key="...")
        for ev in huf.responses.stream("my-agent", "hello"): print(ev.get("delta"))
    """

    def __init__(self, base_url: str | None = None, api_key: str | None = None, *, timeout: float = DEFAULT_TIMEOUT,
                 max_retries: int = 3, backoff: float = 0.5, http_client: httpx.Client | None = None,
                 transport: httpx.BaseTransport | None = None):
        super().__init__(base_url, api_key, timeout, max_retries, backoff)
        self._http = http_client or httpx.Client(base_url=self.base_url, timeout=timeout, transport=transport)
        self._http.headers.update(_core.default_headers(self.api_key))
        self._sleep = time.sleep
        self.agents = resources.Agents(self)
        self.conversations = resources.Conversations(self)
        self.runs = resources.Runs(self)
        self.responses = resources.Responses(self)
        catalogue.attach(self, False)

    def close(self) -> None: self._http.close()
    def __enter__(self): return self
    def __exit__(self, *a): self.close()

    def ping(self) -> dict: return self._request("GET", "/ping")
    def me(self) -> dict: return self._request("GET", "/me")

    def _send(self, req: dict, stream: bool):
        attempt = 0
        while True:
            try:
                built = self._http.build_request(**req)
                resp = self._http.send(built, stream=stream)
            except httpx.TransportError as exc:
                if attempt >= self.max_retries:
                    raise HufConnectionError(str(exc) or exc.__class__.__name__) from exc
                self._sleep(_core.retry_delay(attempt, None, self.backoff))
                attempt += 1
                continue
            if resp.status_code in _core.RETRY_STATUSES and attempt < self.max_retries:
                ra = _retry_after(resp)
                resp.close()
                self._sleep(_core.retry_delay(attempt, ra, self.backoff))
                attempt += 1
                continue
            return resp

    def _request(self, method: str, path: str, *, params=None, json=None, headers=None,
                 idempotency_key: str | None = None) -> Any:
        resp = self._send(self._prep(method, path, params, json, headers, idempotency_key), False)
        if resp.status_code >= 400:
            raise _core.parse_error(resp.status_code, resp)
        _core.check_version(resp.headers)
        return _core.unwrap(resp)

    def _stream(self, method: str, path: str, *, params=None, json=None, headers=None) -> Iterator[StreamEvent]:
        h = {"Accept": "text/event-stream", **(headers or {})}
        resp = self._send(self._prep(method, path, params, json, h, None), True)
        try:
            if resp.status_code >= 400:
                resp.read()
                raise _core.parse_error(resp.status_code, resp)
            _core.check_version(resp.headers)
            yield from parse_sse(resp.iter_lines())
        finally:
            resp.close()


class AsyncHuf(_Base):
    """Asynchronous client with the same surface as `Huf`."""

    def __init__(self, base_url: str | None = None, api_key: str | None = None, *, timeout: float = DEFAULT_TIMEOUT,
                 max_retries: int = 3, backoff: float = 0.5, http_client: httpx.AsyncClient | None = None,
                 transport: httpx.AsyncBaseTransport | None = None):
        super().__init__(base_url, api_key, timeout, max_retries, backoff)
        self._http = http_client or httpx.AsyncClient(base_url=self.base_url, timeout=timeout, transport=transport)
        self._http.headers.update(_core.default_headers(self.api_key))
        self._sleep = asyncio.sleep
        self.agents = resources.AsyncAgents(self)
        self.conversations = resources.AsyncConversations(self)
        self.runs = resources.AsyncRuns(self)
        self.responses = resources.AsyncResponses(self)
        catalogue.attach(self, True)

    async def aclose(self) -> None: await self._http.aclose()
    async def __aenter__(self): return self
    async def __aexit__(self, *a): await self.aclose()

    async def ping(self) -> dict: return await self._request("GET", "/ping")
    async def me(self) -> dict: return await self._request("GET", "/me")

    async def _send(self, req: dict, stream: bool):
        attempt = 0
        while True:
            try:
                built = self._http.build_request(**req)
                resp = await self._http.send(built, stream=stream)
            except httpx.TransportError as exc:
                if attempt >= self.max_retries:
                    raise HufConnectionError(str(exc) or exc.__class__.__name__) from exc
                await self._sleep(_core.retry_delay(attempt, None, self.backoff))
                attempt += 1
                continue
            if resp.status_code in _core.RETRY_STATUSES and attempt < self.max_retries:
                ra = _retry_after(resp)
                await resp.aclose()
                await self._sleep(_core.retry_delay(attempt, ra, self.backoff))
                attempt += 1
                continue
            return resp

    async def _request(self, method: str, path: str, *, params=None, json=None, headers=None,
                       idempotency_key: str | None = None) -> Any:
        resp = await self._send(self._prep(method, path, params, json, headers, idempotency_key), False)
        if resp.status_code >= 400:
            raise _core.parse_error(resp.status_code, resp)
        _core.check_version(resp.headers)
        return _core.unwrap(resp)

    async def _stream(self, method: str, path: str, *, params=None, json=None, headers=None) -> AsyncIterator[StreamEvent]:
        h = {"Accept": "text/event-stream", **(headers or {})}
        resp = await self._send(self._prep(method, path, params, json, h, None), True)
        try:
            if resp.status_code >= 400:
                await resp.aread()
                raise _core.parse_error(resp.status_code, resp)
            _core.check_version(resp.headers)
            async for ev in aparse_sse(resp.aiter_lines()):
                yield ev
        finally:
            await resp.aclose()


def _retry_after(resp: httpx.Response) -> float | None:
    try:
        v = resp.headers.get("retry-after")
        return float(v) if v is not None else None
    except ValueError:
        return None
