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


def test_redirect_to_private_address_during_discovery_is_refused(env):
    w = env.world()
    env.net.route("GET", PRM_URL, status=302, headers={"Location": META})
    env.net.route("GET", META, w.prm)
    res.resolve_mcp_connection(MCP_URL, CALLBACK)
    assert env.net.private_connects() == []


def test_dns_rebinding_between_check_and_connect_is_not_followed(env):
    env.dns.rebind["rebind.example.org"] = [[PUBLIC_IP], ["10.0.0.5"]]
    env.net.route("GET", "https://rebind.example.org/meta", {"issuer": "x"})
    res._fetch_json("https://rebind.example.org/meta")
    assert env.net.private_connects() == []


@pytest.mark.parametrize("target", [
    "http://169.254.169.254/latest/meta-data", "http://10.0.0.5/x", "https://internal.corp/x", "http://[::1]/x",
])
def test_safe_request_refuses_redirect_to_private_target_per_hop(env, target):
    from huf.ai.mcp_support import oauth_security as sec

    start_url = "https://auth.example.com/start"
    env.net.route("GET", start_url, status=302, headers={"Location": target})
    env.net.route("GET", target, {"secret": "x"})
    with pytest.raises(sec.UnsafeURL):
        sec.safe_request("GET", start_url, follow_redirects=True)
    assert env.net.urls() == [start_url] and env.net.private_connects() == []


def test_safe_request_follows_public_redirect_and_resolves_each_hop(env):
    from huf.ai.mcp_support import oauth_security as sec

    env.net.route("GET", "https://auth.example.com/a", status=302, headers={"Location": "https://other.example.net/b"})
    env.net.route("GET", "https://other.example.net/b", {"ok": 1})
    resp = sec.safe_request("GET", "https://auth.example.com/a", follow_redirects=True)
    assert resp.status_code == 200
    assert env.dns.lookups.count("other.example.net") >= 1  # the redirect target was resolved and checked itself


def test_safe_request_does_not_follow_redirects_by_default(env):
    from huf.ai.mcp_support import oauth_security as sec

    env.net.route("GET", "https://auth.example.com/a", status=302, headers={"Location": "https://other.example.net/b"})
    assert sec.safe_request("GET", "https://auth.example.com/a").status_code == 302
    assert env.net.urls() == ["https://auth.example.com/a"]


@pytest.mark.parametrize("endpoint", ["http://127.0.0.1:8000/token", "https://internal.corp/token"])
def test_code_exchange_refuses_private_token_endpoint(env, endpoint):
    w = env.world()
    env.net.route("POST", endpoint, w.token_body)
    server = manual_server(env, oauth_token_endpoint=endpoint, oauth_client_secret="S3CRET")
    _, state, _ = start(env, server)
    out = callback(server, state)
    assert "error" in out and not env.net.requests_for("POST", endpoint)


def test_refresh_refuses_private_token_endpoint(env):
    w = env.world()
    endpoint = "http://127.0.0.1:8000/token"
    env.net.route("POST", endpoint, w.token_body)
    server = manual_server(env, oauth_token_endpoint=endpoint, oauth_access_token="A", oauth_refresh_token="R",
                           oauth_client_secret="S3CRET")
    with pytest.raises(Exception):
        mcp_oauth.refresh_oauth_token(server.name)
    assert not env.net.requests_for("POST", endpoint)


def test_token_endpoint_redirect_to_private_host_is_not_followed(env):
    w = env.world()
    env.net.route("POST", TOKEN, status=307, headers={"Location": "http://10.0.0.5/steal"})
    env.net.route("POST", "http://10.0.0.5/steal", w.token_body)
    server = manual_server(env)
    _, state, _ = start(env, server)
    callback(server, state)
    assert env.net.private_connects() == []


def test_probe_does_not_contact_private_server_url(env):
    server = manual_server(env, server_url="http://169.254.169.254/mcp")
    mcp_client._probe_unauthorized(server, {"Authorization": "Bearer T"})
    assert env.net.private_connects() == []


def test_code_exchange_refuses_plain_http_token_endpoint(env):
    w = env.world()
    endpoint = "http://auth.example.com/token"
    env.net.route("POST", endpoint, w.token_body)
    server = manual_server(env, oauth_token_endpoint=endpoint)
    _, state, _ = start(env, server)
    assert "error" in callback(server, state) and not env.net.requests_for("POST", endpoint)
