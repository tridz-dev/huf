"""T0: the two failure-notice paths (reliability hook and the default fallback) agree.

* hook: ``reliability.on_run_failure`` (exception path, runs first)
* fallback: ``gateway_service._send_fallback_once(kind="error")`` (agent-run-failure path, and the
  exception path when the hook sent nothing public)

Both resolve through ``failure_notice``; only the transport and the once-claim differ. The hook adds the
event reference to the *default* apology (never to custom text); the fallback sends the bare text.
"""

import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "testing"))
import _stub_env  # noqa: E402

_stub_env.install()

from huf.ai import gateway_service as gs  # noqa: E402
from huf.ai.gateway_core import failure_notice as fn  # noqa: E402
from huf.ai.gateways import reliability  # noqa: E402

DEFAULT = "SITE:Sorry, something went wrong. Please try again."
SECRET = "Traceback sk-live-SECRET https://api.openai.com/v1 token=abc Agent-Alpha"


class FakeCache:
	"""Serves both claim styles: get_value/set_value (hook) and set(nx=True) (fallback)."""

	def __init__(self):
		self.d = {}

	def get_value(self, k, **_kw):
		return self.d.get(k)

	def set_value(self, k, v, expires_in_sec=None):
		self.d[k] = v

	def set(self, k, v, ex=None, nx=False):
		if nx and k in self.d:
			return False
		self.d[k] = v
		return True


def _gw(**kw):
	values = dict(name="GW", provider="Telegram", error_reply_text="", suppress_error_reply=0, integration_settings="", fallback_template_language="")
	values.update(kw)
	return SimpleNamespace(**values)


def _ev(name="GEV-1", **kw):
	values = dict(name=name, sender_id="555", conversation_id="555", thread_id=None, reply_message_id="", raw_payload={}, provider_event_id="555:9")
	values.update(kw)
	return SimpleNamespace(**values)


class _Env(unittest.TestCase):
	def setUp(self):
		self.cache = FakeCache()
		self.sent = []
		self.targets = []
		self.opted_out = False
		self.send_error = None
		self.delivery = SimpleNamespace(provider_message_id="m-1")
		self.recorded = []

		def send(gateway, target, text, **_kw):
			if self.send_error:
				raise self.send_error
			self.sent.append(text)
			self.targets.append(target)
			return self.delivery

		patches = [
			patch.object(fn, "_", lambda t: "SITE:" + t),
			patch.object(gs.frappe, "cache", lambda: self.cache, create=True),
			patch.object(reliability.frappe, "cache", lambda: self.cache, create=True),
			patch.object(gs, "is_opted_out", lambda g, s: self.opted_out),
			patch("huf.ai.gateway_webhook.send_gateway_reply", send),
			patch.object(gs, "_record_reply_sent", lambda e, mid: self.recorded.append(mid)),
			patch.object(gs, "_gateway_fallback_reply_text", lambda g: str(getattr(g, "error_reply_text", "") or "").strip()),
			patch.object(gs.frappe, "logger", create=True),
		]
		for p in patches:
			p.start()
			self.addCleanup(p.stop)

	def hook(self, gw, ev=None):
		return reliability.on_run_failure(gw, ev or _ev(), "agent", RuntimeError(SECRET))

	def fallback(self, gw, ev=None, kind="error"):
		return gs._send_fallback_once(ev or _ev(), gw, kind)


class TestParity(_Env):
	def test_custom_text_is_byte_identical_on_both_paths(self):
		for i, text in enumerate(("Back soon.", "  Back soon.  ", "Ünïcode ✓ _ * [ `")):
			gw = _gw(error_reply_text=text)
			self.hook(gw, _ev(f"A{i}"))
			self.fallback(gw, _ev(f"B{i}"))
			self.assertEqual(self.sent[-1], self.sent[-2], repr(text))
			self.assertEqual(self.sent[-1], text.strip())

	def test_default_text_differs_only_by_the_event_reference(self):
		self.hook(_gw(), _ev("A"))
		self.fallback(_gw(), _ev("B"))
		self.assertEqual(self.sent, [f"{DEFAULT} (A)", DEFAULT])

	def test_localised_default_parity(self):
		gw = _gw(fallback_template_language="fr_FR")
		self.hook(gw, _ev("A"))
		self.fallback(gw, _ev("B"))
		fr = gs._FALLBACK_TEXTS["fr"]["error"]
		self.assertEqual(self.sent, [f"{fr} (A)", fr])

	def test_suppress_sends_nothing_on_both_paths(self):
		gw = _gw(suppress_error_reply=1, error_reply_text="Custom")
		self.assertFalse(self.hook(gw))
		self.assertFalse(self.fallback(gw))
		self.assertEqual(self.sent, [])

	def test_opted_out_sender_gets_nothing_on_both_paths(self):
		self.opted_out = True
		self.assertFalse(self.hook(_gw(provider="WhatsApp"), _ev("A")))
		self.assertFalse(self.fallback(_gw(provider="WhatsApp"), _ev("B")))
		self.assertEqual(self.sent, [])


