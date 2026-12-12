"""Authorization callback: state/CSRF, owner check, code exchange, error paths, RFC 9207 iss."""

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
import requests

from huf.ai import mcp_oauth
from huf.ai.tests.regression.mcp_auth._fakes import AS_URL, CALLBACK, MCP_URL, PermissionErr
from huf.ai.tests.regression.mcp_auth._flow import callback, form, manual_server, start, with_metadata
from huf.www import mcp_oauth_callback as www

TOKEN = f"{AS_URL}/token"


def token_posts(env):
    return env.net.requests_for("POST", TOKEN)


@pytest.fixture
def ready(env):
    w = env.world()
    server = manual_server(env)
    return env, w, server


def run_www(env, **query):
    env.mp.setattr(www, "frappe", env.frappe)
    env.frappe.form_dict = query
    ctx = SimpleNamespace()
    www.get_context(ctx)
    return ctx


def test_success_saves_tokens_marks_connected_and_commits(ready):
    env, w, server = ready
    _, state, _ = start(env, server)
    assert callback(server, state) == {"success": True}
    assert (server.oauth_access_token, server.oauth_refresh_token, server.oauth_status) == ("AT1", "RT1", "Connected")
    assert server.oauth_token_expires_at == env.clock + timedelta(seconds=3600)
    assert env.commits == 1 and server.saves == 1


def test_code_exchange_sends_verifier_redirect_uri_and_client_id(ready):
    env, w, server = ready
    _, state, blob = start(env, server)
    callback(server, state, code="THE-CODE")
    (req,) = token_posts(env)
    assert form(req) == {"grant_type": "authorization_code", "code": "THE-CODE", "redirect_uri": CALLBACK,
                         "client_id": "pre-client", "code_verifier": blob["code_verifier"]}


def test_confidential_client_secret_is_sent_in_body_only_when_configured(ready):
    env, w, server = ready
    server.oauth_client_secret = "S3CRET"
    _, state, _ = start(env, server)
    callback(server, state)
    assert form(token_posts(env)[0])["client_secret"] == "S3CRET"


def test_state_replay_is_rejected_and_exchanges_once(ready):
    env, w, server = ready
    _, state, _ = start(env, server)
    assert callback(server, state) == {"success": True}
    assert "expired or invalid" in callback(server, state)["error"]
    assert len(token_posts(env)) == 1


def test_unknown_state_rejected_without_network(ready):
    env, w, server = ready
    assert "expired or invalid" in callback(server, "forged-state")["error"]
    assert not env.net.log


def test_state_expires_after_ten_minutes(ready):
    env, w, server = ready
    _, state, _ = start(env, server)
    env.cache.advance(601)
    assert "expired or invalid" in callback(server, state)["error"]
    assert not token_posts(env) and server.oauth_status == "Not Connected"


def test_state_for_another_server_is_rejected(ready):
    env, w, server = ready
    other = env.add_server(name="other", oauth_client_id="x")
    _, state, _ = start(env, server)
    assert "state mismatch" in callback(other, state)["error"]
    assert not token_posts(env) and other.oauth_access_token == ""


def test_callback_owner_check_rejects_a_different_user(ready):
    env, w, server = ready
    _, state, _ = start(env, server)
    env.session.user = "mallory@example.com"
    assert "user mismatch" in callback(server, state)["error"]
    assert not token_posts(env) and server.oauth_access_token == ""


def test_guest_cannot_complete_a_flow(ready):
    env, w, server = ready
    _, state, _ = start(env, server)
    env.session.user = "Guest"
    assert "error" in callback(server, state) and not token_posts(env)


def test_callback_on_a_different_site_is_rejected(ready):
    env, w, server = ready
    _, state, _ = start(env, server)
    env.local.site = "other.example.net"
    assert "site mismatch" in callback(server, state)["error"]
    assert not token_posts(env)


def test_user_without_write_permission_cannot_store_tokens(ready):
    env, w, server = ready
    _, state, _ = start(env, server)
    env.allow_write = False
    assert "Not permitted" in callback(server, state)["error"]
    assert server.oauth_access_token == "" and env.commits == 0


@pytest.mark.parametrize("status, body", [
    (400, {"error": "invalid_grant", "error_description": "code reused"}),
    (500, {"error": "server_error"}),
    (200, {"error": "invalid_request", "error_description": "bad"}),
    (200, {"token_type": "Bearer"}),
])
def test_token_endpoint_failures_surface_as_error_and_store_nothing(ready, status, body):
    env, w, server = ready
    env.net.route("POST", TOKEN, body, status=status)
    _, state, _ = start(env, server)
    assert "error" in callback(server, state)
    assert server.oauth_access_token == "" and server.oauth_status == "Not Connected" and env.commits == 0


def test_token_endpoint_network_error_is_returned_not_raised(ready):
    env, w, server = ready
    env.net.route("POST", TOKEN, requests.ConnectionError("down"))
    _, state, _ = start(env, server)
    assert "error" in callback(server, state) and server.oauth_status == "Not Connected"


