# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""run() integration of the opt-in provider circuit breaker (fake clock/cache, mocked litellm)."""

import asyncio
from unittest.mock import MagicMock, patch

from frappe.tests import IntegrationTestCase

from huf.ai.providers import litellm as litellm_module
from huf.ai.resilience import provider as resilience
from huf.ai.providers.litellm import ProviderUnavailableError, run
from huf.ai.tests.test_provider_error_contract import _make_agent, _make_provider_doc, _run_patches
from huf.ai.tests.test_provider_resilience import Clock, FakeCache


class TestBreakerWiring(IntegrationTestCase):
	def setUp(self):
		self.cache = FakeCache()
		self.clock = Clock()
		conf = {"huf_llm_breaker_enabled": 1, "huf_llm_breaker_threshold": 2}
		for p in (
			patch.object(resilience, "_conf", side_effect=lambda n, d: conf.get(n, d)),
			patch.object(resilience, "_clock", self.clock),
			patch.object(resilience, "_cache", return_value=self.cache),
		):
			p.start()
			self.addCleanup(p.stop)

	def _run(self, completion_mock):
		patches = _run_patches(_make_provider_doc(), completion_mock)
		for p in patches:
			p.start()
		try:
			return asyncio.run(run(_make_agent(), "hi", "Ollama", "gpt-oss:20b", context={}))
		finally:
			for p in patches:
				p.stop()

	def test_opens_after_threshold_then_refuses_without_calling_provider(self):
		boom = litellm_module.InternalServerError("boom", llm_provider="ollama", model="m")
		failing = MagicMock(side_effect=boom)
		with patch.object(resilience, "max_attempts", return_value=1):
			for _ in range(2):
				with self.assertRaises(ProviderUnavailableError) as ctx:
					self._run(failing)
				self.assertEqual(ctx.exception.kind, "server_error")
			calls_before = failing.call_count
			with self.assertRaises(ProviderUnavailableError) as ctx:
				self._run(failing)
		self.assertEqual(ctx.exception.kind, "circuit_open")
		self.assertEqual(failing.call_count, calls_before)
		self.assertIn("try again", ctx.exception.public_message)

	def test_disabled_by_default_never_blocks(self):
		with patch.object(resilience, "_conf", side_effect=lambda n, d: d):
			self.assertEqual(resilience.remaining_open_seconds("Ollama", "x"), 0)
