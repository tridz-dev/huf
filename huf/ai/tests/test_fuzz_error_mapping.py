# Track-Item: det-edge-hunt
"""friendly_run_error edge cases (pure, frappe stubbed)."""

import random
import unittest

from huf.ai.tests.test_agent_form_api import _fake_frappe, _load

M = _load(_fake_frappe())
KEY_MSG = M.MISSING_KEY_MESSAGE

# Recorded-shape provider payload texts: (text, expected code).
RECORDED = [
	("litellm.AuthenticationError: OpenAIException - Incorrect API key provided: sk-abc", "missing_api_key"),
	("AnthropicException - invalid x-api-key", "missing_api_key"),
	("Password not found for AI Provider OpenAI api_key", "missing_api_key"),
	("401 Unauthorized", "missing_api_key"),
	("RateLimitError: 429 Too Many Requests, retry in 20s", None),
	("ContextWindowExceededError: maximum context length is 128000 tokens", None),
	("BadRequestError: response blocked by safety filter (finish_reason=SAFETY)", None),
	("ServiceUnavailableError: 503 upstream overloaded", None),
]


class TestFriendlyRunError(unittest.TestCase):
	def test_recorded_payload_table(self):
		for text, code in RECORDED:
			msg, got = M.friendly_run_error(text)
			self.assertEqual(got, code, text)
			self.assertEqual(msg, KEY_MSG if code else text)

	def test_falsy_passthrough(self):
		for v in (None, "", 0, [], {}, False):
			self.assertEqual(M.friendly_run_error(v), (v, None))

	def test_exception_objects(self):
		self.assertEqual(M.friendly_run_error(RuntimeError("API key missing"))[1], "missing_api_key")
		msg, code = M.friendly_run_error(RuntimeError("boom"))
		self.assertIsNone(code)
		self.assertIsInstance(msg, RuntimeError)  # unmapped input returned as given

	def test_exception_with_empty_str_is_unmapped_not_crash(self):
		e = RuntimeError()
		# a truthy exception whose str() is empty must not match a marker nor raise
		self.assertEqual(M.friendly_run_error(e), (e, None))

	def test_case_insensitive_markers(self):
		for m in M._MISSING_KEY_MARKERS:
			for variant in (m.upper(), m.title(), f"x {m} y"):
				self.assertEqual(M.friendly_run_error(variant)[1], "missing_api_key", variant)

	def test_huge_message_still_maps_and_does_not_echo_secret(self):
		secret = "sk-" + "A" * 40
		big = ("lorem " * 20000) + f" Incorrect API key {secret} " + ("ipsum " * 20000)
		self.assertGreater(len(big), 100_000)
		msg, code = M.friendly_run_error(big)
		self.assertEqual(code, "missing_api_key")
		self.assertNotIn(secret, msg)
		self.assertNotIn("AIza", msg)

	def test_huge_unmatched_message_returned_unchanged(self):
		big = "x" * 200_000
		self.assertEqual(M.friendly_run_error(big), (big, None))

	def test_unicode_text(self):
		for t in ("\U0001f600 boom", "‮ خطأ", "nul\x00 byte"):
			self.assertEqual(M.friendly_run_error(t), (t, None))
		self.assertEqual(M.friendly_run_error("ключ api key отсутствует")[1], "missing_api_key")

	def test_nested_cause_chain_uses_outer_text_only(self):
		try:
			try:
				raise ValueError("invalid x-api-key")
			except ValueError as inner:
				raise RuntimeError("wrapper failed") from inner
		except RuntimeError as outer:
			# documents current behaviour: only str(error) is inspected, the cause is not walked
			self.assertEqual(M.friendly_run_error(outer)[1], None)

	def test_known_false_positive_marker_in_other_words(self):
		# "authentication" is matched as a substring: any text mentioning it maps to the missing-key message.
		self.assertEqual(M.friendly_run_error("two-factor authentication step failed in tool")[1], "missing_api_key")

	def test_seeded_random_text_never_raises(self):
		rng = random.Random(99)
		alphabet = "abc XYZ\n\t\x00\U0001f600é‮-_.:"
		for _ in range(500):
			t = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 300)))
			msg, code = M.friendly_run_error(t)
			self.assertIn(code, (None, "missing_api_key"))
			self.assertEqual(msg, KEY_MSG if code else t)


if __name__ == "__main__":
	unittest.main()


class TestHufInferenceDisconnectedError(unittest.TestCase):
	def test_missing_huf_inference_key_asks_for_reconnect(self):
		msg, code = M.friendly_run_error("Password not found for AI Provider HUF Inference api_key")
		self.assertEqual(code, "huf_inference_disconnected")
		self.assertEqual(msg, M.HUF_INFERENCE_DISCONNECTED_MESSAGE)
		self.assertIn("Reconnect", msg)
