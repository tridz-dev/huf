import httpx
import pytest

from huf_sdk import (
    AuthenticationError,
    ConflictError,
    Huf,
    HufApiError,
    HufConnectionError,
    HufStreamError,
    HufVersionError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
    ValidationError,
)
from huf_sdk._version import __version__

from .conftest import json_resp, sse_resp


def err(status, code="x", message="m", headers=None):
    return httpx.Response(status, json={"error": {"code": code, "message": message, "request_id": "r9"}},
                          headers={"X-Huf-Api-Version": "v1", **(headers or {})})


def test_headers_and_models(make):
    c, rec = make(json_resp({"items": [{"id": "a", "name": "A"}], "limit": 20, "next_cursor": None}))
    out = c.agents.list()
    assert out.items[0].name == "A"
    r = rec.requests[0]
    assert r.headers["x-huf-api-key"] == "KEY"
    assert r.headers["user-agent"] == f"huf-sdk/{__version__}"
    assert str(r.url) == "https://x.test/huf/api/v1/agents"
    assert "idempotency-key" not in r.headers


def test_no_key_sends_no_auth_header():
    seen = []
    t = httpx.MockTransport(lambda r: (seen.append(r), json_resp({"status": "ok"}))[1])
    assert Huf("https://x.test", transport=t).ping() == {"status": "ok"}
    assert "x-huf-api-key" not in seen[0].headers


def test_base_url_required(monkeypatch):
    monkeypatch.delenv("HUF_SITE", raising=False)
    with pytest.raises(ValueError):
        Huf()


def test_env_defaults(monkeypatch):
    monkeypatch.setenv("HUF_SITE", "https://e.test/")
    monkeypatch.setenv("HUF_API_KEY", "ENV")
    seen = []
    c = Huf(transport=httpx.MockTransport(lambda r: (seen.append(r), json_resp({}))[1]))
    c.me()
    assert seen[0].headers["x-huf-api-key"] == "ENV" and seen[0].url.host == "e.test"


@pytest.mark.parametrize("status,cls", [
    (401, AuthenticationError), (403, PermissionDeniedError), (404, NotFoundError),
    (400, ValidationError), (409, ConflictError), (418, HufApiError),
])
def test_error_mapping(make, status, cls):
    c, _ = make(err(status, "code_x", "boom"))
    with pytest.raises(cls) as ei:
        c.agents.get("a")
    e = ei.value
    assert (e.status, e.code, e.message, e.request_id) == (status, "code_x", "boom", "r9")


def test_non_json_error_body(make):
    c, _ = make(httpx.Response(404, text="<html>nope</html>"))
    with pytest.raises(NotFoundError) as ei:
        c.agents.get("a")
    assert ei.value.code == "http_error"


def test_retry_on_5xx_then_success_reuses_idempotency_key(make):
    c, rec = make(err(503), err(500), json_resp({"id": "r1", "status": "queued"}))
    run = c.responses.create("ag", "hi")
    assert run.id == "r1"
    reqs = [r for r in rec.requests if isinstance(r, httpx.Request)]
    assert len(reqs) == 3
    keys = {r.headers["idempotency-key"] for r in reqs}
    assert len(keys) == 1 and len(next(iter(keys))) >= 16
    assert sum(1 for r in rec.requests if isinstance(r, tuple)) == 2


def test_distinct_calls_get_distinct_keys(make):
    c, rec = make(json_resp({"id": "r"}))
    c.runs.cancel("a")
    c.runs.cancel("a")
    assert rec.requests[0].headers["idempotency-key"] != rec.requests[1].headers["idempotency-key"]


def test_429_honours_retry_after(make):
    c, rec = make(err(429, "rate_limited", headers={"Retry-After": "7"}), json_resp({"status": "ok"}))
    c.ping()
    assert ("sleep", 7.0) in rec.requests


def test_retries_exhausted_raises_typed(make):
    c, rec = make(err(429, "rate_limited", headers={"Retry-After": "1"}), max_retries=2)
    with pytest.raises(RateLimitError) as ei:
        c.ping()
    assert ei.value.retry_after == 1.0
    assert len([r for r in rec.requests if isinstance(r, httpx.Request)]) == 3


