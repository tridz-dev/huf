"""Enterprise-Managed Authorization (ID-JAG): silent token acquisition, and fallback to the standard flow."""

import base64
import json

import pytest

from huf.ai import mcp_oauth
from huf.ai.mcp_support import ema
from huf.ai.tests.regression.mcp_auth._fakes import AS_URL
from huf.ai.tests.regression.mcp_auth._flow import form, manual_server, with_metadata

IDP = "https://idp.example.net"
IDP_TOKEN = f"{IDP}/oauth2/token"
TOKEN = f"{AS_URL}/token"
PROVIDER = "tests.provider"


def jwt(claims, header=None):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
    return f"{enc(header or {'alg': 'none'})}.{enc(claims)}.sig"


def good_claims(**over):
    return {"client_id": "pre-client", "aud": AS_URL, "resource": "https://mcp.example.com/mcp", "exp": 4102444800, **over}


@pytest.fixture
def ema_env(env):
    w = env.world()
    w.asm["authorization_grant_profiles_supported"] = [ema.GRANT_PROFILE]
    server = manual_server(env, oauth_client_secret="MCP-SECRET")
    with_metadata(server, w)
    env.dns.table["idp.example.net"] = ["93.184.216.35"]
    env.conf["huf_mcp_ema"] = {"idp_token_endpoint": IDP_TOKEN, "client_id": "idp-client",
                               "client_secret_ref": "huf_idp_secret", "subject_token_provider": PROVIDER}
    env.conf["huf_idp_secret"] = "IDP-SECRET"
    env.attrs[PROVIDER] = lambda user: f"id-token-of-{user}"
    w.idp = {"access_token": jwt(good_claims()), "issued_token_type": ema.ID_JAG, "token_type": "N_A"}
    env.net.route("POST", IDP_TOKEN, w.idp)
    return env, w, server


def idp_posts(env):
    return env.net.requests_for("POST", IDP_TOKEN)


def test_supports_ema_reads_the_grant_profile_advertisement():
    assert ema.supports_ema({"authorization_grant_profiles_supported": [ema.GRANT_PROFILE]}) is True
    assert not ema.supports_ema({"authorization_grant_profiles_supported": ["other"]})
    assert not ema.supports_ema({}) and not ema.supports_ema(None)


@pytest.mark.parametrize("client_secret", ["", "MCP-SECRET"], ids=["public", "confidential"])
def test_happy_path_exchanges_then_redeems_and_caches_per_user_only(ema_env, client_secret):
    env, w, server = ema_env
    server.oauth_client_secret = client_secret
    assert mcp_oauth.get_valid_access_token(server.name) == "AT1"
    (exchange,) = idp_posts(env)
    assert form(exchange) == {
        "grant_type": ema.TOKEN_EXCHANGE, "subject_token": "id-token-of-alice@example.com", "subject_token_type": ema.ID_TOKEN,
        "requested_token_type": ema.ID_JAG, "audience": AS_URL, "resource": "https://mcp.example.com/mcp", "scope": "a",
        "client_id": "idp-client", "client_secret": "IDP-SECRET"}
    (redeem,) = env.net.requests_for("POST", TOKEN)
    expected = {"grant_type": ema.JWT_BEARER, "assertion": w.idp["access_token"], "client_id": "pre-client",
                "scope": "a", "resource": "https://mcp.example.com/mcp"}
    if client_secret:
        expected["client_secret"] = client_secret
    assert form(redeem) == expected
    assert server.saves == 0 and not server.oauth_access_token and not server.oauth_refresh_token
    assert mcp_oauth.get_valid_access_token(server.name) == "AT1" and len(idp_posts(env)) == 1  # served from the cache


def test_unsupported_as_falls_back_without_contacting_the_idp(ema_env):
    env, w, server = ema_env
    w.asm.pop("authorization_grant_profiles_supported")
    with_metadata(server, w)
    with pytest.raises(ValueError, match="not connected"):
        mcp_oauth.get_valid_access_token(server.name)
    assert not idp_posts(env) and not server.oauth_access_token


def test_not_configured_falls_back(ema_env):
    env, w, server = ema_env
    del env.conf["huf_mcp_ema"]
    with pytest.raises(ValueError, match="not connected"):
        mcp_oauth.get_valid_access_token(server.name)
    assert not idp_posts(env)


@pytest.mark.parametrize("provider", [lambda user: None, lambda user: ""])
def test_no_subject_token_falls_back(ema_env, provider):
    env, w, server = ema_env
    env.attrs[PROVIDER] = provider
    with pytest.raises(ValueError, match="not connected"):
        mcp_oauth.get_valid_access_token(server.name)
    assert not idp_posts(env)


def test_idp_error_falls_back_and_writes_no_token(ema_env):
    env, w, server = ema_env
    env.net.route("POST", IDP_TOKEN, {"error": "invalid_grant"}, status=400)
    with pytest.raises(ValueError, match="not connected"):
        mcp_oauth.get_valid_access_token(server.name)
    assert not env.net.requests_for("POST", TOKEN) and server.saves == 0 and not server.oauth_access_token


def test_as_error_on_redemption_writes_no_token(ema_env):
    env, w, server = ema_env
    env.net.route("POST", TOKEN, {"error": "invalid_grant"}, status=400)
    assert ema.silent_token(server, mcp_oauth._get_effective_oauth_config(server), w.asm) is None
    assert server.saves == 0


def test_http_idp_endpoint_is_refused_before_any_request(ema_env):
    env, w, server = ema_env
    env.conf["huf_mcp_ema"]["idp_token_endpoint"] = "http://idp.example.net/oauth2/token"
    with pytest.raises(ValueError, match="not connected"):
        mcp_oauth.get_valid_access_token(server.name)
    assert not env.net.log or not idp_posts(env)


def test_private_idp_address_is_refused_without_connecting(ema_env):
    env, w, server = ema_env
    env.conf["huf_mcp_ema"]["idp_token_endpoint"] = "https://internal.corp/token"
    with pytest.raises(ValueError, match="not connected"):
        mcp_oauth.get_valid_access_token(server.name)
    assert not env.net.private_connects() and not env.net.requests_for("POST", TOKEN)


def test_id_jag_for_another_client_id_is_never_redeemed(ema_env):
    env, w, server = ema_env
    w.idp["access_token"] = jwt(good_claims(client_id="someone-else"))
    with pytest.raises(ValueError, match="not connected"):
        mcp_oauth.get_valid_access_token(server.name)
    assert not env.net.requests_for("POST", TOKEN) and server.saves == 0


def test_idp_response_that_is_not_an_id_jag_is_rejected(ema_env):
    env, w, server = ema_env
    w.idp["issued_token_type"] = "urn:ietf:params:oauth:token-type:access_token"
    with pytest.raises(ValueError, match="not connected"):
        mcp_oauth.get_valid_access_token(server.name)
    assert not env.net.requests_for("POST", TOKEN)
