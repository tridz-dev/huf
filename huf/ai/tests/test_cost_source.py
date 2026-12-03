import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from huf.ai.providers.cost_source import resolve_cost_source  # noqa: E402


class TestCostSource(unittest.TestCase):
	def test_table_calculation_is_not_provider_reported(self):
		self.assertEqual(resolve_cost_source("m", 0.01, _pricing_lookup=lambda m: None), "litellm")

	def test_custom_pricing(self):
		self.assertEqual(resolve_cost_source("m", 0.01, _pricing_lookup=lambda m: {"x": 1}), "custom")

	def test_provider_cost_wins(self):
		self.assertEqual(resolve_cost_source("m", 0.01, provider_cost=0.02), "provider_reported")

	def test_missing_or_zero(self):
		self.assertEqual(resolve_cost_source("m", None), "unknown")
		self.assertEqual(resolve_cost_source("m", 0, _pricing_lookup=lambda m: None), "unknown")
