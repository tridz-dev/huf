"""T0: the failure-notice resolver as a table (no DB, no network, no site language files).

Order under test: suppress_error_reply > Gateway.error_reply_text > fallback_reply_text
credential row > translated default (contact language, then gateway language, then site).
"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai import gateway_service as gs
from huf.ai.gateway_core import failure_notice as fn

EN = "Sorry, something went wrong. Please try again."


def _gw(**kw):
	values = dict(name="GW", provider="Telegram", error_reply_text="", suppress_error_reply=0, integration_settings="", fallback_template_language="")
	values.update(kw)
	return SimpleNamespace(**values)


def _ev(raw=None):
	return SimpleNamespace(name="GEV-1", raw_payload=raw)


def _tr(text):
	return "SITE:" + text


class _Base(unittest.TestCase):
	def setUp(self):
		# Deterministic translation: never read the site language files.
		p = patch.object(fn, "_", _tr)
		p.start()
		self.addCleanup(p.stop)
		self.addCleanup(patch.stopall)


class TestSuppressFlag(_Base):
	def test_truthy_values(self):
		for v in (1, "1", True, 2, "2", "01"):
			self.assertTrue(fn.error_reply_suppressed(_gw(suppress_error_reply=v)), repr(v))

	def test_falsy_and_garbage_values(self):
		for v in (0, "0", None, "", False, "abc", [], {}, "1.5"):
			self.assertFalse(fn.error_reply_suppressed(_gw(suppress_error_reply=v)), repr(v))

	def test_missing_attribute_and_bare_objects(self):
		self.assertFalse(fn.error_reply_suppressed(SimpleNamespace()))
		self.assertFalse(fn.error_reply_suppressed(None))


class TestPrecedence(_Base):
	def _resolve(self, gw, ev=None, row=""):
		with patch.object(gs, "_gateway_fallback_reply_text", side_effect=lambda g: str(getattr(g, "error_reply_text", "") or "").strip() or row):
			return fn.resolve_failure_notice(gw, ev or _ev())

	def test_suppress_beats_text_and_row(self):
		self.assertEqual(self._resolve(_gw(suppress_error_reply=1, error_reply_text="Custom"), row="Row"), (None, False))

	def test_own_text_beats_row(self):
		self.assertEqual(self._resolve(_gw(error_reply_text="Own"), row="Row"), ("Own", True))

	def test_row_used_only_when_text_empty(self):
		self.assertEqual(self._resolve(_gw(error_reply_text=""), row="Row"), ("Row", True))

	def test_whitespace_only_text_counts_as_empty(self):
		self.assertEqual(self._resolve(_gw(error_reply_text="  \n\t "), row=""), ("SITE:" + EN, False))

	def test_nothing_configured_gives_translated_default(self):
		self.assertEqual(self._resolve(_gw()), ("SITE:" + EN, False))

	def test_suppressed_string_zero_does_not_suppress(self):
		self.assertEqual(self._resolve(_gw(suppress_error_reply="0", error_reply_text="X")), ("X", True))

	def test_return_shape_is_tuple(self):
		for gw in (_gw(suppress_error_reply=1), _gw(error_reply_text="X"), _gw()):
			out = self._resolve(gw)
			self.assertIsInstance(out, tuple)
			self.assertEqual(len(out), 2)


class TestConfiguredTextFallback(_Base):
	def test_reader_import_or_call_failure_still_honours_own_text(self):
		with patch.object(gs, "_gateway_fallback_reply_text", side_effect=RuntimeError("boom")):
			self.assertEqual(fn.resolve_failure_notice(_gw(error_reply_text=" Own "), _ev()), ("Own", True))
			self.assertEqual(fn.resolve_failure_notice(_gw(), _ev()), ("SITE:" + EN, False))

	def test_reader_returning_none(self):
		with patch.object(gs, "_gateway_fallback_reply_text", return_value=None):
			self.assertEqual(fn.resolve_failure_notice(_gw(), _ev()), ("SITE:" + EN, False))

	def test_bare_objects_do_not_raise(self):
		with patch.object(gs, "_gateway_fallback_reply_text", return_value=""):
			self.assertEqual(fn.resolve_failure_notice(SimpleNamespace(), SimpleNamespace()), ("SITE:" + EN, False))


class TestLanguage(_Base):
	def _text(self, gw=None, raw=None):
		return fn.default_failure_text(gw or _gw(), _ev(raw))

	def test_contact_language_sources(self):
		fr = gs._FALLBACK_TEXTS["fr"]["error"]
		import json

		self.assertEqual(self._text(raw={"language": "fr"}), fr)
		self.assertEqual(self._text(raw={"locale": "fr"}), fr)
		self.assertEqual(self._text(raw=json.dumps({"language": "fr"})), fr)

	def test_unparseable_or_missing_payload_uses_default(self):
		for raw in (None, "", "{not json", "[]", 5, {}):
			self.assertEqual(self._text(raw=raw), "SITE:" + EN, repr(raw))

	def test_locale_tags_normalise(self):
		self.assertEqual(self._text(raw={"language": "pt_BR"}), gs._FALLBACK_TEXTS["pt"]["error"])
		self.assertEqual(self._text(raw={"language": "es-MX"}), gs._FALLBACK_TEXTS["es"]["error"])
		self.assertEqual(self._text(raw={"language": "FR"}), gs._FALLBACK_TEXTS["fr"]["error"])

	def test_contact_beats_gateway_language(self):
		gw = _gw(fallback_template_language="de_DE")
		self.assertEqual(self._text(gw, {"language": "es"}), gs._FALLBACK_TEXTS["es"]["error"])

	def test_gateway_language_used_without_contact(self):
		self.assertEqual(self._text(_gw(fallback_template_language="de_DE")), gs._FALLBACK_TEXTS["de"]["error"])

	def test_unknown_contact_falls_to_gateway_then_site(self):
		self.assertEqual(self._text(_gw(fallback_template_language="de"), {"language": "XX"}), gs._FALLBACK_TEXTS["de"]["error"])
		self.assertEqual(self._text(_gw(fallback_template_language="zz"), {"language": "XX"}), "SITE:" + EN)

	def test_english_contact_stays_the_site_translated_original(self):
		# 'en' is never taken from the table, so a site translation still applies.
		self.assertEqual(self._text(_gw(fallback_template_language="fr"), {"language": "en"}), gs._FALLBACK_TEXTS["fr"]["error"])
		self.assertEqual(self._text(_gw(fallback_template_language="en_US"), {"language": "en-US"}), "SITE:" + EN)

	def test_translation_function_raising_returns_hardcoded_english(self):
		def boom(_t):
			raise RuntimeError("no site bound")

		with patch.object(fn, "_", boom):
			self.assertEqual(self._text(), EN)

	def test_translation_returning_non_string_or_empty_returns_english(self):
		for bad in (None, "", 0, object()):
			with patch.object(fn, "_", lambda t, b=bad: b):
				self.assertEqual(self._text(), EN, repr(bad))

	def test_contact_language_helper_failure_degrades(self):
		with patch.object(gs, "_contact_language", side_effect=RuntimeError("x")):
			self.assertEqual(self._text(_gw(fallback_template_language="de")), gs._FALLBACK_TEXTS["de"]["error"])


class TestFallbackTable(unittest.TestCase):
	LEAKS = ("traceback", "exception", "litellm", "openai", "api key", "sk-", "http", "://", "token", "frappe", "agent run")

	def test_every_language_has_a_clean_error_text(self):
		self.assertIn("en", gs._FALLBACK_TEXTS)
		for lang, texts in gs._FALLBACK_TEXTS.items():
			text = texts.get("error")
			self.assertTrue(text and text.strip(), lang)
			low = text.lower()
			self.assertEqual([w for w in self.LEAKS if w in low], [], f"{lang}: {text}")
			self.assertLess(len(text), 200)


if __name__ == "__main__":
	unittest.main()
