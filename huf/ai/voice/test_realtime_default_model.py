"""Bench-less: a realtime voice session without voice_config.model falls back to a
seeded Speech-to-Speech AI Model instead of a 417 "Missing model"."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe
import pytest

if isinstance(frappe, MagicMock):
	frappe.whitelist = lambda *a, **k: (lambda fn: fn)
	import frappe.rate_limiter

	frappe.rate_limiter.rate_limit = lambda *a, **k: (lambda fn: fn)

from huf.ai.voice.engines import litellm_realtime as mod


class Rejected(Exception):
	pass


def _throw(message, exc=None):
	raise Rejected(message)


def _engine_call(model_rows, config):
	eng = mod.LitellmRealtimeEngine()
	fake = MagicMock()
	fake.throw.side_effect = _throw
	fake.get_all.return_value = model_rows
	fake.db.exists.return_value = True
	fake.db.get_value.return_value = "OpenAI"
	fake.generate_hash.return_value = "sid"
	with patch.object(mod, "frappe", fake):
		raw = getattr(mod.LitellmRealtimeEngine.start_session, "__wrapped__", None)
		args = (SimpleNamespace(name="A"), config, None)
		raw(eng, *args) if raw else eng.start_session(*args)
	return fake.cache.return_value


def test_missing_model_uses_seeded_realtime_model():
	cache = _engine_call([SimpleNamespace(name="gpt-realtime")], {})
	# First write is the session payload; the second is the one-time sidecar token.
	payload = cache.set_value.call_args_list[0][0][1]
	assert payload["model"] == "gpt-realtime"


def test_no_seeded_model_still_clear_error():
	with pytest.raises(Rejected, match="Missing model"):
		_engine_call([], {})