class TestOnceAndErrors(_Env):
	def test_each_path_sends_at_most_once_per_event(self):
		for _ in range(3):
			self.hook(_gw(), _ev("A"))
			self.fallback(_gw(), _ev("B"))
		self.assertEqual(len(self.sent), 2)

	def test_hook_success_tells_the_caller_to_skip_the_fallback(self):
		self.assertTrue(self.hook(_gw(), _ev("A")))

	def test_coordination_in_the_exception_path_yields_one_notice(self):
		"""Mirror of _process_gateway_event: fallback only when the hook did not deliver."""
		ev, gw = _ev("A"), _gw()
		notice_sent = self.hook(gw, ev)
		if not notice_sent and not ev.reply_message_id:
			self.fallback(gw, ev)
		self.assertEqual(len(self.sent), 1)

	def test_failed_hook_send_lets_the_fallback_cover_it(self):
		ev, gw = _ev("A"), _gw()
		self.send_error = RuntimeError("telegram down")
		self.assertFalse(self.hook(gw, ev))
		self.send_error = None
		self.assertTrue(self.fallback(gw, ev))
		self.assertEqual(self.sent, [DEFAULT])

	def test_send_raising_never_propagates(self):
		self.send_error = RuntimeError(SECRET)
		self.assertFalse(self.hook(_gw()))
		self.assertFalse(self.fallback(_gw(), _ev("B")))

	def test_cache_failure_fails_closed_without_raising(self):
		class Broken:
			def get_value(self, *a, **k):
				raise RuntimeError("redis down")

			set_value = set = get_value

		self.cache = Broken()
		self.assertFalse(self.hook(_gw()))
		self.assertFalse(self.fallback(_gw()))
		self.assertEqual(self.sent, [])

	def test_delivery_without_message_id_is_none_safe(self):
		self.delivery = None
		self.assertTrue(self.hook(_gw(), _ev("A")))
		self.assertTrue(self.fallback(_gw(), _ev("B")))
		self.assertEqual(self.recorded, [None, None])  # both paths record; a missing id is passed through, not an error

	def test_no_conversation_no_notice(self):
		self.assertFalse(self.hook(_gw(), _ev("A", conversation_id=None)))
		self.assertEqual(self.sent, [])


class TestUnaffectedKinds(_Env):
	def test_attachment_notice_ignores_suppress_and_custom_text(self):
		gw = _gw(suppress_error_reply=1, error_reply_text="Custom")
		self.assertTrue(self.fallback(gw, _ev("A"), kind="attachment"))
		self.assertEqual(self.sent, [gs._FALLBACK_TEXTS["en"]["attachment"]])

	def test_unknown_kind_is_safe_and_sends_nothing(self):
		# Busy-exhausted events use the "error" kind; there is no separate "busy" text.
		self.assertFalse(self.fallback(_gw(), _ev("A"), kind="busy"))
		self.assertEqual(self.sent, [])

	def test_error_and_attachment_claims_are_independent(self):
		self.assertTrue(self.fallback(_gw(), _ev("A"), kind="attachment"))
		self.assertTrue(self.fallback(_gw(), _ev("A"), kind="error"))


class TestNoLeaks(_Env):
	def test_notice_never_carries_error_agent_or_secrets(self):
		for gw in (_gw(), _gw(provider="WhatsApp"), _gw(fallback_template_language="de")):
			self.hook(gw, _ev(f"E-{gw.provider}-{gw.fallback_template_language}", agent="Agent-Alpha"))
			self.fallback(gw, _ev(f"F-{gw.provider}-{gw.fallback_template_language}", agent="Agent-Alpha"))
		for text in self.sent:
			for leak in ("Traceback", "sk-live", "openai", "token=", "Agent-Alpha", "RuntimeError"):
				self.assertNotIn(leak, text)


class TestTelegramTargeting(_Env):
	def test_plain_chat_hook_target_has_no_reply_or_topic_anchor(self):
		ev = _ev("A", conversation_id="555", thread_id=None, provider_event_id="555:9")
		self.hook(_gw(), ev)
		target = self.targets[0]
		self.assertEqual(target.conversation_id, "555")
		self.assertFalse(target.thread_id)
		self.assertFalse(hasattr(target, "reply_to_provider_message_id"))
		self.assertFalse(hasattr(target, "provider_event_id"))

	def test_topic_thread_is_kept_only_when_the_event_has_one(self):
		self.hook(_gw(), _ev("A", thread_id="77"))
		self.assertEqual(self.targets[0].thread_id, "77")


if __name__ == "__main__":
	unittest.main()
