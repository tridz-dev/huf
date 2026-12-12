# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Negotiated discounts: precedence, validity, Percent vs rates, batch, provider-reported, snapshot.

Pure python: frappe is stubbed, litellm replaced, provider config injected.
"""

import json
import os
import sys
import unittest
from datetime import date, datetime
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "testing"))
import _stub_env  # noqa: E402

_stub_env.install()

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from huf.ai import cost_calculator as cc  # noqa: E402
from huf.ai.cost_calculator import discounts  # noqa: E402
from huf.ai.tests.test_cost_calculator_sources import custom, fake_litellm  # noqa: E402

META = {"price_source": "Automatic", "provider": "OpenAI", "brand": "openai"}


def pct_row(percent, ai_model=None, **kw):
	return {"discount_type": "Percent", "percent": percent, "ai_model": ai_model,
		"rule_ref": f"OpenAI/row-{percent}-{ai_model}", "level": "row", **kw}


def config(header=None, rows=(), flag=False):
	return {"apply_to_provider_reported": flag, "header": header, "rows": list(rows)}


def header_pct(percent, **kw):
	return {"type": "percent", "percent": percent, "rule_ref": "OpenAI", "level": "provider_header", **kw}


def row_rule(percent, ai_model=None, **kw):
	return {"type": "percent", "percent": percent, "rule_ref": f"OpenAI/r{percent}", "level": "row",
		"ai_model": ai_model, **kw}


class TestSelectRule(unittest.TestCase):
	def test_model_row_beats_provider_row_beats_header(self):
		cfg = config(header=header_pct(5), rows=[row_rule(10), row_rule(20, "gpt-x")])
		self.assertEqual(discounts.select_rule(cfg, "gpt-x", "2026-12-12")["percent"], 20)
		self.assertEqual(discounts.select_rule(cfg, "other", "2026-12-12")["percent"], 10)
		self.assertEqual(discounts.select_rule(config(header=header_pct(5)), "gpt-x", "2026-12-12")["percent"], 5)

	def test_no_stacking_first_match_wins(self):
		cfg = config(rows=[row_rule(10), row_rule(30)])
		self.assertEqual(discounts.select_rule(cfg, "m", "2026-12-12")["percent"], 10)

	def test_validity_window(self):
		rule = row_rule(10, valid_from="2026-12-01", valid_to="2026-12-31")
		cfg = config(rows=[rule])
		self.assertIsNotNone(discounts.select_rule(cfg, "m", "2026-12-12"))
		self.assertIsNone(discounts.select_rule(cfg, "m", "2026-11-30"))
		self.assertIsNone(discounts.select_rule(cfg, "m", "2027-01-01"))

	def test_expired_model_row_falls_back_to_provider_row(self):
		cfg = config(rows=[row_rule(40, "gpt-x", valid_to="2026-01-01"), row_rule(10)])
		self.assertEqual(discounts.select_rule(cfg, "gpt-x", "2026-12-12")["percent"], 10)

	def test_none_config(self):
		self.assertIsNone(discounts.select_rule(None, "m", "2026-12-12"))

	def test_row_conversion(self):
		rule = discounts._row_to_rule(
			{"discount_type": "Negotiated rates", "input_per_1m": 1.5, "output_per_1m": 0, "ai_model": None}, "OpenAI/r1", "row")
		self.assertEqual(rule["type"], "rates")
		self.assertEqual(rule["rates"], {"input": 1.5, "output": None, "cache_read": None, "cache_write": None})


class Base(unittest.TestCase):
	def price(self, cfg, *, pricing=None, meta=META, **kwargs):
		kwargs.setdefault("model_name", "gpt-x")
		kwargs.setdefault("input_tokens", 1_000_000)
		kwargs.setdefault("output_tokens", 1_000_000)
		kwargs.setdefault("litellm_model", "openai/gpt-x")
		with patch.dict(sys.modules, {"litellm": fake_litellm()}), \
				patch.object(cc, "get_model_pricing", return_value=pricing), \
				patch.object(cc, "get_model_price_meta", return_value=meta), \
				patch.object(cc, "_is_local_model", return_value=kwargs.pop("local", False)), \
				patch.object(discounts, "_load_config", return_value=cfg):
			return cc.calculate_cost_detailed(**kwargs)


class TestPercent(Base):
	def test_no_rule_is_unchanged(self):
		r = self.price(None, pricing=custom(1.0, 2.0))
		self.assertAlmostEqual(r.cost, 3.0)
		self.assertEqual(r.discount, {"applied": False})
		self.assertAlmostEqual(r.list_cost, 3.0)

	def test_percent_20_net_is_80_percent_of_list(self):
		r = self.price(config(rows=[row_rule(20)]))
		self.assertAlmostEqual(r.cost, 9.6)
		self.assertAlmostEqual(r.list_cost, 12.0)
		self.assertTrue(r.discount["applied"])
		self.assertEqual(r.discount["type"], "percent")
		self.assertEqual(r.discount["rule_ref"], "OpenAI/r20")
		self.assertAlmostEqual(r.discount["net_cost"], 9.6)
		self.assertAlmostEqual(r.discount["list_cost"], 12.0)

	def test_applied_after_source_selection_litellm(self):
		r = self.price(config(header=header_pct(50)))
		self.assertEqual(r.source, "litellm")
		self.assertAlmostEqual(r.cost, (2.0 + 10.0) * 0.5)

	def test_batch_then_percent_is_multiplicative(self):
		r = self.price(config(rows=[row_rule(20)]), batch_factor=0.5)
		self.assertAlmostEqual(r.cost, 12.0 * 0.5 * 0.8)
		self.assertAlmostEqual(r.list_cost, 6.0)

	def test_batch_without_rule(self):
		r = self.price(None, pricing=custom(1.0, 2.0), batch_factor=0.5)
		self.assertAlmostEqual(r.cost, 1.5)

	def test_model_without_provider_skips(self):
		r = self.price(config(rows=[row_rule(20)]), meta={"price_source": "Automatic"})
		self.assertFalse(r.discount["applied"])
		self.assertAlmostEqual(r.cost, 12.0)


class TestNegotiatedRates(Base):
	def rule(self, **rates):
		return {"type": "rates", "rule_ref": "OpenAI/rr", "level": "row", "ai_model": None,
			"rates": {"input": None, "output": None, "cache_read": None, "cache_write": None, **rates}}

	def test_rates_recompute_tokens(self):
		r = self.price(config(rows=[self.rule(input=0.5, output=1.0)]))
		self.assertAlmostEqual(r.cost, 1.5)
		self.assertAlmostEqual(r.list_cost, 12.0)
		self.assertEqual(r.discount["type"], "rates")
		self.assertEqual(r.discount["rates"]["input"], 0.5)

	def test_blank_rates_fall_back_to_list(self):
		r = self.price(config(rows=[self.rule(input=0.5)]))
		self.assertAlmostEqual(r.cost, 0.5 + 10.0)

	def test_rates_with_cache(self):
		r = self.price(config(rows=[self.rule(input=1.0, output=1.0, cache_read=0.1)]),
			cached_tokens=500_000)
		self.assertAlmostEqual(r.cost, 0.5 * 1.0 + 0.5 * 0.1 + 1.0)

	def test_batch_halves_negotiated_standard_rates(self):
		r = self.price(config(rows=[self.rule(input=0.5, output=1.0)]), batch_factor=0.5)
		self.assertAlmostEqual(r.cost, 1.5 * 0.5)


class TestCustomPriceNotDiscounted(Base):
	"""A custom price is the user's net price: provider discounts are never applied on top."""

	def test_percent_not_applied_to_custom(self):
		r = self.price(config(rows=[row_rule(20)]), pricing=custom(1.0, 2.0))
		self.assertEqual(r.source, "custom")
		self.assertAlmostEqual(r.cost, 3.0)
		self.assertEqual(r.discount, {"applied": False})
		self.assertAlmostEqual(r.list_cost, 3.0)

	def test_rates_not_applied_to_custom(self):
		rule = {"type": "rates", "rule_ref": "OpenAI/rr", "level": "row", "ai_model": None,
			"rates": {"input": 0.1, "output": 0.1, "cache_read": None, "cache_write": None}}
		r = self.price(config(rows=[rule]), pricing=custom(1.0, 2.0))
		self.assertAlmostEqual(r.cost, 3.0)
		self.assertFalse(r.discount["applied"])

	def test_batch_factor_still_applies_to_custom(self):
		r = self.price(config(rows=[row_rule(20)]), pricing=custom(1.0, 2.0), batch_factor=0.5)
		self.assertAlmostEqual(r.cost, 1.5)
		self.assertFalse(r.discount["applied"])


