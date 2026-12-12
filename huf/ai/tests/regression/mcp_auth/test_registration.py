"""Client registration: pre-registered, Dynamic Client Registration (RFC 7591), CIMD, scope selection."""

import json

import pytest

from huf.ai import mcp_connection_resolver as res
from huf.ai.tests.regression.mcp_auth._fakes import AS_URL, CALLBACK, MCP_URL

REGISTER = f"{AS_URL}/register"


def resolve(client_id=None):
    return res.resolve_mcp_connection(MCP_URL, CALLBACK, client_id=client_id)


def test_dcr_registers_with_public_pkce_client_payload(env):
    env.world()
    out = resolve()
    assert out["client_registration_method"] == "dynamic_registration" and out["client_id"] == "dcr-client"
    (req,) = env.net.requests_for("POST", REGISTER)
    body = req.json
    assert body["redirect_uris"] == [CALLBACK]
    assert body["token_endpoint_auth_method"] == "none"
    assert "authorization_code" in body["grant_types"] and body["response_types"] == ["code"]


def test_pre_registered_client_id_skips_dcr(env):
    env.world()
    out = resolve(client_id="  my-app  ")
    assert out["client_id"] == "my-app" and out["client_registration_method"] == "pre_registered"
    assert not env.net.requests_for("POST", REGISTER)


def test_pre_registered_client_needs_no_registration_endpoint(env):
    w = env.world()
    del w.asm["registration_endpoint"]
    assert resolve(client_id="my-app")["discovery_status"] == "Ready"


def test_no_client_id_and_no_registration_endpoint_fails_with_guidance(env):
    w = env.world()
    del w.asm["registration_endpoint"]
    out = resolve()
    assert out["discovery_status"] == "Failed" and "Client ID" in out["discovery_error"]


def test_dcr_server_error_surfaces_as_failure_and_is_logged(env):
    env.world()
    env.net.route("POST", REGISTER, {"error": "server_error"}, status=500)
    out = resolve()
    assert out["discovery_status"] == "Failed"
    assert any(t == "MCP DCR" for t, _ in env.errors)


def test_dcr_response_without_client_id_is_rejected(env):
    w = env.world()
    w.dcr_response.pop("client_id")
    assert resolve()["discovery_status"] == "Failed"


def test_dcr_to_private_registration_endpoint_is_refused(env):
    w = env.world()
    w.asm["registration_endpoint"] = "http://127.0.0.1:9000/register"
    env.net.route("POST", "http://127.0.0.1:9000/register", w.dcr_response, status=201)
    out = resolve()
    assert out["discovery_status"] == "Failed"
    assert not env.net.requests_for("POST", "http://127.0.0.1")


def test_discover_persists_endpoints_and_keeps_admin_overrides(env):
    env.world()
    server = env.add_server(oauth_token_endpoint="https://auth.example.com/custom-token")
    out = res.discover_mcp_server(server.name)
    assert out["success"] is True
    assert server.oauth_token_endpoint == "https://auth.example.com/custom-token"
    assert server.oauth_authorization_endpoint == f"{AS_URL}/authorize"
    assert server.oauth_client_id == "dcr-client" and server.auth_type == "oauth"


def test_discover_requires_write_permission(env):
    env.world()
    server = env.add_server()
    env.allow_write = False
    with pytest.raises(Exception):
        res.discover_mcp_server(server.name)
    assert not env.net.log


def test_failed_discovery_is_recorded_on_the_server(env):
    w = env.world()
    w.prm["authorization_servers"] = []
    server = env.add_server()
    res.discover_mcp_server(server.name)
    assert server.oauth_discovery_status == "Failed" and server.oauth_discovery_error


@pytest.mark.xfail(strict=True, reason="BUG R3#F5: full DCR response (client_secret, registration_access_token) is stored "
                   "in the readable oauth_metadata_json Code field")
