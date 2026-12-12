"""T0: _gateway_fallback_reply_text against fake Integration Settings documents."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai import gateway_service as gs


def _gw(**kw):
	values = dict(name="GW", error_reply_text="", integration_settings="IS-1")
	values.update(kw)
	return SimpleNamespace(**values)


def _row(key, value, secret=True):
	if secret:
		return SimpleNamespace(key=key, value="***", get_password=lambda field, _v=value: _v)
	return SimpleNamespace(key=key, value=value)  # no get_password attribute


class TestFallbackReplyTextRow(unittest.TestCase):
	def _run(self, gateway, doc=None, get_doc_side_effect=None):
		logger = MagicMock()
		with (
			patch.object(gs.frappe, "get_doc", side_effect=get_doc_side_effect, return_value=doc) as get_doc,
			patch.object(gs.frappe, "logger", return_value=logger),
		):
			out = gs._gateway_fallback_reply_text(gateway)
		return out, get_doc, logger

	def test_own_text_wins_without_touching_the_db(self):
		out, get_doc, _ = self._run(_gw(error_reply_text="  Own  "), SimpleNamespace(credentials=[_row("fallback_reply_text", "Row")]))
		self.assertEqual(out, "Own")
		get_doc.assert_not_called()

	def test_row_read_through_get_password(self):
		doc = SimpleNamespace(credentials=[_row("fallback_reply_text", "  Decrypted  ")])
		out, get_doc, _ = self._run(_gw(), doc)
		self.assertEqual(out, "Decrypted")
		get_doc.assert_called_once_with("Integration Settings", "IS-1")

	def test_row_with_only_plain_value(self):
		out, _, _ = self._run(_gw(), SimpleNamespace(credentials=[_row("fallback_reply_text", "Plain", secret=False)]))
		self.assertEqual(out, "Plain")

	def test_empty_or_none_row_value_gives_empty(self):
		for v in ("", None, "   "):
			out, _, _ = self._run(_gw(), SimpleNamespace(credentials=[_row("fallback_reply_text", v)]))
			self.assertEqual(out, "", repr(v))

	def test_only_the_fallback_reply_text_key_is_used(self):
		doc = SimpleNamespace(credentials=[_row("access_token", "SECRET-TOKEN"), _row("verify_token", "v"), _row("fallback_reply_text", "Hi")])
		out, _, _ = self._run(_gw(), doc)
		self.assertEqual(out, "Hi")
		doc = SimpleNamespace(credentials=[_row("access_token", "SECRET-TOKEN")])
		self.assertEqual(self._run(_gw(), doc)[0], "")

	def test_first_matching_row_wins(self):
		doc = SimpleNamespace(credentials=[_row("fallback_reply_text", "First"), _row("fallback_reply_text", "Second")])
		self.assertEqual(self._run(_gw(), doc)[0], "First")

	def test_non_string_value_is_coerced(self):
		out, _, _ = self._run(_gw(), SimpleNamespace(credentials=[_row("fallback_reply_text", 42)]))
		self.assertEqual(out, "42")

	def test_no_integration_settings_gives_empty_and_no_lookup(self):
		for name in ("", None):
			out, get_doc, _ = self._run(_gw(integration_settings=name))
			self.assertEqual(out, "")
			get_doc.assert_not_called()
		self.assertEqual(self._run(SimpleNamespace(error_reply_text=""))[0], "")

	def test_no_credentials_or_none_credentials(self):
		self.assertEqual(self._run(_gw(), SimpleNamespace(credentials=[]))[0], "")
		self.assertEqual(self._run(_gw(), SimpleNamespace(credentials=None))[0], "")
		self.assertEqual(self._run(_gw(), SimpleNamespace())[0], "")

	def test_get_doc_failure_is_logged_not_raised_and_leaks_nothing(self):
		out, _, logger = self._run(_gw(), get_doc_side_effect=RuntimeError("db down: password=hunter2"))
		self.assertEqual(out, "")
		logger.warning.assert_called_once()
		logged = " ".join(str(a) for a in logger.warning.call_args.args)
		self.assertNotIn("hunter2", logged)

	def test_get_password_failure_is_swallowed(self):
		def boom(_f):
			raise RuntimeError("decrypt failed")

		row = SimpleNamespace(key="fallback_reply_text", value="x", get_password=boom)
		out, _, logger = self._run(_gw(), SimpleNamespace(credentials=[row]))
		self.assertEqual(out, "")
		logger.warning.assert_called_once()


if __name__ == "__main__":
	unittest.main()