class TestPricedOn(Base):
	"""The rule is chosen by the date the work was priced, not by today."""

	CFG = config(rows=[row_rule(20, valid_from="2026-06-01", valid_to="2026-06-30")])

	def test_rule_valid_on_priced_on_date_applies(self):
		r = self.price(self.CFG, priced_on="2026-06-15")
		self.assertAlmostEqual(r.cost, 9.6)

	def test_rule_not_valid_on_priced_on_date_skipped(self):
		for day in ("2026-05-31", date(2026, 7, 1), datetime(2026, 8, 1, 9, 30)):
			r = self.price(self.CFG, priced_on=day)
			self.assertFalse(r.discount["applied"], day)
			self.assertAlmostEqual(r.cost, 12.0)

	def test_default_is_today(self):
		r = self.price(self.CFG)  # the window is long past
		self.assertFalse(r.discount["applied"])

	def test_batch_poll_passes_job_creation_date(self):
		from huf.ai import batch_poll

		seen = {}

		def fake_calc(**kw):
			seen.update(kw)
			return cc.CostResult(cost=1.0, source="litellm")

		results = [{"response": {"usage": {"prompt_tokens": 10, "completion_tokens": 5}}}]
		with patch.object(batch_poll, "calculate_cost_detailed", side_effect=fake_calc):
			batch_poll._estimate_batch_cost("gpt-x", results, priced_on=datetime(2026, 6, 15, 8))
		self.assertEqual(seen["priced_on"], datetime(2026, 6, 15, 8))


