"""401 re-authentication and 403 insufficient_scope handling in the MCP session executor."""

import asyncio
import urllib.parse
from types import SimpleNamespace

import pytest

from huf.ai import mcp_client, mcp_oauth
from huf.ai.tests.regression.mcp_auth._fakes import AS_URL, MCP_URL
from huf.ai.tests.regression.mcp_auth._flow import manual_server

TOKEN = f"{AS_URL}/token"


class HttpErr(Exception):
    def __init__(self, status, www=""):
        super().__init__(f"HTTP {status}")
        self.response = SimpleNamespace(status_code=status, headers={"WWW-Authenticate": www} if www else {})


@pytest.fixture
def run(env, monkeypatch):
    env.world()
    monkeypatch.setattr(mcp_client, "frappe", env.frappe)
    calls = []

    def runner(server, outcomes):
        script = list(outcomes)

        async def fake_session(srv, headers, operation):
            calls.append(dict(headers))
            outcome = script.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        monkeypatch.setattr(mcp_client, "_do_execute_mcp_session", fake_session)
        return asyncio.run(mcp_client.execute_with_mcp_session(server, lambda s: None))

    runner.calls = calls
    return runner


def connected(env, **kw):
    fields = dict(oauth_access_token="OLD-AT", oauth_refresh_token="OLD-RT", oauth_status="Connected",
                  oauth_token_expires_at=env.clock.replace(year=2030))
    fields.update(kw)
    return manual_server(env, **fields)


def test_bearer_token_is_sent_in_header_only(env, run):
    server = connected(env)
    assert run(server, ["ok"]) == "ok"
    assert run.calls[0]["Authorization"] == "Bearer OLD-AT" and "OLD-AT" not in server.server_url


def test_each_server_uses_its_own_token(env, run):
    a = connected(env, name="a")
    b = connected(env, name="b", oauth_access_token="B-AT")
    assert mcp_client._build_mcp_headers(a)["Authorization"] == "Bearer OLD-AT"
    assert mcp_client._build_mcp_headers(b)["Authorization"] == "Bearer B-AT"


def test_401_refreshes_once_and_retries_with_new_token(env, run):
    server = connected(env)
    assert run(server, [HttpErr(401), "ok"]) == "ok"
    assert [c["Authorization"] for c in run.calls] == ["Bearer OLD-AT", "Bearer AT1"]
    assert len(env.net.requests_for("POST", TOKEN)) == 1 and server.oauth_status == "Connected"


def test_401_after_refresh_is_not_retried_again(env, run):
    server = connected(env)
    with pytest.raises(Exception, match="OAuth token invalid or expired"):
        run(server, [HttpErr(401), HttpErr(401)])
    assert len(run.calls) == 2 and len(env.net.requests_for("POST", TOKEN)) == 1


def test_401_with_revoked_refresh_token_asks_user_to_reconnect(env, run):
    server = connected(env)
    env.net.route("POST", TOKEN, {"error": "invalid_grant"}, status=400)
    with pytest.raises(Exception, match="Reconnect"):
        run(server, [HttpErr(401), "never"])
    assert len(run.calls) == 1 and server.oauth_status == "Token Expired"


def test_401_without_any_token_says_to_connect_and_does_not_refresh(env, run):
    server = manual_server(env)
    with pytest.raises(Exception, match="(?i)connect|sign"):
        run(server, [HttpErr(401)])
    assert not env.net.requests_for("POST", TOKEN) and "Authorization" not in run.calls[0]


def test_401_on_non_oauth_server_never_refreshes(env, run):
    server = env.add_server(name="static", auth_type="bearer_token", auth_header_name="Authorization",
                            auth_header_value="static-token")
    with pytest.raises(Exception):
        run(server, [HttpErr(401)])
    assert len(run.calls) == 1 and not env.net.log


def test_403_insufficient_scope_does_not_trigger_blind_refresh_or_retry_loop(env, run):
    server = connected(env, oauth_scope="a")
    err = HttpErr(403, 'Bearer error="insufficient_scope", scope="b"')
    with pytest.raises(Exception):
        run(server, [err])
    assert len(run.calls) == 1 and not env.net.requests_for("POST", TOKEN)


def test_403_insufficient_scope_requests_reauthorization_with_union_of_scopes(env, run):
    server = connected(env, oauth_scope="a")
    err = HttpErr(403, 'Bearer error="insufficient_scope", scope="b c"')
    with pytest.raises(Exception):
        run(server, [err])
    assert set(server.oauth_scope.split()) == {"a", "b", "c"}
    assert server.oauth_status == "Reauthorization Required"
    with pytest.raises(Exception, match="(?i)reauthorization required"):
        run(server, [err])  # surfaced again, never retried in a loop
    assert len(run.calls) == 2 and not env.net.requests_for("POST", TOKEN)
    out = mcp_oauth.start_oauth_flow(server.name)
    assert set(dict(urllib.parse.parse_qsl(urllib.parse.urlparse(out["auth_url"]).query))["scope"].split()) == {"a", "b", "c"}
