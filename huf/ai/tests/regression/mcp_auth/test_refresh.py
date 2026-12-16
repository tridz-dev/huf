"""Token refresh: rotation, serialization lock, terminal vs transient failure, scheduler job."""

from datetime import timedelta

import pytest
import requests

from huf.ai import mcp_oauth
from huf.ai.tests.regression.mcp_auth._fakes import AS_URL, MCP_URL, FakeResponse, ValidationErr
from huf.ai.tests.regression.mcp_auth._flow import form, manual_server

TOKEN = f"{AS_URL}/token"


@pytest.fixture
def conn(env):
    w = env.world()
    server = manual_server(env, oauth_access_token="OLD-AT", oauth_refresh_token="OLD-RT", oauth_status="Connected",
                           oauth_token_expires_at=env.clock + timedelta(minutes=1))
    return env, w, server


def posts(env):
    return env.net.requests_for("POST", TOKEN)


def lock_key(server):
    return mcp_oauth._refresh_lock_key(server.name)


def test_refresh_success_rotates_tokens_and_releases_lock(conn):
    env, w, server = conn
    assert mcp_oauth.refresh_oauth_token(server.name) == "AT1"
    assert (server.oauth_access_token, server.oauth_refresh_token, server.oauth_status) == ("AT1", "RT1", "Connected")
    assert server.oauth_token_expires_at == env.clock + timedelta(seconds=3600)
    (req,) = posts(env)
    assert form(req) == {"grant_type": "refresh_token", "refresh_token": "OLD-RT", "client_id": "pre-client",
                    "resource": MCP_URL}
    assert env.cache.get(lock_key(server)) is None


def test_refresh_keeps_old_refresh_token_when_server_does_not_rotate(conn):
    env, w, server = conn
    w.token_body.pop("refresh_token")
    mcp_oauth.refresh_oauth_token(server.name)
    assert server.oauth_refresh_token == "OLD-RT" and server.oauth_access_token == "AT1"


def test_refresh_sends_client_secret_for_confidential_client(conn):
    env, w, server = conn
    server.oauth_client_secret = "S3CRET"
    mcp_oauth.refresh_oauth_token(server.name)
    assert form(posts(env)[0])["client_secret"] == "S3CRET"


@pytest.mark.parametrize("status, body", [
    (400, {"error": "invalid_grant", "error_description": "revoked"}),
    (401, {"error": "invalid_client"}),
    (200, {"error": "invalid_grant"}),
])
def test_terminal_refresh_failure_latches_token_expired(conn, status, body):
    env, w, server = conn
    env.net.route("POST", TOKEN, body, status=status)
    with pytest.raises(Exception):
        mcp_oauth.refresh_oauth_token(server.name)
    assert server.oauth_status == "Token Expired" and server.oauth_access_token == "OLD-AT"
    assert env.cache.get(lock_key(server)) is None


def test_missing_refresh_token_expires_without_network(conn):
    env, w, server = conn
    server.oauth_refresh_token = ""
    with pytest.raises(ValueError, match="No refresh token"):
        mcp_oauth.refresh_oauth_token(server.name)
    assert server.oauth_status == "Token Expired" and not env.net.log


def test_refresh_requires_an_access_token_from_the_token_endpoint(conn):
    env, w, server = conn
    w.token_body.pop("access_token")
    with pytest.raises(ValidationErr, match="Password not found.*oauth_access_token"):
        mcp_oauth.refresh_oauth_token(server.name)
    assert server.oauth_status == "Token Expired"


def test_waiter_reuses_token_refreshed_by_lock_holder(conn, monkeypatch):
    env, w, server = conn
    env.cache.set(lock_key(server), "other-worker", ex=60)

    def other_worker_finishes(_seconds):
        server.oauth_access_token = "NEW-AT"
        env.cache.delete(lock_key(server))

    monkeypatch.setattr(mcp_oauth.time, "sleep", other_worker_finishes)
    assert mcp_oauth.refresh_oauth_token(server.name) == "NEW-AT"
    assert not posts(env)


def test_lock_wait_timeout_raises_and_leaves_foreign_lock_alone(conn, monkeypatch):
    env, w, server = conn
    env.cache.set(lock_key(server), "other-worker", ex=60)
    monkeypatch.setattr(mcp_oauth, "_REFRESH_LOCK_WAIT_SECONDS", 0)
    with pytest.raises(ValueError, match="Timed out"):
        mcp_oauth.refresh_oauth_token(server.name)
    assert env.cache.get(lock_key(server)) == "other-worker" and not posts(env)


