"""Bench-less (MagicMock frappe) edge cases for realtime model resolution, plus
a catalogue check that the default realtime models are shipped."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe
import pytest

if isinstance(frappe, MagicMock):
	frappe.whitelist = lambda *a, **k: (lambda fn: fn)
	import frappe.rate_limiter

	frappe.rate_limiter.rate_limit = lambda *a, **k: (lambda fn: fn)

from huf.ai import model_catalogue
from huf.ai.voice.engines import litellm_realtime as mod


class Rejected(Exception):
	pass


def _throw(message, exc=None):
	raise Rejected(message)


def _fake(rows=(), exists=True, provider="OpenAI"):
	fake = MagicMock()
	fake.throw.side_effect = _throw
	fake.get_all.return_value = list(rows)
	fake.db.exists.return_value = exists
	fake.db.get_value.return_value = provider
	fake.generate_hash.return_value = "sid"
	return fake


def _start(fake, config):
	eng = mod.LitellmRealtimeEngine()
	raw = getattr(mod.LitellmRealtimeEngine.start_session, "__wrapped__", None)
	args = (SimpleNamespace(name="A"), config, None)
	with patch.object(mod, "frappe", fake):
		return raw(eng, *args) if raw else eng.start_session(*args)


def _session_payload(fake):
	# set_value is called twice now: the session payload, then the one-time websocket token
	for call in fake.cache.return_value.set_value.call_args_list:
		if isinstance(call[0][1], dict) and "model" in call[0][1]:
			return call[0][1]
	raise AssertionError("session payload was not cached")


def _model(fake):
	return _session_payload(fake)["model"]


def test_explicit_model_wins_and_default_lookup_is_skipped():
	fake = _fake([SimpleNamespace(name="gpt-realtime")])
	_start(fake, {"model": "my-model"})
	assert _model(fake) == "my-model"
	fake.get_all.assert_not_called()


def test_default_lookup_is_ordered_by_name_and_limited_to_one():
	fake = _fake([SimpleNamespace(name="gpt-realtime"), SimpleNamespace(name="zzz")])
	_start(fake, {})
	kw = fake.get_all.call_args.kwargs
	assert kw["order_by"] == "name" and kw["limit"] == 1
	assert fake.get_all.call_args.args[0] == "AI Model"
	assert ["modalities", "like", "%Speech-to-Speech%"] in kw["filters"]
	assert _model(fake) == "gpt-realtime"


@pytest.mark.parametrize("cfg", [None, {}, {"model": ""}, {"model": None}])
def test_blank_or_missing_model_falls_back_to_default(cfg):
	fake = _fake([SimpleNamespace(name="gpt-realtime")])
	_start(fake, cfg)
	assert _model(fake) == "gpt-realtime"


def test_whitespace_model_is_not_treated_as_missing_today():
	# Documents current behaviour: "  " is truthy, so it is used verbatim and
	# then rejected by the existence check rather than falling back.
	fake = _fake([SimpleNamespace(name="gpt-realtime")], exists=False)
	with pytest.raises(Rejected, match="does not exist"):
		_start(fake, {"model": "   "})


def test_missing_provider_link_gives_clear_error():
	fake = _fake([SimpleNamespace(name="gpt-realtime")], provider=None)
	with pytest.raises(Rejected, match="no linked AI Provider"):
		_start(fake, {})


def test_default_model_must_still_exist_in_db():
	fake = _fake([SimpleNamespace(name="gpt-realtime")], exists=False)
	with pytest.raises(Rejected, match="does not exist"):
		_start(fake, {})


def test_no_default_and_no_config_is_missing_model():
	with pytest.raises(Rejected, match="Missing model"):
		_start(_fake([]), {})


def test_session_payload_ties_to_agent_provider_and_ttl():
	fake = _fake([SimpleNamespace(name="gpt-realtime")])
	result = _start(fake, {})
	payload = _session_payload(fake)
	assert payload["agent"] == "A" and payload["api_key_provider"] == "OpenAI"
	first = fake.cache.return_value.set_value.call_args_list[0]
	assert first.kwargs["expires_in_sec"] == mod.SESSION_CACHE_EXPIRY_SEC
	assert result["sidecar_ws_path"].startswith("/voice/realtime/") and "?token=" in result["sidecar_ws_path"]


def test_default_helper_returns_none_when_empty():
	with patch.object(mod, "frappe", _fake([])):
		assert mod._default_realtime_model() is None


def test_catalogue_ships_realtime_models_as_speech_to_speech():
	rows = {r["model_name"]: r for r in model_catalogue.MODELS}
	for name in ("gpt-realtime", "gpt-realtime-mini"):
		assert rows[name]["provider"] == "OpenAI"
		assert rows[name]["modalities"] == "Speech-to-Speech"