def test_dcr_secrets_not_persisted_in_readable_metadata_json(env):
    env.world()
    server = env.add_server()
    res.discover_mcp_server(server.name)
    assert "DCR-SECRET-xyz" not in server.oauth_metadata_json
    assert "RAT-xyz" not in server.oauth_metadata_json


@pytest.mark.xfail(strict=True, reason="BUG R3#F5: DCR client_secret is dropped instead of moved to the encrypted "
                   "oauth_client_secret Password field")
def test_dcr_client_secret_lands_in_password_field(env):
    env.world()
    server = env.add_server()
    res.discover_mcp_server(server.name)
    assert server.get_password("oauth_client_secret") == "DCR-SECRET-xyz"


@pytest.mark.xfail(strict=True, reason="BUG M1#14 (SEP-837 / OIDC Registration): DCR payload omits application_type=web")
def test_dcr_payload_declares_application_type_web(env):
    env.world()
    resolve()
    assert env.net.requests_for("POST", REGISTER)[0].json.get("application_type") == "web"


@pytest.mark.xfail(strict=True, reason="BUG M1#11/#12 (MCP 2025-11-25 Client ID Metadata Documents): AS advertising "
                   "client_id_metadata_document_supported should yield a URL client_id and no DCR call")
def test_cimd_preferred_over_dcr_when_authorization_server_supports_it(env):
    w = env.world()
    w.asm["client_id_metadata_document_supported"] = True
    out = resolve()
    assert out["client_id"].startswith("https://huf.example.com/")
    assert not env.net.requests_for("POST", REGISTER)


@pytest.mark.xfail(strict=True, reason="BUG M1#13 (SEP-2352): credentials are not bound to an issuer; when the PRM moves "
                   "to a new authorization server the old client_id is reused instead of re-registering")
def test_changing_authorization_server_triggers_re_registration(env):
    w = env.world()
    server = env.add_server(oauth_client_id="old-client", oauth_authorization_server="https://old-as.example.net",
                            oauth_client_registration_method="dynamic_registration")
    res.discover_mcp_server(server.name)
    assert env.net.requests_for("POST", REGISTER)
    assert server.oauth_client_id == w.dcr_response["client_id"]


def stored_scope(env, w):
    server = env.add_server()
    res.discover_mcp_server(server.name)
    return set(server.oauth_scope.split())


@pytest.mark.xfail(strict=True, reason="BUG M1#9 (MCP 2025-11-25 scope selection): without a challenge scope the client "
                   "should request PRM scopes_supported, not the AS's full list")
def test_scope_defaults_to_prm_scopes_not_as_scopes(env):
    w = env.world(scopes=("a", "b"), as_scopes=("a", "b", "c", "d"))
    assert stored_scope(env, w) == {"a", "b"}


@pytest.mark.xfail(strict=True, reason="BUG M1#9 (MCP 2025-11-25 scope selection): scope from the WWW-Authenticate "
                   "challenge must take precedence over PRM/AS scopes")
def test_scope_from_challenge_takes_precedence(env):
    w = env.world(scopes=("a", "b"), as_scopes=("a", "b", "c", "d"))
    env.net.route("GET", MCP_URL, status=401, headers={
        "WWW-Authenticate": 'Bearer resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource/mcp", scope=a'})
    assert stored_scope(env, w) == {"a"}


@pytest.mark.xfail(strict=True, reason="BUG M1#15 (SEP-2207): offline_access is not added when the AS supports it, so "
                   "OIDC-style servers may never issue a refresh token")
def test_offline_access_requested_when_as_supports_it(env):
    w = env.world(scopes=("a",), as_scopes=("a", "b", "offline_access"))
    assert "offline_access" in stored_scope(env, w) and "b" not in stored_scope(env, w)


def test_metadata_json_round_trips_discovery_documents(env):
    w = env.world()
    out = resolve()
    stored = json.loads(out["metadata_json"])
    assert stored["authorization_server_metadata"]["issuer"] == w.asm["issuer"]
