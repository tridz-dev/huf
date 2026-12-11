"""Voice sidecar connection authorisation: Origin, single-use user-bound token, session ids."""

# ruff: noqa: S101, SLF001

from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from huf.ai.voice.engines import litellm_realtime as engine_module
from huf.ai.voice.sidecar import app as sidecar

SITE = "huf.example.test"


class Cache:
	def __init__(self):
		self.data = {}

	def set_value(self, key, value, expires_in_sec=None):
		self.data[key] = value

	def get_value(self, key):
		return self.data.get(key)

	def delete_value(self, key):
		self.data.pop(key, None)

	def make_key(self, key):
		return key

	def delete(self, key):
		return 1 if self.data.pop(key, None) is not None else 0


@pytest.fixture
def cache(monkeypatch):
	store = Cache()
	fake = SimpleNamespace(
		cache=lambda: store, local=SimpleNamespace(cache={}), conf={"host_name": "https://desk.example.test"}
	)
	monkeypatch.setattr(sidecar, "frappe", fake)
	monkeypatch.setattr(engine_module, "frappe", fake)
	monkeypatch.setenv("FRAPPE_SITE", SITE)
	monkeypatch.delenv("REALTIME_SIDECAR_ALLOWED_ORIGINS", raising=False)
	return store


@pytest.mark.parametrize(
	("origin", "allowed"),
	[
		(f"https://{SITE}", True),
		("https://desk.example.test", True),
		("https://evil.example.com", False),
		("https://desk.example.test.evil.com", False),
		("", False),
		(None, False),
	],
)
def test_origin_must_match_the_site(cache, origin, allowed):
	assert sidecar._origin_allowed(origin) is allowed


def test_extra_origins_can_be_configured(cache, monkeypatch):
	monkeypatch.setenv("REALTIME_SIDECAR_ALLOWED_ORIGINS", "https://portal.example.test")
	assert sidecar._origin_allowed("https://portal.example.test")


def mint(cache, user="a@example.test"):
	cache.data[token_key("t" * 43)] = {"session_id": "sid", "user": user}
	return "t" * 43


def test_token_is_single_use_and_bound_to_session_and_user(cache):
	session = {"user": "a@example.test"}
	token = mint(cache)
	assert sidecar._consume_token(token, "sid", session) is True
	assert sidecar._consume_token(token, "sid", session) is False  # replay


@pytest.mark.parametrize(
	("session_id", "user"), [("other-session", "a@example.test"), ("sid", "b@example.test")]
)
def test_token_for_another_session_or_user_is_refused_and_still_spent(cache, session_id, user):
	token = mint(cache)
	assert sidecar._consume_token(token, session_id, {"user": user}) is False
	assert token_key(token) not in cache.data


def token_key(token):
	return f"{sidecar.TOKEN_CACHE_KEY_PREFIX}{token}"


def test_missing_or_short_token_is_refused(cache):
	assert sidecar._consume_token(None, "sid", {"user": None}) is False
	assert sidecar._consume_token("short", "sid", {"user": None}) is False


def test_start_session_mints_unguessable_ids_and_a_token_bound_to_the_user(cache, monkeypatch):
	monkeypatch.setattr(
		engine_module.frappe,
		"db",
		SimpleNamespace(exists=lambda *a: True, get_value=lambda *a: "OpenAI"),
		raising=False,
	)
	monkeypatch.setattr(engine_module, "rate_limit", lambda **k: (lambda f: f), raising=False)
	start = engine_module.LitellmRealtimeEngine.start_session
	start = getattr(start, "__wrapped__", start)
	result = start(
		engine_module.LitellmRealtimeEngine(),
		SimpleNamespace(name="Agent-1"),
		{"model": "m"},
		None,
		session_user="a@example.test",
	)
	path, _, token = result["sidecar_ws_path"].partition("?token=")
	assert path == f"/voice/realtime/{result['session_id']}"
	assert len(result["session_id"]) >= 43 and len(token) >= 43
	assert cache.data[f"{engine_module.TOKEN_CACHE_KEY_PREFIX}{token}"] == {
		"session_id": result["session_id"],
		"user": "a@example.test",
	}


def test_concurrent_connections_cannot_both_spend_the_same_token(cache, monkeypatch):
	token = mint(cache)
	session = {"user": "a@example.test"}
	real_get = cache.get_value
	# Both connections read the record before either deletes it: only the DEL winner may pass.
	monkeypatch.setattr(
		cache, "get_value", lambda key: real_get(key) or {"session_id": "sid", "user": session["user"]}
	)
	results = [sidecar._consume_token(token, "sid", session) for _ in range(2)]
	assert results == [True, False]


class FakeWebSocket:
	def __init__(self, protocol="", query=None):
		self.headers = {"sec-websocket-protocol": protocol} if protocol else {}
		self.query_params = query or {}


def test_token_prefers_the_subprotocol_and_falls_back_to_the_query():
	assert sidecar._connection_token(FakeWebSocket("huf-voice, tok")) == "tok"
	assert sidecar._connection_token(FakeWebSocket("huf-voice")) is None
	assert sidecar._connection_token(FakeWebSocket(query={"token": "q"})) == "q"