def test_expired_lock_taken_over_by_another_caller_is_not_deleted(conn):
    env, w, server = conn

    def handler(req):
        env.cache.store[lock_key(server)] = ("someone-else", None)  # our lock expired, another caller took it
        return FakeResponse(200, w.token_body)

    env.net.route("POST", TOKEN, handler)
    mcp_oauth.refresh_oauth_token(server.name)
    assert env.cache.get(lock_key(server)) == "someone-else"


@pytest.mark.parametrize("delta_min, expiring", [(4, True), (6, False)])
def test_expiry_buffer_is_five_minutes(conn, delta_min, expiring):
    env, w, server = conn
    server.oauth_token_expires_at = env.clock + timedelta(minutes=delta_min)
    assert mcp_oauth._is_token_expiring_soon(server) is expiring
    server.oauth_token_expires_at = None
    assert mcp_oauth._is_token_expiring_soon(server) is False


def test_valid_token_is_returned_without_network_when_not_expiring(conn):
    env, w, server = conn
    server.oauth_token_expires_at = env.clock + timedelta(hours=1)
    assert mcp_oauth.get_valid_access_token(server.name) == "OLD-AT" and not env.net.log


def test_expiring_token_is_refreshed_proactively(conn):
    env, w, server = conn
    assert mcp_oauth.get_valid_access_token(server.name) == "AT1" and len(posts(env)) == 1


def test_not_connected_server_raises_with_connect_hint(env):
    server = manual_server(env)
    with pytest.raises(ValueError, match="Connect"):
        mcp_oauth.get_valid_access_token(server.name)


def test_auto_refresh_job_selects_only_connected_expiring_servers_and_survives_failures(env):
    w = env.world()
    soon = env.clock + timedelta(minutes=30)
    a = manual_server(env, name="a", oauth_access_token="x", oauth_refresh_token="r", oauth_status="Connected", oauth_token_expires_at=soon)
    b = manual_server(env, name="b", oauth_access_token="x", oauth_refresh_token="r", oauth_status="Connected", oauth_token_expires_at=soon)
    far = manual_server(env, name="far", oauth_access_token="x", oauth_refresh_token="r", oauth_status="Connected",
                        oauth_token_expires_at=env.clock + timedelta(hours=5))
    dead = manual_server(env, name="dead", oauth_access_token="x", oauth_refresh_token="r", oauth_status="Token Expired",
                         oauth_token_expires_at=soon)
    calls = []

    def flaky(req):
        calls.append(req)
        return FakeResponse(400, {"error": "invalid_grant"}) if len(calls) == 1 else FakeResponse(200, w.token_body)

    env.net.route("POST", TOKEN, flaky)
    mcp_oauth.auto_refresh_oauth_tokens()
    assert len(calls) == 2 and far.oauth_access_token == "x" and dead.oauth_access_token == "x"
    assert {a.oauth_access_token, b.oauth_access_token} == {"x", "AT1"}
    assert any(t == "MCP OAuth Auto Refresh" for t, _ in env.errors)


@pytest.mark.parametrize("failure", [
    requests.ConnectionError("down"), requests.Timeout("slow"), (503, {"error": "temporarily_unavailable"}),
    (500, {"error": "server_error"}), (502, {}), (429, {"error": "slow_down"}),
])
def test_transient_refresh_failure_keeps_status_connected(conn, failure):
    env, w, server = conn
    if isinstance(failure, tuple):
        env.net.route("POST", TOKEN, failure[1], status=failure[0])
    else:
        env.net.route("POST", TOKEN, failure)
    with pytest.raises(Exception):
        mcp_oauth.refresh_oauth_token(server.name)
    assert server.oauth_status == "Connected" and server.oauth_refresh_token == "OLD-RT"


def test_invalid_grant_after_transient_failure_expires_token(conn):
    env, w, server = conn
    env.net.route("POST", TOKEN, {"error": "temporarily_unavailable"}, status=503)
    with pytest.raises(Exception):
        mcp_oauth.refresh_oauth_token(server.name)
    assert server.oauth_status == "Connected"
    env.net.route("POST", TOKEN, {"error": "invalid_grant"}, status=400)
    with pytest.raises(Exception):
        mcp_oauth.refresh_oauth_token(server.name)
    assert server.oauth_status == "Token Expired"


def test_refresh_request_includes_canonical_resource(conn):
    env, w, server = conn
    mcp_oauth.refresh_oauth_token(server.name)
    assert form(posts(env)[0]).get("resource") == MCP_URL
