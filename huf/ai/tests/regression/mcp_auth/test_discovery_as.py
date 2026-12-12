"""Authorization Server metadata discovery and capability checks (RFC 8414, OIDC Discovery, PKCE)."""

import pytest

from huf.ai import mcp_connection_resolver as res
from huf.ai.tests.regression.mcp_auth._fakes import AS_URL, CALLBACK, MCP_URL

OAUTH = ".well-known/oauth-authorization-server"
OIDC = ".well-known/openid-configuration"


def resolve():
    return res.resolve_mcp_connection(MCP_URL, CALLBACK)


def path_world(env, issuer="https://auth.example.com/t1"):
    w = env.world()
    w.prm["authorization_servers"] = [issuer]
    env.net.routes.pop(("GET", f"{AS_URL}/{OAUTH}"))
    w.asm.update(issuer=issuer, authorization_endpoint=issuer + "/authorize", token_endpoint=issuer + "/token",
                 registration_endpoint=issuer + "/register")
    env.net.route("POST", issuer + "/register", w.dcr_response, status=201)
    return w


def as_urls(env):
    return [u for u in env.net.urls() if "auth.example.com" in u]


def test_root_issuer_uses_oauth_metadata_first(env):
    env.world()
    out = resolve()
    assert out["discovery_status"] == "Ready"
    assert as_urls(env) == [f"{AS_URL}/{OAUTH}"]


def test_root_issuer_falls_back_to_openid_configuration(env):
    w = env.world()
    env.net.routes.pop(("GET", f"{AS_URL}/{OAUTH}"))
    env.net.route("GET", f"{AS_URL}/{OIDC}", w.asm)
    assert resolve()["discovery_status"] == "Ready"
    urls = as_urls(env)
    assert urls[0] == f"{AS_URL}/{OAUTH}" and urls[-1] == f"{AS_URL}/{OIDC}"


def test_path_issuer_found_via_oauth_path_insert(env):
    w = path_world(env)
    env.net.route("GET", f"{AS_URL}/{OAUTH}/t1", w.asm)
    out = resolve()
    assert out["authorization_endpoint"].endswith("/t1/authorize")
    assert as_urls(env) == [f"{AS_URL}/{OAUTH}/t1"]


def test_path_issuer_found_via_oidc_path_insert(env):
    w = path_world(env)
    env.net.route("GET", f"{AS_URL}/{OIDC}/t1", w.asm)
    assert resolve()["discovery_status"] == "Ready"


def test_metadata_without_endpoints_is_skipped_and_discovery_fails(env):
    w = env.world()
    del w.asm["token_endpoint"]
    out = resolve()
    assert out["discovery_status"] == "Failed" and "Authorization Server Metadata" in out["discovery_error"]


def test_second_advertised_authorization_server_is_tried_when_first_is_dead(env):
    w = env.world()
    w.prm["authorization_servers"] = ["https://other.example.net", AS_URL]
    assert resolve()["authorization_server"] == AS_URL


@pytest.mark.parametrize("field, value, text", [
    ("code_challenge_methods_supported", ["plain"], "PKCE S256"),
    ("code_challenge_methods_supported", [], "PKCE S256"),
    ("grant_types_supported", ["client_credentials"], "authorization_code"),
    ("response_types_supported", ["token"], "response_type=code"),
])
def test_capability_requirements_enforced(env, field, value, text):
    w = env.world()
    w.asm[field] = value
    out = resolve()
    assert out["discovery_status"] == "Failed" and text in out["discovery_error"]


def test_metadata_missing_pkce_support_key_is_refused(env):
    w = env.world()
    del w.asm["code_challenge_methods_supported"]
    assert resolve()["discovery_status"] == "Failed"


def test_path_issuer_found_via_oidc_path_append(env):
    w = path_world(env)
    env.net.route("GET", "https://auth.example.com/t1/" + OIDC, w.asm)
    assert resolve()["discovery_status"] == "Ready"


def test_path_issuer_discovery_order_matches_spec(env):
    path_world(env)
    resolve()
    assert as_urls(env) == [
        f"{AS_URL}/{OAUTH}/t1", f"{AS_URL}/{OIDC}/t1", f"{AS_URL}/t1/{OIDC}"]


def test_metadata_issuer_must_match_requested_authorization_server(env):
    w = env.world()
    w.asm["issuer"] = "https://evil.example.org"
    assert resolve()["discovery_status"] == "Failed"


def test_metadata_issuer_differing_only_by_trailing_slash_is_refused(env):
    w = env.world()
    w.asm["issuer"] = AS_URL + "/"
    assert resolve()["discovery_status"] == "Failed"


def test_as_url_with_trailing_slash_does_not_match_slashless_issuer(env):
    w = env.world()
    w.prm["authorization_servers"] = [AS_URL + "/"]
    assert resolve()["discovery_status"] == "Failed"


def test_http_token_endpoint_in_metadata_is_refused(env):
    w = env.world()
    w.asm["token_endpoint"] = "http://auth.example.com/token"
    assert resolve()["discovery_status"] == "Failed"


def test_http_authorization_endpoint_in_metadata_is_refused(env):
    w = env.world()
    w.asm["authorization_endpoint"] = "http://auth.example.com/authorize"
    assert resolve()["discovery_status"] == "Failed"


def test_private_token_endpoint_in_metadata_is_refused_at_discovery(env):
    w = env.world()
    w.asm["token_endpoint"] = "https://internal.corp/token"
    assert resolve()["discovery_status"] == "Failed"


def test_server_advertising_enterprise_managed_auth_still_uses_standard_flow(env):
    """EMA (ext-auth) is an optional extension: advertised extras must be ignored, the standard flow runs."""
    w = env.world()
    w.prm["extensions"] = {"io.modelcontextprotocol/enterprise-managed-authorization": {}}
    w.asm["grant_types_supported"] = [
        "authorization_code", "refresh_token", "urn:ietf:params:oauth:grant-type:jwt-bearer",
    ]
    w.asm["token_endpoint_auth_methods_supported"] = ["none", "private_key_jwt"]
    out = resolve()
    assert out["discovery_status"] == "Ready"
    assert out["authorization_endpoint"] and out["token_endpoint"]
