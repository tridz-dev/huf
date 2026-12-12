"""SSRF and transport-security guards around every URL the OAuth flow touches."""

import pytest

from huf.ai import mcp_client, mcp_connection_resolver as res, mcp_oauth
from huf.ai.tests.regression.mcp_auth._fakes import AS_URL, CALLBACK, MCP_URL, PRM_URL, PUBLIC_IP
from huf.ai.tests.regression.mcp_auth._flow import callback, manual_server, start

TOKEN = f"{AS_URL}/token"
META = "http://169.254.169.254/latest/meta-data"


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/mcp", "http://localhost/mcp", "http://10.0.0.1/x", "http://192.168.1.1/x",
    "http://169.254.169.254/latest", "http://[::1]/x", "http://[::ffff:127.0.0.1]/x", "http://0.0.0.0/x",
    "http://internal.corp/x", "http://unresolvable.invalid/x", "ftp://auth.example.com/x", "file:///etc/passwd",
    "javascript:alert(1)", "", "https:///nohost",
])
def test_unsafe_urls_are_refused(env, url):
    assert res._is_safe_url(url) is False


def test_public_https_url_is_accepted(env):
    assert res._is_safe_url("https://auth.example.com/x") is True


def test_host_resolving_to_mixed_public_and_private_addresses_is_refused(env):
    env.dns.table["mixed.example.org"] = [PUBLIC_IP, "10.0.0.5"]
    assert res._is_safe_url("https://mixed.example.org/x") is False


def test_private_header_metadata_url_is_skipped_and_well_known_used(env):
    env.world(header=True)
    env.net.route("GET", MCP_URL, status=401,
                  headers={"WWW-Authenticate": 'Bearer resource_metadata="http://127.0.0.1:8000/prm"'})
    out = res.resolve_mcp_connection(MCP_URL, CALLBACK)
    assert out["resource_metadata_url"] == PRM_URL
    assert not [u for u in env.net.urls() if "127.0.0.1" in u]


@pytest.mark.parametrize("server_url, callback_url", [
    ("http://127.0.0.1:9/mcp", CALLBACK), (MCP_URL, "http://localhost/mcp-oauth-callback"),
])
def test_private_server_or_callback_url_refused_before_any_request(env, server_url, callback_url):
    env.world()
    out = res.resolve_mcp_connection(server_url, callback_url)
    assert out["discovery_status"] == "Failed" and "unsafe" in out["discovery_error"] and not env.net.log


def test_private_authorization_server_advertised_in_prm_is_not_contacted(env):
    w = env.world()
    w.prm["authorization_servers"] = ["https://internal.corp"]
    out = res.resolve_mcp_connection(MCP_URL, CALLBACK)
    assert out["discovery_status"] == "Failed" and not env.net.requests_for("GET", "https://internal.corp")


def test_discover_endpoint_requires_system_manager_role(env):
    env.frappe.only_for = lambda *a, **k: (_ for _ in ()).throw(PermissionError("System Manager"))
    with pytest.raises(PermissionError):
        res.resolve_mcp_connection(MCP_URL, CALLBACK)
    assert not env.net.log


@pytest.mark.xfail(strict=True, reason="BUG R3#F1: discovery fetches follow redirects (allow_redirects=True) without "
                   "re-validating the target, so a public URL can 302 to 169.254.169.254")
def test_redirect_to_private_address_during_discovery_is_refused(env):
    w = env.world()
    env.net.route("GET", PRM_URL, status=302, headers={"Location": META})
    env.net.route("GET", META, w.prm)
    res.resolve_mcp_connection(MCP_URL, CALLBACK)
    assert env.net.private_connects() == []


@pytest.mark.xfail(strict=True, reason="BUG R3#F1: check-then-connect resolution (validate_url then plain requests) is "
                   "open to DNS rebinding; the pinned adapter in outbound/ssrf.py is not used")
def test_dns_rebinding_between_check_and_connect_is_not_followed(env):
    env.dns.rebind["rebind.example.org"] = [[PUBLIC_IP], ["10.0.0.5"]]
    env.net.route("GET", "https://rebind.example.org/meta", {"issuer": "x"})
    res._fetch_json("https://rebind.example.org/meta")
    assert env.net.private_connects() == []


@pytest.mark.xfail(strict=True, reason="BUG R3#F1: token_endpoint is never validated; the code, verifier and "
                   "client_secret are POSTed to a loopback/private address")
@pytest.mark.parametrize("endpoint", ["http://127.0.0.1:8000/token", "https://internal.corp/token"])
def test_code_exchange_refuses_private_token_endpoint(env, endpoint):
    w = env.world()
    env.net.route("POST", endpoint, w.token_body)
    server = manual_server(env, oauth_token_endpoint=endpoint, oauth_client_secret="S3CRET")
    _, state, _ = start(env, server)
    out = callback(server, state)
    assert "error" in out and not env.net.requests_for("POST", endpoint)


@pytest.mark.xfail(strict=True, reason="BUG R3#F1: refresh POSTs refresh_token and client_secret to an unvalidated "
                   "token_endpoint")
def test_refresh_refuses_private_token_endpoint(env):
    w = env.world()
    endpoint = "http://127.0.0.1:8000/token"
    env.net.route("POST", endpoint, w.token_body)
    server = manual_server(env, oauth_token_endpoint=endpoint, oauth_access_token="A", oauth_refresh_token="R",
                           oauth_client_secret="S3CRET")
    with pytest.raises(Exception):
        mcp_oauth.refresh_oauth_token(server.name)
    assert not env.net.requests_for("POST", endpoint)


@pytest.mark.xfail(strict=True, reason="BUG R3#F1: token endpoint redirects (307) are followed to internal hosts, "
                   "replaying the POST body")
def test_token_endpoint_redirect_to_private_host_is_not_followed(env):
    w = env.world()
    env.net.route("POST", TOKEN, status=307, headers={"Location": "http://10.0.0.5/steal"})
    env.net.route("POST", "http://10.0.0.5/steal", w.token_body)
    server = manual_server(env)
    _, state, _ = start(env, server)
    callback(server, state)
    assert env.net.private_connects() == []


@pytest.mark.xfail(strict=True, reason="BUG R3#F1: mcp_client._probe_unauthorized posts to server_url unvalidated "
                   "(bearer token included)")
def test_probe_does_not_contact_private_server_url(env):
    server = manual_server(env, server_url="http://169.254.169.254/mcp")
    mcp_client._probe_unauthorized(server, {"Authorization": "Bearer T"})
    assert env.net.private_connects() == []


@pytest.mark.xfail(strict=True, reason="BUG M1#19 (MCP 2025-11-25 communication security): http token_endpoint is "
                   "used for the code exchange")
def test_code_exchange_refuses_plain_http_token_endpoint(env):
    w = env.world()
    endpoint = "http://auth.example.com/token"
    env.net.route("POST", endpoint, w.token_body)
    server = manual_server(env, oauth_token_endpoint=endpoint)
    _, state, _ = start(env, server)
    assert "error" in callback(server, state) and not env.net.requests_for("POST", endpoint)