def test_www_page_success_and_failure_states(ready):
    env, w, server = ready
    _, state, _ = start(env, server)
    ctx = run_www(env, code="C", state=state)
    assert ctx.success is True and ctx.server_name == server.name
    replay = run_www(env, code="C", state=state)
    assert replay.success is False and replay.error_message


@pytest.mark.parametrize("query, text", [
    ({"error": "access_denied", "error_description": "no"}, "access_denied: no"),
    ({"error": "access_denied"}, "access_denied"),
    ({"state": "s"}, "Missing code or state"),
    ({"code": "c"}, "Missing code or state"),
    ({"code": "c", "state": "forged"}, "expired or invalid"),
])
def test_www_page_rejects_bad_callbacks_without_network(ready, query, text):
    env, w, server = ready
    ctx = run_www(env, **query)
    assert ctx.success is False and text in ctx.error_message and not env.net.log


def test_matching_iss_is_accepted(ready):
    env, w, server = ready
    with_metadata(server, w)
    _, state, _ = start(env, server)
    assert run_www(env, code="C", state=state, iss=AS_URL).success is True


@pytest.mark.xfail(strict=True, reason="BUG R3#F3/M1#1 (RFC 8707 s2.2, MCP 2025-11-25): resource is missing from the "
                   "authorization-code token request")
def test_token_request_includes_canonical_resource(ready):
    env, w, server = ready
    _, state, _ = start(env, server)
    callback(server, state)
    assert form(token_posts(env)[0]).get("resource") == MCP_URL


@pytest.mark.xfail(strict=True, reason="BUG R3#F2/M1#3 (RFC 9207, MCP 2026-07-28 SEP-2468): callback ignores `iss`, "
                   "so an authorization response from another issuer is redeemed (mix-up)")
def test_callback_with_wrong_iss_is_rejected_before_token_call(ready):
    env, w, server = ready
    with_metadata(server, w)
    _, state, _ = start(env, server)
    ctx = run_www(env, code="C", state=state, iss="https://evil.example.org")
    assert ctx.success is False and not token_posts(env)


@pytest.mark.xfail(strict=True, reason="BUG R3#F2/M1#3 (RFC 9207 s2.4): when the AS advertises "
                   "authorization_response_iss_parameter_supported a response without iss must be rejected")
def test_callback_missing_iss_rejected_when_as_advertises_support(ready):
    env, w, server = ready
    w.asm["authorization_response_iss_parameter_supported"] = True
    with_metadata(server, w)
    _, state, _ = start(env, server)
    ctx = run_www(env, code="C", state=state)
    assert ctx.success is False and not token_posts(env)


@pytest.mark.xfail(strict=True, reason="BUG R3#F4: callback re-reads token_endpoint instead of using the one pinned at "
                   "start, so editing it mid-flow redirects the code and verifier")
def test_exchange_uses_token_endpoint_pinned_at_start(ready):
    env, w, server = ready
    _, state, _ = start(env, server)
    server.oauth_token_endpoint = f"{AS_URL}/token-v2"
    env.net.route("POST", f"{AS_URL}/token-v2", w.token_body)
    callback(server, state)
    assert token_posts(env) and not env.net.requests_for("POST", f"{AS_URL}/token-v2")


@pytest.mark.xfail(strict=True, reason="BUG R3#F4 (RFC 6749 s4.1.3): redirect_uri is recomputed at callback and can "
                   "differ from the one sent on the authorize request")
def test_exchange_redirect_uri_equals_authorize_redirect_uri(ready):
    env, w, server = ready
    params, state, _ = start(env, server)
    env.site_url = "https://other.example.net"
    callback(server, state)
    assert form(token_posts(env)[0])["redirect_uri"] == params["redirect_uri"]


@pytest.mark.xfail(strict=True, reason="BUG R3#F5: failed token response body (may carry codes/tokens) is written to the "
                   "Error Log and returned to the browser")
def test_failed_token_body_is_not_logged_or_reflected(ready):
    env, w, server = ready
    env.net.route("POST", TOKEN, status=400, text='{"error":"x","refresh_token":"RT-LEAK"}', body={"error": "x"})
    _, state, _ = start(env, server)
    out = callback(server, state)
    assert "RT-LEAK" not in out["error"] and all("RT-LEAK" not in (m or "") for _, m in env.errors)


@pytest.mark.xfail(strict=True, reason="BUG R3#F5: get_oauth_status has no permission check; any logged-in user can read "
                   "any server's status")
def test_get_oauth_status_requires_read_permission(ready):
    env, w, server = ready
    env.allow_write = False
    try:
        out = mcp_oauth.get_oauth_status(server.name)
    except PermissionErr:
        return
    assert "status" not in out


@pytest.mark.xfail(strict=True, reason="BUG R3#F9: state is not consumed when the provider redirects back with error=")
def test_error_callback_consumes_the_state(ready):
    env, w, server = ready
    _, state, _ = start(env, server)
    run_www(env, error="access_denied", state=state)
    assert env.cache.get_value(f"mcp_oauth_state:{state}") is None