def test_5xx_final_is_server_error(make):
    c, _ = make(err(502), max_retries=0)
    with pytest.raises(ServerError):
        c.ping()


def test_4xx_not_retried(make):
    c, rec = make(err(403))
    with pytest.raises(PermissionDeniedError):
        c.ping()
    assert len(rec.requests) == 1


def test_connection_error_retried_then_raised():
    calls = []

    def boom(r):
        calls.append(1)
        raise httpx.ConnectError("down")
    c = Huf("https://x.test", "K", transport=httpx.MockTransport(boom), max_retries=2)
    c._sleep = lambda s: None
    with pytest.raises(HufConnectionError):
        c.ping()
    assert len(calls) == 3


def test_version_mismatch(make):
    c, _ = make(httpx.Response(200, json={"data": {}}, headers={"X-Huf-Api-Version": "v2"}))
    with pytest.raises(HufVersionError):
        c.ping()


def test_missing_version_header_ok(make):
    c, _ = make(httpx.Response(200, json={"data": {"status": "ok"}}))
    assert c.ping()["status"] == "ok"


def test_conversations_and_resume_bodies(make):
    c, rec = make(json_resp({"id": "c1", "agent_id": "a"}))
    c.conversations.create("a", title="T")
    c.conversations.list(agent_id="a")
    c.runs.resume("r", decision="approve", approval_id="ap")
    import json
    assert json.loads(rec.requests[0].content) == {"agent_id": "a", "title": "T"}
    assert rec.requests[1].url.params["agent_id"] == "a"
    assert json.loads(rec.requests[2].content) == {"decision": "approve", "approval_id": "ap"}


def test_none_params_dropped(make):
    c, rec = make(json_resp({"items": []}))
    c.conversations.list()
    assert rec.requests[0].url.query == b""


def test_pagination_follows_cursor(make):
    c, rec = make(
        json_resp({"items": [{"id": "1"}, {"id": "2"}], "next_cursor": "c2"}),
        json_resp({"items": [{"id": "3"}], "next_cursor": None}),
    )
    assert [r.id for r in c.runs.list(status="completed", limit=2)] == ["1", "2", "3"]
    assert rec.requests[1].url.params["cursor"] == "c2" and rec.requests[1].url.params["status"] == "completed"


def test_stream_responses_and_failure(make):
    c, rec = make(sse_resp({"type": "response.output_text.delta", "delta": "he"},
                           {"type": "response.output_text.delta", "delta": "llo"},
                           {"type": "response.completed"}))
    evs = list(c.responses.stream("a", "hi"))
    assert [e.get("delta") for e in evs[:2]] == ["he", "llo"] and evs[-1].type == "response.completed"
    assert rec.requests[0].headers["accept"] == "text/event-stream"
    import json
    assert json.loads(rec.requests[0].content)["stream"] is True

    c, _ = make(sse_resp({"type": "response.failed", "message": "bad"}))
    with pytest.raises(HufStreamError, match="bad"):
        list(c.responses.stream("a", "hi"))


def test_stream_http_error(make):
    c, _ = make(err(403, "authorization_failed"))
    with pytest.raises(PermissionDeniedError):
        list(c.responses.stream("a", "hi"))


def test_stream_run_events_resume_header(make):
    c, rec = make(sse_resp({"id": "5", "type": "run.completed"}))
    ev = list(c.runs.stream_events("r1", after="4"))[0]
    assert ev.id == "5" and ev.type == "run.completed"
    assert rec.requests[0].headers["last-event-id"] == "4"


def test_path_ids_are_percent_encoded():
    seen = []

    def handler(request):
        seen.append(request.url.raw_path.decode())
        return httpx.Response(200, json={"data": {}})

    from huf_sdk import Huf
    c = Huf("https://x.test", api_key="k", transport=httpx.MockTransport(handler))
    try:
        c.runs.get("../me")
    except Exception:
        pass
    assert seen[0] == "/huf/api/v1/runs/..%2Fme"
