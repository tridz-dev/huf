"""The LLM client must call the gateway's OpenAI-compatible /v1 root."""

from __future__ import annotations

import unittest

from huf.ai.providers.litellm import _resolve_api_base


class TestResolveApiBase(unittest.TestCase):
	def test_huf_inference_gets_v1_suffix(self):
		doc = {"provider_brand": "huf-inference", "api_base_url": "https://inference.huf.ai"}
		self.assertEqual(_resolve_api_base(doc), "https://inference.huf.ai/v1")

	def test_trailing_slash_and_existing_v1_are_not_doubled(self):
		for url in ("http://localhost:18080/", "http://localhost:18080/v1", "http://localhost:18080/v1/"):
			doc = {"provider_brand": "huf-inference", "api_base_url": url}
			self.assertEqual(_resolve_api_base(doc), "http://localhost:18080/v1")

	def test_other_brands_unchanged(self):
		doc = {"provider_brand": "openai", "api_base_url": "https://example.test"}
		self.assertEqual(_resolve_api_base(doc), "https://example.test")
