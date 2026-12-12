"""EMA tokens are per user: cached per (site, user, server), never stored on the shared record, claims validated."""

import pytest

from huf.ai import mcp_oauth
from huf.ai.mcp_support import ema
from huf.ai.tests.regression.mcp_auth._fakes import AS_URL
from huf.ai.tests.regression.mcp_auth.test_ema import TOKEN, ema_env, good_claims, idp_posts, jwt  # noqa: F401



def mint(env, w, server, token_body=None):
	if token_body is not None:
		env.net.route("POST", TOKEN, token_body)
	return mcp_oauth.get_valid_access_token(server.name)


def test_two_users_never_share_a_token(ema_env):
	env, w, server = ema_env
	assert mint(env, w, server, {"access_token": "ALICE", "refresh_token": "RT-A", "expires_in": 3600}) == "ALICE"
	env.session.user = "bob@example.com"
	assert mint(env, w, server, {"access_token": "BOB", "expires_in": 3600}) == "BOB"
	assert len(idp_posts(env)) == 2  # bob did not reuse alice's cached token
	env.session.user = "alice@example.com"
	assert mint(env, w, server) == "ALICE"
	assert server.saves == 0 and not server.oauth_access_token and not server.oauth_refresh_token


def test_user_without_a_subject_token_does_not_get_another_users_token(ema_env):
	env, w, server = ema_env
	assert mint(env, w, server, {"access_token": "ALICE", "expires_in": 3600}) == "ALICE"
	env.session.user = "bob@example.com"
	env.attrs["tests.provider"] = lambda user: None
	with pytest.raises(ValueError, match="not connected"):
		mcp_oauth.get_valid_access_token(server.name)


def test_ttl_is_expires_in_minus_skew_and_defaults_to_300(ema_env):
	env, w, server = ema_env
	mint(env, w, server, {"access_token": "A", "expires_in": 3600})
	(ttl,) = env.cache.ttls.values()
	assert ttl == 3600 - ema.TTL_SKEW
	env.cache.store.clear()
	env.cache.ttls.clear()
	mint(env, w, server, {"access_token": "A"})
	assert list(env.cache.ttls.values()) == [300]


def test_cached_token_expires_and_is_reminted(ema_env):
	env, w, server = ema_env
	mint(env, w, server, {"access_token": "A", "expires_in": 120})
	env.cache.advance(61)
	assert mint(env, w, server, {"access_token": "B", "expires_in": 120}) == "B"


@pytest.mark.parametrize("session_user", ["Guest", ""])
def test_guest_and_empty_users_are_refused(ema_env, session_user):
	env, w, server = ema_env
	env.session.user = session_user
	with pytest.raises(ValueError, match="not connected"):
		mcp_oauth.get_valid_access_token(server.name)
	assert not idp_posts(env)


@pytest.mark.parametrize("claims", [
	{"aud": AS_URL + "/"}, {"aud": "https://other.example"}, {"aud": [AS_URL, "x"]}, {"resource": "https://evil.example"},
	{"exp": 1}, {"exp": None}, {"client_id": "other"}])
def test_bad_id_jag_claims_are_never_redeemed(ema_env, claims):
	env, w, server = ema_env
	w.idp["access_token"] = jwt(good_claims(**claims))
	with pytest.raises(ValueError, match="not connected"):
		mcp_oauth.get_valid_access_token(server.name)
	assert not env.net.requests_for("POST", TOKEN)


def test_typ_header_is_checked_when_present():
	def tok(typ):
		return jwt(good_claims(), {"alg": "none", "typ": typ})

	ema.validate_id_jag(tok("oauth-id-jag+jwt"), AS_URL, "https://mcp.example.com/mcp", "pre-client")
	with pytest.raises(ema.EMAError):
		ema.validate_id_jag(tok("JWT"), AS_URL, "https://mcp.example.com/mcp", "pre-client")
