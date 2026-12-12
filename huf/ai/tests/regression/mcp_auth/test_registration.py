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


def test_dcr_secrets_not_persisted_in_readable_metadata_json(env):
    env.world()
    server = env.add_server()
    res.discover_mcp_server(server.name)
    assert "DCR-SECRET-xyz" not in server.oauth_metadata_json
    assert "RAT-xyz" not in server.oauth_metadata_json


def test_dcr_client_secret_lands_in_password_field(env):
    env.world()
    server = env.add_server()
    res.discover_mcp_server(server.name)
    assert server.get_password("oauth_client_secret") == "DCR-SECRET-xyz"


def test_dcr_payload_declares_application_type_web(env):
    env.world()
    resolve()
    assert env.net.requests_for("POST", REGISTER)[0].json.get("application_type") == "web"


def test_cimd_preferred_over_dcr_when_authorization_server_supports_it(env):
    w = env.world()
    w.asm["client_id_metadata_document_supported"] = True
    out = resolve()
    assert out["client_id"].startswith("https://huf.example.com/")
    assert not env.net.requests_for("POST", REGISTER)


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


def test_scope_defaults_to_prm_scopes_not_as_scopes(env):
    w = env.world(scopes=("a", "b"), as_scopes=("a", "b", "c", "d"))
    assert stored_scope(env, w) == {"a", "b"}


def test_scope_from_challenge_takes_precedence(env):
    w = env.world(scopes=("a", "b"), as_scopes=("a", "b", "c", "d"))
    env.net.route("GET", MCP_URL, status=401, headers={
        "WWW-Authenticate": 'Bearer resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource/mcp", scope=a'})
    assert stored_scope(env, w) == {"a"}


def test_offline_access_requested_when_as_supports_it(env):
    w = env.world(scopes=("a",), as_scopes=("a", "b", "offline_access"))
    assert "offline_access" in stored_scope(env, w) and "b" not in stored_scope(env, w)


def test_metadata_json_round_trips_discovery_documents(env):
    w = env.world()
    out = resolve()
    stored = json.loads(out["metadata_json"])
    assert stored["authorization_server_metadata"]["issuer"] == w.asm["issuer"]


def test_cimd_endpoint_serves_document_whose_client_id_is_its_own_url(env, monkeypatch):
    from types import SimpleNamespace

    from huf.ai.mcp_support import client_metadata

    env.frappe.local = SimpleNamespace(response={})
    monkeypatch.setattr(client_metadata, "frappe", env.frappe)
    w = env.world()
    w.asm["client_id_metadata_document_supported"] = True
    client_id = resolve()["client_id"]
    client_metadata.client_metadata_document()
    doc = env.frappe.local.response
    assert doc["client_id"] == client_id and doc["redirect_uris"] == [CALLBACK]
    assert doc["token_endpoint_auth_method"] == "none" and doc["response_types"] == ["code"]


def test_pre_registered_client_survives_issuer_change(env):
    env.world()
    server = env.add_server(oauth_client_id="mine", oauth_authorization_server="https://old-as.example.net",
                            oauth_client_registration_method="pre_registered")
    res.discover_mcp_server(server.name)
    assert server.oauth_client_id == "mine" and not env.net.requests_for("POST", REGISTER)


def test_issuer_change_clears_old_tokens_and_status(env):
    env.world()
    server = env.add_server(oauth_client_id="old-client", oauth_authorization_server="https://old-as.example.net",
                            oauth_client_registration_method="dynamic_registration", oauth_access_token="OLD-AT",
                            oauth_refresh_token="OLD-RT", oauth_status="Connected")
    res.discover_mcp_server(server.name)
    assert not server.oauth_access_token and not server.oauth_refresh_token
    assert server.oauth_status == "Not Connected"


def test_same_issuer_keeps_tokens(env):
    w = env.world()
    server = env.add_server(oauth_client_id="c", oauth_authorization_server=w.asm["issuer"],
                            oauth_client_registration_method="dynamic_registration", oauth_access_token="AT",
                            oauth_refresh_token="RT", oauth_status="Connected")
    res.discover_mcp_server(server.name)
    assert server.oauth_access_token == "AT" and server.oauth_refresh_token == "RT"
    assert server.oauth_status == "Connected"


def _cimd_env(env, monkeypatch, **conf):
    from types import SimpleNamespace

    from huf.ai.mcp_support import client_metadata

    env.frappe.local = SimpleNamespace(response={})
    monkeypatch.setattr(client_metadata, "frappe", env.frappe)
    env.conf.clear()
    env.conf.update(conf)
    return client_metadata


def test_cimd_endpoint_ignores_a_spoofed_host_header(env, monkeypatch):
    cm = _cimd_env(env, monkeypatch, host_name="https://huf.example.com")
    env.site_url = "https://evil.example.org"  # what get_url() would build from a spoofed Host header
    cm.client_metadata_document()
    doc = env.frappe.local.response
    assert doc["client_id"].startswith("https://huf.example.com/") and "evil" not in str(doc)


def test_cimd_endpoint_is_not_served_without_host_name(env, monkeypatch):
    cm = _cimd_env(env, monkeypatch)
    env.site_url = "https://evil.example.org"
    with pytest.raises(Exception):
        cm.client_metadata_document()
    assert env.frappe.local.response == {}


def test_cimd_not_used_when_host_name_unset(env):
    w = env.world()
    w.asm["client_id_metadata_document_supported"] = True
    env.conf.pop("host_name", None)
    assert not resolve()["client_id"].startswith("https://")
