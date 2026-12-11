"""F5: models the provider API does not serve must not be seeded."""

import unittest

from huf.ai.model_catalogue import MODELS, RETIRED


class TestUnservedModelsHidden(unittest.TestCase):
	def test_openai_gpt_oss_not_seeded(self):
		seeded = {(m["provider"], m["model_name"]) for m in MODELS}
		for name in ("gpt-oss-20b", "gpt-oss-120b"):
			self.assertNotIn(("OpenAI", name), seeded)

	def test_openai_gpt_oss_retired_to_seeded_replacement(self):
		seeded = {(m["provider"], m["model_name"]) for m in MODELS}
		for name in ("gpt-oss-20b", "gpt-oss-120b"):
			provider, repl = RETIRED[name]
			self.assertEqual(provider, "OpenAI")
			self.assertIn((provider, repl), seeded)
