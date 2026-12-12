"""Unit tests (no bench) for huf.ai.evals.promote pure helpers."""

import unittest

from huf.ai.evals import promote


class TestRedaction(unittest.TestCase):
	def test_masks_email_phone_and_tokens(self):
		text, changed = promote.redact_text("mail a.b@x.com call +91 98765 43210 key sk-abcdefghijklmnop1234")
		self.assertTrue(changed)
		self.assertNotIn("a.b@x.com", text)
		self.assertNotIn("98765", text)
		self.assertNotIn("sk-abcdefghijklmnop1234", text)
		self.assertIn("[email]", text)

	def test_plain_text_untouched(self):
		self.assertEqual(promote.redact_text("order 42 shipped"), ("order 42 shipped", False))

	def test_empty_input(self):
		self.assertEqual(promote.redact_text(None), ("", False))
		self.assertEqual(promote.redact_text(""), ("", False))


class TestSecretStripping(unittest.TestCase):
	def test_drops_secret_keys_recursively(self):
		args = {
			"doctype": "Item",
			"api_key": "x",
			"nested": {"Password": "p", "name": "n"},
			"list": [{"token": "t", "a": 1}],
		}
		self.assertEqual(
			promote.strip_secret_args(args),
			{"doctype": "Item", "nested": {"name": "n"}, "list": [{"a": 1}]},
		)

	def test_non_dict_passthrough(self):
		self.assertEqual(promote.strip_secret_args("abc"), "abc")
		self.assertEqual(promote.strip_secret_args([1, 2]), [1, 2])


class TestChannelClassification(unittest.TestCase):
	def test_plain_channels_and_gateways(self):
		self.assertFalse(promote._gateway_conversation(type("C", (), {"channel": None})))
		self.assertFalse(promote._gateway_conversation(type("C", (), {"channel": "Web"})))
		self.assertTrue(promote._gateway_conversation(type("C", (), {"channel": "whatsapp"})))
