import httpx
import pytest

from huf_sdk import HufStreamError, NotFoundError

from .conftest import json_resp, sse_resp
from .test_client import err


async def test_async_basic_and_errors(amake):
    c, rec = await_make(amake, json_resp({"id": "a", "name": "A"}))
    assert (await c.agents.get("a")).name == "A"
    assert rec.requests[0].headers["x-huf-api-key"] == "KEY"
    c, _ = await_make(amake, err(404))
    with pytest.raises(NotFoundError):
        await c.agents.get("zz")


def await_make(amake, *r, **kw):
    return amake(*r, **kw)


async def test_async_retry_and_idempotency(amake):
    c, rec = amake(err(503), json_resp({"id": "r"}))
    await c.responses.create("a", "hi")
    reqs = [r for r in rec.requests if isinstance(r, httpx.Request)]
    assert len(reqs) == 2 and reqs[0].headers["idempotency-key"] == reqs[1].headers["idempotency-key"]


async def test_async_stream_and_failure(amake):
    c, _ = amake(sse_resp({"type": "response.output_text.delta", "delta": "x"}, {"type": "response.completed"}))
    assert [e.type async for e in c.responses.stream("a", "hi")] == ["response.output_text.delta", "response.completed"]
    c, _ = amake(sse_resp({"type": "response.failed", "message": "no"}))
    with pytest.raises(HufStreamError):
        [e async for e in c.responses.stream("a", "hi")]


async def test_async_pagination_and_cancel(amake):
    c, rec = amake(json_resp({"items": [{"id": "1"}], "next_cursor": "n"}), json_resp({"items": [{"id": "2"}]}))
    assert [r.id async for r in c.runs.list()] == ["1", "2"]
    c, _ = amake(json_resp({"id": "1", "status": "cancelled"}))
    assert (await c.runs.cancel("1")).status == "cancelled"
