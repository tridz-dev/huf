import json
import pathlib

import httpx
import pytest

from huf_sdk import AsyncHuf, Huf

SNAPSHOT = pathlib.Path(__file__).resolve().parents[3] / "huf/api/v1/tests/openapi_snapshot.json"


def env(data, **meta):
    return {"data": data, "meta": meta, "request_id": "req-1"}


def json_resp(data, status=200, headers=None):
    h = {"X-Huf-Api-Version": "v1", **(headers or {})}
    return httpx.Response(status, json=env(data) if status < 400 else data, headers=h)


def sse_resp(*events, status=200):
    body = "".join(
        (f"id: {e['id']}\n" if "id" in e else "") + f"data: {json.dumps({k: v for k, v in e.items() if k != 'id'})}\n\n"
        for e in events
    )
    return httpx.Response(status, text=body, headers={"content-type": "text/event-stream", "X-Huf-Api-Version": "v1"})


class Recorder:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request):
        self.requests.append(request)
        r = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        return r(request) if callable(r) else r


@pytest.fixture
def make():
    def _make(*responses, **kw):
        rec = Recorder(*responses)
        c = Huf("https://x.test", "KEY", transport=httpx.MockTransport(rec), **kw)
        c._sleep = lambda s: rec.requests.append(("sleep", s))
        return c, rec
    return _make


@pytest.fixture
def amake():
    def _make(*responses, **kw):
        rec = Recorder(*responses)
        c = AsyncHuf("https://x.test", "KEY", transport=httpx.MockTransport(rec), **kw)

        async def sl(s):
            rec.requests.append(("sleep", s))
        c._sleep = sl
        return c, rec
    return _make