class TestSkippedSources(Base):
	def test_local_and_unknown_never_discounted(self):
		cfg = config(rows=[row_rule(50)])
		local = self.price(cfg, local=True, litellm_model="ollama/x", model_name="x")
		self.assertEqual(local.source, "local_no_pricing")
		self.assertFalse(local.discount["applied"])
		with patch.dict(sys.modules, {"litellm": fake_litellm(model_cost={})}), \
				patch.object(cc, "get_model_pricing", return_value=None), \
				patch.object(cc, "get_model_price_meta", return_value=META), \
				patch.object(cc, "_is_local_model", return_value=False), \
				patch.object(discounts, "_load_config", return_value=cfg):
			unk = cc.calculate_cost_detailed("nope", 10, 10)
		self.assertIsNone(unk.cost)
		self.assertEqual(unk.discount, {"applied": False})

	def test_provider_reported_skipped_by_default(self):
		r = self.price(config(rows=[row_rule(50)]), provider_cost=1.0)
		self.assertEqual(r.source, "provider_reported")
		self.assertAlmostEqual(r.cost, 1.0)
		self.assertFalse(r.discount["applied"])

	def test_provider_reported_discounted_with_flag(self):
		r = self.price(config(rows=[row_rule(50)], flag=True), provider_cost=1.0)
		self.assertAlmostEqual(r.cost, 0.5)
		self.assertAlmostEqual(r.list_cost, 1.0)

	def test_provider_reported_with_flag_and_batch_not_halved(self):
		r = self.price(config(rows=[row_rule(50)], flag=True), provider_cost=1.0, batch_factor=0.5)
		self.assertAlmostEqual(r.cost, 0.5)


class TestSnapshotAndProvenance(Base):
	def snapshot(self, result):
		acc = cc.CostAccumulator()
		acc.add(result, 1_000_000, 1_000_000)
		return json.loads(json.dumps(acc.finalize()["snapshot"])), acc.finalize()

	def test_snapshot_discount_block_and_list_cost(self):
		r = self.price(config(rows=[row_rule(20)]))
		snap, out = self.snapshot(r)
		self.assertAlmostEqual(out["cost"], 9.6)
		self.assertAlmostEqual(snap["list_cost"], 12.0)
		self.assertTrue(snap["discount"]["applied"])
		self.assertAlmostEqual(snap["discount"]["net_cost"], 9.6)
		self.assertEqual(snap["price_list"], "LiteLLM")
		self.assertIn("LiteLLM", snap["resolution_path"])
		for key in ("price_list_synced_at", "resolution_path", "discount", "price_list"):
			self.assertIn(key, snap)

	def test_snapshot_not_applied(self):
		snap, _ = self.snapshot(self.price(None, pricing=custom(1.0, 2.0)))
		self.assertEqual(snap["discount"], {"applied": False})
		self.assertAlmostEqual(snap["list_cost"], 3.0)

	def test_accumulator_mixed_rounds(self):
		a = self.price(config(rows=[row_rule(20)]))
		b = self.price(None)
		acc = cc.CostAccumulator()
		acc.add(a, 1, 1)
		acc.add(b, 1, 1)
		out = acc.finalize()
		self.assertAlmostEqual(out["cost"], 9.6 + 12.0)
		self.assertAlmostEqual(out["snapshot"]["list_cost"], 24.0)
		self.assertTrue(out["snapshot"]["discount"]["applied"])

	def test_resolution_path_text(self):
		self.assertEqual(cc.describe_resolution_path("Automatic", "genai_prices", True), "Automatic -> genai-prices (fresh)")
		self.assertIn("stale", cc.describe_resolution_path("Automatic", "litellm", False))
		self.assertEqual(cc.describe_resolution_path("LiteLLM", "litellm"), "Price Source LiteLLM -> LiteLLM")
		self.assertEqual(cc.describe_resolution_path("Custom", "custom"), "Custom price")

	def test_discount_failure_keeps_list_price(self):
		with patch.object(discounts, "resolve_discount", side_effect=RuntimeError("boom")):
			r = self.price(config(rows=[row_rule(20)]), pricing=custom(1.0, 2.0))
		self.assertAlmostEqual(r.cost, 3.0)
		self.assertEqual(r.discount, {"applied": False})


class TestOldRunsUntouched(unittest.TestCase):
	def test_discount_code_never_writes_agent_run(self):
		src = open(os.path.join(os.path.dirname(discounts.__file__), "discounts.py")).read()
		self.assertNotIn("Agent Run", src)
		self.assertNotIn("db.set_value", src)
		self.assertNotIn("db.delete", src)
		self.assertNotIn("db.sql", src)


if __name__ == "__main__":
	unittest.main()
