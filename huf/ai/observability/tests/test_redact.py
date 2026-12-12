import unittest

from huf.ai.observability.redact import redact_attrs


class TestRedact(unittest.TestCase):
	def test_content_replaced_by_len_and_hash(self):
		out = redact_attrs({"prompt": "secret plan", "query": "hello", "model": "gpt"})
		self.assertEqual(out["model"], "gpt")
		self.assertEqual(out["prompt_len"], 11)
		self.assertEqual(len(out["prompt_hash"]), 16)
		self.assertNotIn("prompt", out)
		self.assertNotIn("query", out)
		self.assertNotIn("secret plan", str(out))

	def test_secrets_always_dropped_even_with_capture(self):
		for capture in (False, True):
			out = redact_attrs({"api_key": "k", "Authorization": "x", "password": "p", "headers": {"a": 1}}, capture)
			self.assertEqual(out, {})

	def test_token_counts_kept(self):
		out = redact_attrs({"input_tokens": 5, "cached_tokens": 1, "output_tokens": 2})
		self.assertEqual(out, {"input_tokens": 5, "cached_tokens": 1, "output_tokens": 2})

	def test_capture_content_keeps_truncated(self):
		out = redact_attrs({"prompt": "x" * 5000}, capture_content=True)
		self.assertLess(len(out["prompt"]), 2100)

	def test_secret_looking_value_masked_and_nested(self):
		out = redact_attrs({"note": "sk-abcdefghijkl", "nested": {"command": "rm -rf /", "ok": 1}})
		self.assertEqual(out["note"], "[redacted]")
		self.assertNotIn("command", out["nested"])
		self.assertEqual(out["nested"]["command_len"], 8)

	def test_long_values_and_lists_bounded(self):
		out = redact_attrs({"s": "y" * 1000, "l": list(range(100))})
		self.assertLessEqual(len(out["s"]), 260)
		self.assertEqual(len(out["l"]), 20)
