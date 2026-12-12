"""Deterministic T0 tests: estimate_run_cost token averaging, context-var budget, tool-result classifiers."""

import contextvars
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai import run_budget as rb
from huf.ai.tests.test_det_run_budget_primitives import Base, NOW


class TestEstimateRunCost(Base):
	def setUp(self):
		self.fake = self.use()
		self.calls = []

		def calc(pricing, input_tokens, output_tokens):
			self.calls.append((input_tokens, output_tokens))
			return (input_tokens * 2 + output_tokens * 4) / 1_000_000

		for p in (patch.object(rb, "get_model_pricing", lambda m: {"p": 1}), patch.object(rb, "_calculate_from_custom_pricing", calc)):
			p.start()
			self.addCleanup(p.stop)
		self.agent = SimpleNamespace(name="A", model="m", provider="P")

	def test_default_1000_500_without_history(self):
		self.assertAlmostEqual(rb.estimate_run_cost(self.agent), 0.004)
		self.assertEqual(self.calls, [(1000, 500)])

	def test_history_is_averaged_with_int_truncation(self):
		self.fake.prior_runs = [{"input_tokens": 10, "output_tokens": 1}, {"input_tokens": 15, "output_tokens": 2}]
		rb.estimate_run_cost(self.agent)
		self.assertEqual(self.calls, [(12, 1)])

	def test_zero_or_null_history_keeps_default_per_side(self):
		self.fake.prior_runs = [{"input_tokens": None, "output_tokens": 300}]
		rb.estimate_run_cost(self.agent)
		self.assertEqual(self.calls, [(1000, 300)])

	def test_history_lookup_failure_falls_back_to_defaults(self):
		self.fake.prior_runs = RuntimeError("db down")
		rb.estimate_run_cost(self.agent)
		self.assertEqual(self.calls, [(1000, 500)])

	def test_negative_price_is_clamped_to_zero(self):
		with patch.object(rb, "_calculate_from_custom_pricing", lambda *a, **k: -5):
			self.assertEqual(rb.estimate_run_cost(self.agent), 0.0)

	def test_pricing_error_returns_zero_not_raise(self):
		with patch.object(rb, "_calculate_from_custom_pricing", side_effect=ValueError("bad")):
			self.assertEqual(rb.estimate_run_cost(self.agent), 0.0)

	def test_explicit_model_overrides_agent_model(self):
		seen = []
		with patch.object(rb, "get_model_pricing", lambda m: seen.append(m) or {"p": 1}):
			rb.estimate_run_cost(self.agent, model="other")
		self.assertEqual(seen, ["other"])

	def test_no_pricing_uses_price_map_estimate(self):
		with patch.object(rb, "get_model_pricing", lambda m: None), patch.object(rb, "_estimate_from_litellm_price_map", lambda m, p: 0.07):
			self.assertEqual(rb.estimate_run_cost(self.agent), 0.07)


class TestPriceMap(unittest.TestCase):
	def _est(self, table, model, provider=None):
		fake_litellm = SimpleNamespace(model_cost=table)
		fake_provider = SimpleNamespace(_normalize_model_name=lambda m, p: m.split("/", 1)[-1])
		with patch.dict("sys.modules", {"litellm": fake_litellm, "huf.ai.providers.litellm": fake_provider}):
			return rb._estimate_from_litellm_price_map(model, provider)

	def test_known_model_prices_1000_in_500_out(self):
		got = self._est({"m": {"input_cost_per_token": 1e-6, "output_cost_per_token": 2e-6}}, "m")
		self.assertAlmostEqual(got, 0.002)

	def test_provider_prefix_is_stripped(self):
		self.assertAlmostEqual(self._est({"m": {"input_cost_per_token": 1e-6, "output_cost_per_token": 0}}, "openai/m", "P"), 0.001)

	def test_unknown_model_is_zero(self):
		self.assertEqual(self._est({}, "nope"), 0.0)

	def test_null_prices_are_zero(self):
		self.assertEqual(self._est({"m": {"input_cost_per_token": None, "output_cost_per_token": None}}, "m"), 0.0)


class TestCurrentBudgetContext(Base):
	def setUp(self):
		self.use()
		# isolate the module-level ContextVar
		ctx = contextvars.copy_context()
		self.ctx = ctx

	def test_default_is_unlimited_and_not_stored(self):
		def run():
			self.assertIsNone(rb.peek_current_budget())
			b = rb.get_current_budget()
			self.assertEqual((b.spend_cap_usd, b.current_depth, b.max_turns_ceiling), (0, 0, rb.DEFAULT_MAX_TURNS))
			self.assertEqual(b.deadline_at, NOW + timedelta(seconds=900))
			self.assertIsNone(rb.peek_current_budget())

		self.ctx.run(run)

	def test_set_then_get_same_object_and_context_isolated(self):
		mine = self.budget(spend_cap_usd=3)

		def inner():
			rb.set_current_budget(mine)
			self.assertIs(rb.get_current_budget(), mine)
			self.assertIs(rb.peek_current_budget(), mine)

		self.ctx.run(inner)
		self.assertIsNot(rb.peek_current_budget(), mine)


class TestToolResultClassifiers(unittest.TestCase):
	def test_pending_approval_table(self):
		cases = [
			("plain text", False), ("{not json", False), (None, False), (5, False), ([], False),
			({"approval_required": True}, True), ({"status": "approval_required"}, True),
			('{"approval_required": true}', True),
			({"type": "confirmation_request"}, True), ({"type": "confirmation_request", "state": "PENDING"}, True),
			({"type": "confirmation_request", "state": "approved"}, False),
			({"requires_confirmation": True, "state": "denied"}, False),
			({"approval_required": False}, False),
		]
		for result, want in cases:
			with self.subTest(result=result):
				self.assertIs(rb.tool_result_pending_approval(result), want)

	def test_error_table(self):
		cases = [
			({"isError": True, "message": "bad"}, "bad"), ({"success": False}, "Tool reported failure."),
			({"success": False, "error": "e"}, "e"), ('{"success": false, "error": "j"}', "j"),
			({"ok": False, "status": "failed", "error": "pf"}, "pf"), ({"ok": False, "status": "ERROR"}, "Procedure ended with status ERROR."),
			({"ok": False, "status": "not_applicable"}, None), ({"ok": True}, None), ({"error": "just text"}, None),
			("not json", None), ("{broken", None), (None, None), ([], None),
			({"approval_required": True, "isError": True}, None),
		]
		for result, want in cases:
			with self.subTest(result=result):
				self.assertEqual(rb.tool_result_error(result), want)


if __name__ == "__main__":
	unittest.main()
