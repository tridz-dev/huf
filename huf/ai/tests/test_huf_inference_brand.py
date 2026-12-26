"""HUF Inference brand: registration and model-name normalization."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from huf.ai.providers.litellm import _normalize_model_name

_PROVIDER_JSON = Path(__file__).resolve().parents[2] / "huf" / "doctype" / "ai_provider" / "ai_provider.json"


class TestHufInferenceBrand(unittest.TestCase):
	def test_prefixed_model_routes_through_openai(self):
		self.assertEqual(
			_normalize_model_name("anthropic/claude-sonnet-4-5", "HUF Inference", "huf-inference"),
			"openai/anthropic/claude-sonnet-4-5",
		)

	def test_bare_model_routes_through_openai(self):
		self.assertEqual(_normalize_model_name("gpt-5", "HUF Inference", "huf-inference"), "openai/gpt-5")

	def test_existing_brands_unchanged(self):
		self.assertEqual(_normalize_model_name("gpt-4o", "OpenAI", "openai"), "openai/gpt-4o")
		self.assertEqual(_normalize_model_name("claude-x", "Anthropic", "anthropic"), "anthropic/claude-x")
		self.assertEqual(_normalize_model_name("openai/gpt-4o", "OpenAI", "openai"), "openai/gpt-4o")
		self.assertEqual(_normalize_model_name("mistralai/m", "OpenRouter", "openrouter"), "openrouter/mistralai/m")
		self.assertEqual(_normalize_model_name("llama3", "Ollama", "ollama"), "ollama_chat/llama3")

	def test_brand_listed_first_everywhere(self):
		root = Path(__file__).resolve().parents[3]
		for rel in ("huf/ai/provider_brands.json", "frontend/src/data/provider-brands.json"):
			brands = json.loads((root / rel).read_text())
			self.assertEqual(brands[0]["id"], "huf-inference", rel)
		fields = json.loads(_PROVIDER_JSON.read_text())["fields"]
		options = next(f for f in fields if f["fieldname"] == "provider_brand")["options"].split("\n")
		self.assertEqual(options[0], "huf-inference")
