"""T0: gateway.json metadata for the failure-notice settings (guards owner-decision text drift)."""

import json
import pathlib
import unittest

_JSON = pathlib.Path(__file__).resolve().parents[1] / "gateway.json"


def _fields():
	meta = json.loads(_JSON.read_text())
	return meta, {f["fieldname"]: f for f in meta["fields"]}


class TestGatewayJsonFailureNotice(unittest.TestCase):
	def test_both_fields_exist_with_expected_types(self):
		_, f = _fields()
		self.assertEqual(f["suppress_error_reply"]["fieldtype"], "Check")
		self.assertEqual(str(f["suppress_error_reply"]["default"]), "0")
		self.assertEqual(f["error_reply_text"]["fieldtype"], "Small Text")
		self.assertTrue(f["suppress_error_reply"]["label"])
		self.assertTrue(f["error_reply_text"]["label"])

	def test_fields_are_in_field_order_next_to_each_other(self):
		meta, _ = _fields()
		order = meta["field_order"]
		self.assertEqual(order.index("suppress_error_reply"), order.index("error_reply_text") + 1)
		self.assertEqual(len(order), len(set(order)))

	def test_not_hidden_and_not_provider_restricted(self):
		_, f = _fields()
		for name in ("error_reply_text", "suppress_error_reply"):
			self.assertFalse(f[name].get("hidden"), name)
			dep = f[name].get("depends_on", "")
			# Applies to Telegram, WhatsApp and Slack alike: no provider condition.
			self.assertNotIn("provider", dep, name)

	def test_error_text_hides_when_opted_out(self):
		_, f = _fields()
		self.assertIn("suppress_error_reply", f["error_reply_text"]["depends_on"])

	def test_error_text_description_semantics(self):
		_, f = _fields()
		desc = f["error_reply_text"]["description"].lower()
		self.assertIn("empty", desc)
		self.assertIn("standard apology", desc)
		self.assertIn("fallback_reply_text", desc)
		self.assertIn("send nothing", desc)
		self.assertNotIn("10 minutes", desc)
		self.assertNotIn("once per sender", desc)

	def test_suppress_description_says_failure_still_logged(self):
		_, f = _fields()
		desc = f["suppress_error_reply"]["description"].lower()
		self.assertIn("no message", desc)
		self.assertIn("logged", desc)

	def test_every_field_order_entry_is_defined(self):
		meta, f = _fields()
		for name in ("error_reply_text", "suppress_error_reply"):
			self.assertIn(name, meta["field_order"])
			self.assertIn(name, f)


if __name__ == "__main__":
	unittest.main()
