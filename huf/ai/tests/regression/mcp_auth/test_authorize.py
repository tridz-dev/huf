"""Authorization request: PKCE S256, state, resource indicator, redirect URI, extra params."""

import base64
import hashlib
import json
import re
import urllib.parse

import pytest

from huf.ai import mcp_oauth
from huf.ai.tests.regression.mcp_auth._fakes import AS_URL, CALLBACK, MCP_URL, PermissionErr
from huf.ai.tests.regression.mcp_auth._flow import manual_server, start, with_metadata


def only_blob(env):
    (value, _exp), = env.cache.store.values()
    return json.loads(value)


def test_authorize_url_carries_pkce_s256_that_matches_the_stored_verifier(env):
    server = manual_server(env)
    params, state, blob = start(env, server)
    assert params["response_type"] == "code" and params["client_id"] == "pre-client"
    assert params["code_challenge_method"] == "S256"
    digest = hashlib.sha256(blob["code_verifier"].encode()).digest()
    assert params["code_challenge"] == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert re.fullmatch(r"[A-Za-z0-9_\-]{43,128}", blob["code_verifier"])


def test_verifier_never_leaves_the_server(env):
    server = manual_server(env)
    out = mcp_oauth.start_oauth_flow(server.name)
    assert only_blob(env)["code_verifier"] not in out["auth_url"]


def test_state_is_unguessable_unique_bound_and_expires_in_ten_minutes(env):
    server = manual_server(env)
    p1, s1, b1 = start(env, server)
    p2, s2, b2 = start(env, server)
    assert s1 != s2 and len(s1) >= 43 and b1["code_verifier"] != b2["code_verifier"]
    assert (b1["server_name"], b1["user"], b1["site"]) == (server.name, "alice@example.com", "huf.example.com")
    assert env.cache.ttls[f"mcp_oauth_state:{s1}"] == 600
    env.cache.advance(601)
    assert env.cache.get_value(f"mcp_oauth_state:{s1}") is None


def test_authorize_request_targets_configured_endpoint_with_redirect_scope_and_resource(env):
    server = manual_server(env)
    out = mcp_oauth.start_oauth_flow(server.name)
    assert out["auth_url"].startswith(f"{AS_URL}/authorize?")
    params = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(out["auth_url"]).query))
    assert params["redirect_uri"] == CALLBACK and params["scope"] == "a" and params["resource"] == MCP_URL


def test_no_scope_parameter_when_none_configured(env):
    server = manual_server(env, oauth_scope="")
    params, _, _ = start(env, server)
    assert "scope" not in params


def test_start_requires_write_permission_and_stores_nothing(env):
    server = manual_server(env)
    env.allow_write = False
    with pytest.raises(PermissionErr):
        mcp_oauth.start_oauth_flow(server.name)
    assert not env.cache.store


@pytest.mark.parametrize("missing", ["oauth_client_id", "oauth_authorization_endpoint", "oauth_token_endpoint"])
def test_missing_oauth_config_returns_error_and_stores_no_state(env, missing):
    server = manual_server(env, **{missing: ""})
    out = mcp_oauth.start_oauth_flow(server.name)
    assert "Missing OAuth configuration" in out["error"] and not env.cache.store


def test_extra_authorize_params_are_added(env):
    server = manual_server(env, oauth_extra_authorize_params=json.dumps({"prompt": "consent", "access_type": "offline"}))
    params, _, _ = start(env, server)
    assert params["prompt"] == "consent" and params["access_type"] == "offline"


@pytest.mark.parametrize("raw", ["{not json", "[1, 2]", '"str"', "null"])
def test_malformed_extra_authorize_params_are_ignored(env, raw):
    server = manual_server(env, oauth_extra_authorize_params=raw)
    params, _, _ = start(env, server)
    assert params["code_challenge_method"] == "S256"


EXPECTED = {
    "state": lambda p, b, env: f"mcp_oauth_state:{p['state']}" in env.cache.store,
    "code_challenge": lambda p, b, env: p["code_challenge"] == mcp_oauth._derive_code_challenge(b["code_verifier"]),
    "code_challenge_method": lambda p, b, env: p["code_challenge_method"] == "S256",
    "redirect_uri": lambda p, b, env: p["redirect_uri"] == CALLBACK,
    "resource": lambda p, b, env: p["resource"] == MCP_URL,
    "client_id": lambda p, b, env: p["client_id"] == "pre-client",
}


@pytest.mark.xfail(strict=True, reason="BUG R3#F4: extra_authorize_params is merged last and can override state, "
                   "code_challenge, redirect_uri, resource and client_id (RFC 7636 s4.3 / RFC 6749 s10.12)")
