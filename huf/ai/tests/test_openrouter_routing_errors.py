# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""OpenRouter routing and error wording.

Run standalone (no bench) from the repo root:
    PYTHONPATH=. python3 huf/ai/tests/test_openrouter_routing_errors.py -v
"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "testing"))
import _stub_env  # noqa: E402

_stub_env.install()

from huf.ai.providers.errors import ProviderError, classify_status, classify_text  # noqa: E402
from huf.ai.providers.litellm import _normalize_model_name  # noqa: E402
from huf.ai.providers.unavailable import _sanitize_provider_error_message  # noqa: E402


class TestOpenRouterRouting(unittest.TestCase):
	def test_provider_named_openrouter_prefixes(self):
		self.assertEqual(
			_normalize_model_name("mistralai/mistral-small-2603", "OpenRouter", brand="openrouter"),
			"openrouter/mistralai/mistral-small-2603",
		)

	def test_provider_with_other_name_but_openrouter_brand_prefixes(self):
		# "mistralai/..." must not be read as a LiteLLM provider prefix.
		self.assertEqual(
			_normalize_model_name("mistralai/mistral-large-4-0", "OrTeam", brand="openrouter"),
			"openrouter/mistralai/mistral-large-4-0",
		)
		self.assertEqual(
			_normalize_model_name("openai/gpt-oss-20b", "TeamRouter", brand="OpenRouter"),
			"openrouter/openai/gpt-oss-20b",
		)

	def test_already_prefixed_is_kept(self):
		self.assertEqual(
			_normalize_model_name("openrouter/openai/gpt-oss-20b", "OrTeam", brand="openrouter"),
			"openrouter/openai/gpt-oss-20b",
		)

	def test_other_brands_with_slash_unchanged(self):
		self.assertEqual(_normalize_model_name("groq/llama-3.3-70b", "Groq", brand="groq"), "groq/llama-3.3-70b")


class TestOpenRouterErrors(unittest.TestCase):
	INVALID = "litellm.BadRequestError: OpenrouterException - nonexistent/model-x is not a valid model ID"
	NO_CREDIT = ("litellm.APIError: APIError: OpenrouterException - This request requires more credits, "
		"or fewer max_tokens. You requested up to 131072 tokens, but can only afford 54812.")

	def test_invalid_model_id_is_model_not_found(self):
		self.assertEqual(classify_status(400, self.INVALID), "model_not_found")
		self.assertEqual(classify_text(self.INVALID), "model_not_found")
		self.assertEqual(ProviderError.from_http(400, self.INVALID, "OpenRouter").kind, "model_not_found")

	def test_generic_400_stays_bad_request(self):
		self.assertEqual(classify_status(400, "BadRequestError: messages must not be empty"), "bad_request")

	def test_not_enough_credits_is_quota_without_status(self):
		self.assertEqual(classify_text(self.NO_CREDIT), "quota_exceeded")

	def test_public_messages_are_specific(self):
		msg = _sanitize_provider_error_message(self.INVALID, "openrouter/nonexistent/model-x", "OpenRouter", 400)
		self.assertIn("was not found", msg)
		self.assertNotIn("OpenrouterException", msg)
		msg = _sanitize_provider_error_message(self.NO_CREDIT, "openrouter/x/y", "OpenRouter", None)
		self.assertIn("out of quota or credit", msg)


class TestProviderExtraHeaders(unittest.TestCase):
	def _doc(self, raw):
		return {"extra_headers": raw}

	def test_resolve_headers(self):
		from huf.ai.providers.litellm import _apply_provider_headers, _resolve_extra_headers

		self.assertEqual(_resolve_extra_headers(self._doc('{"x-opencode-session": "huf", "n": 3}')),
			{"x-opencode-session": "huf", "n": "3"})
		self.assertEqual(_resolve_extra_headers(self._doc("")), {})
		self.assertEqual(_resolve_extra_headers(self._doc("not json")), {})
		self.assertEqual(_resolve_extra_headers(self._doc("[1, 2]")), {})
		self.assertEqual(_resolve_extra_headers(None), {})
		kwargs = {"extra_headers": {"a": "1"}}
		_apply_provider_headers(kwargs, self._doc('{"b": "2"}'))
		self.assertEqual(kwargs["extra_headers"], {"a": "1", "b": "2"})
		kwargs = {}
		_apply_provider_headers(kwargs, self._doc(""))
		self.assertNotIn("extra_headers", kwargs)

	def test_quota_message_without_provider_has_no_double_the(self):
		from huf.ai.providers.errors import specific_message

		self.assertEqual(specific_message("quota_exceeded", None),
			"The provider account is out of quota or credit: check billing at the provider.")
		self.assertEqual(specific_message("quota_exceeded", "OpenRouter"),
			"The OpenRouter account is out of quota or credit: check billing at the provider.")


class TestHeadersAndBrandWiring(unittest.TestCase):
	ROOT = pathlib.Path(__file__).resolve().parents[2]

	def test_headers_applied_outside_api_base_guard(self):
		import ast

		tree = ast.parse((self.ROOT / "ai/providers/litellm.py").read_text())
		calls = 0
		for node in ast.walk(tree):
			if isinstance(node, ast.If) and "api_base" in ast.dump(node.test) and not node.orelse:
				for inner in ast.walk(node):
					if isinstance(inner, ast.Name) and inner.id == "_apply_provider_headers":
						self.fail(f"_apply_provider_headers inside `if api_base` at line {inner.lineno}")
			if isinstance(node, ast.Name) and node.id == "_apply_provider_headers":
				calls += 1
		self.assertEqual(calls, 4)

	def test_stt_tts_normalization_passes_brand(self):
		import ast

		for rel in ("ai/audio_service.py", "ai/handlers/media.py"):
			tree = ast.parse((self.ROOT / rel).read_text())
			for node in ast.walk(tree):
				if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_normalize_model_name":
					if rel.endswith("audio_service.py") or "tts" in ast.dump(node).lower():
						self.assertIn("brand", [k.arg for k in node.keywords], f"{rel}:{node.lineno}")

	def test_credential_headers_rejected(self):
		from huf.huf.doctype.ai_provider.ai_provider import _is_credential_header

		for name in ("Authorization", "proxy-authorization", "x-goog-api-key", "x-api-key",
			"anthropic-api-key", "Cookie", "X-Auth-Token", "x-secret"):
			self.assertTrue(_is_credential_header(name), name)
		for name in ("x-session", "x-opencode-session", "HTTP-Referer", "X-Title"):
			self.assertFalse(_is_credential_header(name), name)


if __name__ == "__main__":
	unittest.main()