@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_extra_authorize_params_cannot_override_protocol_parameters(env, key):
    server = manual_server(env, oauth_extra_authorize_params=json.dumps({key: "attacker"}))
    out = mcp_oauth.start_oauth_flow(server.name)
    params = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(out["auth_url"]).query))
    assert params[key] != "attacker"
    blob = only_blob(env) if f"mcp_oauth_state:{params['state']}" in env.cache.store else None
    assert blob is not None and EXPECTED[key](params, blob, env)


@pytest.mark.xfail(strict=True, reason="BUG M1#2 (MCP 2025-11-25 canonical server URI): resource sent to the AS is not "
                   "canonicalised (scheme/host lowercase, no trailing slash)")
def test_resource_parameter_is_canonical_server_uri(env):
    server = manual_server(env, server_url="https://MCP.Example.com/mcp/")
    params, _, _ = start(env, server)
    assert params["resource"] == "https://mcp.example.com/mcp"


@pytest.mark.xfail(strict=True, reason="BUG M1#8 (MCP 2025-11-25 authorization code protection): pre-configured servers "
                   "skip discovery so a server whose AS lacks S256 is still used")
def test_start_refuses_authorization_server_without_s256(env):
    w = env.world()
    w.asm["code_challenge_methods_supported"] = ["plain"]
    server = with_metadata(manual_server(env), w)
    assert "error" in mcp_oauth.start_oauth_flow(server.name)


@pytest.mark.xfail(strict=True, reason="BUG M1#19 (MCP 2025-11-25 communication security): http authorization_endpoint "
                   "is used for the authorize redirect")
def test_http_authorization_endpoint_is_refused_at_start(env):
    server = manual_server(env, oauth_authorization_endpoint="http://auth.example.com/authorize")
    assert "error" in mcp_oauth.start_oauth_flow(server.name)


def test_loopback_http_redirect_uri_is_allowed(env):
    server = manual_server(env, oauth_redirect_uri="http://localhost:8000/mcp-oauth-callback")
    params, _, _ = start(env, server)
    assert params["redirect_uri"] == "http://localhost:8000/mcp-oauth-callback"


@pytest.mark.xfail(strict=True, reason="BUG M1#19/R3#F8 (OAuth 2.1 redirect URI rules): site URL over plain http yields "
                   "an http redirect_uri that is neither refused nor upgraded")
def test_plain_http_site_redirect_uri_is_refused(env):
    env.site_url = "http://huf.example.com"
    server = manual_server(env)
    out = mcp_oauth.start_oauth_flow(server.name)
    assert "error" in out or out["auth_url"].count("redirect_uri=https") == 1


@pytest.mark.xfail(strict=True, reason="BUG R3#F8: _get_redirect_uri strips the port, breaking sites served on a "
                   "non-default port (redirect_uri_mismatch)")
def test_redirect_uri_keeps_non_default_port(env):
    env.site_url = "https://huf.example.com:8443"
    server = manual_server(env)
    params, _, _ = start(env, server)
    assert params["redirect_uri"] == "https://huf.example.com:8443/mcp-oauth-callback"


@pytest.mark.xfail(strict=True, reason="BUG R3#F8: custom oauth_redirect_uri is unvalidated (non-https, wrong path)")
@pytest.mark.parametrize("uri", ["http://evil.example.org/mcp-oauth-callback", "https://evil.example.org/other"])
def test_custom_redirect_uri_is_validated(env, uri):
    server = manual_server(env, oauth_redirect_uri=uri)
    assert "error" in mcp_oauth.start_oauth_flow(server.name)


def test_resolve_and_start_with_manual_config_skips_discovery(env):
    env.world()
    server = manual_server(env)
    out = mcp_oauth.resolve_and_start_oauth_flow(server.name)
    assert "auth_url" in out and not env.net.requests_for("GET", MCP_URL)


def test_resolve_and_start_discovers_registers_then_builds_pkce_url(env):
    env.world()
    server = env.add_server()
    out = mcp_oauth.resolve_and_start_oauth_flow(server.name)
    params = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(out["auth_url"]).query))
    assert params["client_id"] == "dcr-client" and params["code_challenge_method"] == "S256"
    assert env.net.requests_for("POST", f"{AS_URL}/register")


def test_resolve_and_start_reports_discovery_failure(env):
    w = env.world()
    w.prm["authorization_servers"] = []
    server = env.add_server()
    out = mcp_oauth.resolve_and_start_oauth_flow(server.name)
    assert "error" in out and not env.cache.store
