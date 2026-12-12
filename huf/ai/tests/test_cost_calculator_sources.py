# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Tests for calculate_cost_detailed / CostAccumulator / get_effective_pricing.

Pure python: frappe is a stub and litellm is replaced by a fake module placed in
``sys.modules`` for the duration of each test.
"""

import os
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "testing"))
import _stub_env  # noqa: E402

_stub_env.install()

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from huf.ai import cost_calculator as cc  # noqa: E402
from huf.ai.cost_calculator import lookup as cc_lookup  # noqa: E402

# $/token; 1M tokens => input 2.0, output 10.0, cache read 0.5, cache write 2.5
KNOWN = {
    "input_cost_per_token": 2e-6,
    "output_cost_per_token": 10e-6,
    "cache_read_input_token_cost": 0.5e-6,
    "cache_creation_input_token_cost": 2.5e-6,
}


def fake_litellm(model_cost=None, completion_cost=None, cost_per_token=None, version="1.2.3"):
    mod = types.ModuleType("litellm")
    mod.__version__ = version
    mod.model_cost = model_cost if model_cost is not None else {"openai/gpt-x": KNOWN}
    mod.completion_cost = completion_cost or MagicMock(side_effect=Exception("no response cost"))

    def _cpt(model, prompt_tokens=0, completion_tokens=0, cache_read_input_tokens=0,
             cache_creation_input_tokens=0, **kw):
        e = mod.model_cost[model]
        base = prompt_tokens - cache_read_input_tokens - cache_creation_input_tokens
        p = (base * e["input_cost_per_token"]
             + cache_read_input_tokens * e["cache_read_input_token_cost"]
             + cache_creation_input_tokens * e["cache_creation_input_token_cost"])
        return p, completion_tokens * e["output_cost_per_token"]

    mod.cost_per_token = cost_per_token or MagicMock(side_effect=_cpt)
    return mod


def custom(input_price=1.0, output_price=2.0, read=None, write=None):
    return {
        "input_cost_per_1m_tokens": input_price,
        "output_cost_per_1m_tokens": output_price,
        "cached_input_cost_per_1m_tokens": read,
        "cached_input_write_cost_per_1m_tokens": write,
    }


class Base(unittest.TestCase):
    def run_detailed(self, *, litellm_mod=None, pricing=None, local=False, **kwargs):
        litellm_mod = litellm_mod or fake_litellm()
        kwargs.setdefault("model_name", "gpt-x")
        kwargs.setdefault("input_tokens", 1000)
        kwargs.setdefault("output_tokens", 500)
        kwargs.setdefault("litellm_model", "openai/gpt-x")
        with patch.dict(sys.modules, {"litellm": litellm_mod}), \
                patch.object(cc, "get_model_pricing", return_value=pricing), \
                patch.object(cc, "_is_local_model", return_value=local):
            return cc.calculate_cost_detailed(**kwargs)


class TestProviderReported(Base):
    def test_usage_cost_on_response_wins_over_custom(self):
        resp = {"usage": {"cost": 0.0123}, "model": "x"}
        r = self.run_detailed(pricing=custom(), litellm_response=resp)
        self.assertEqual((r.source, r.status, r.cost), ("provider_reported", "calculated", 0.0123))

    def test_provider_zero_is_respected(self):
        r = self.run_detailed(pricing=custom(), provider_cost=0.0)
        self.assertEqual((r.source, r.cost), ("provider_reported", 0.0))

    def test_openrouter_hidden_response_cost(self):
        resp = MagicMock(spec=["usage", "model", "_hidden_params"])
        resp.usage = {}
        resp.model = "m"
        resp._hidden_params = {"custom_llm_provider": "openrouter", "response_cost": 0.5}
        self.assertEqual(self.run_detailed(litellm_response=resp).cost, 0.5)

    def test_hidden_response_cost_ignored_for_other_providers(self):
        resp = {"usage": {}, "_hidden_params": {"custom_llm_provider": "openai", "response_cost": 9.9}}
        self.assertEqual(cc.extract_provider_cost(resp), None)


class TestCustom(Base):
    def test_cache_read_and_write_arithmetic(self):
        r = self.run_detailed(
            pricing=custom(1.0, 2.0, read=0.1, write=1.25),
            input_tokens=1_000_000, output_tokens=1_000_000,
            cached_tokens=400_000, cache_creation_tokens=100_000,
        )
        # 500k*1.0 + 400k*0.1 + 100k*1.25 + 1M*2.0 = 0.5+0.04+0.125+2.0
        self.assertEqual(r.source, "custom")
        self.assertAlmostEqual(r.cost, 2.665)
        self.assertEqual(r.rates, {"input": 1.0, "output": 2.0, "cache_read": 0.1, "cache_write": 1.25})

    def test_cached_price_none_bills_at_input_rate(self):
        r = self.run_detailed(pricing=custom(1.0, 2.0, read=None),
                              input_tokens=1_000_000, output_tokens=0, cached_tokens=500_000)
        self.assertAlmostEqual(r.cost, 1.0)
        self.assertEqual(r.rates["cache_read"], 1.0)

    def test_cached_price_zero_is_free(self):
        r = self.run_detailed(pricing=custom(1.0, 2.0, read=0.0),
                              input_tokens=1_000_000, output_tokens=0, cached_tokens=500_000)
        self.assertAlmostEqual(r.cost, 0.5)
        self.assertEqual(r.rates["cache_read"], 0.0)

    def test_blank_write_rate_bills_at_input(self):
        r = self.run_detailed(pricing=custom(1.0, 2.0, write=None))
        self.assertEqual(r.rates["cache_write"], 1.0)

    def test_custom_beats_litellm(self):
        r = self.run_detailed(pricing=custom(1.0, 2.0))
        self.assertEqual(r.source, "custom")
        self.assertEqual(r.pricing_version, "custom")
        self.assertAlmostEqual(r.cost, 1000 / 1e6 * 1.0 + 500 / 1e6 * 2.0)


class TestLiteLLM(Base):
    def test_no_response_uses_cost_per_token_with_creation_tokens(self):
        mod = fake_litellm()
        r = self.run_detailed(litellm_mod=mod, input_tokens=1000, output_tokens=100,
                              cached_tokens=200, cache_creation_tokens=300)
        expected = 500 * 2e-6 + 200 * 0.5e-6 + 300 * 2.5e-6 + 100 * 10e-6
        self.assertEqual(r.source, "litellm")
        self.assertAlmostEqual(r.cost, expected)
        mod.cost_per_token.assert_called_once()
        kw = mod.cost_per_token.call_args.kwargs
        self.assertEqual(kw["cache_creation_input_tokens"], 300)
        self.assertEqual(kw["cache_read_input_tokens"], 200)
        self.assertEqual(kw["model"], "openai/gpt-x")
        self.assertEqual(r.pricing_version, "litellm==1.2.3")
        self.assertEqual(r.rates, {"input": 2.0, "output": 10.0, "cache_read": 0.5, "cache_write": 2.5})

    def test_response_path_uses_completion_cost(self):
        mod = fake_litellm(completion_cost=MagicMock(return_value=0.042))
        r = self.run_detailed(litellm_mod=mod, litellm_response={"usage": {}, "model": "openai/gpt-x"})
        self.assertEqual((r.source, r.cost), ("litellm", 0.042))

    def test_known_model_with_zero_cost_is_calculated_zero(self):
        free = {"input_cost_per_token": 0.0, "output_cost_per_token": 0.0}
        mod = fake_litellm(model_cost={"openai/free": {**free, "cache_read_input_token_cost": 0.0,
                                                       "cache_creation_input_token_cost": 0.0}},
                           completion_cost=MagicMock(return_value=0.0))
        r = self.run_detailed(litellm_mod=mod, litellm_model="openai/free", model_name="free",
                              litellm_response={"usage": {}, "model": "openai/free"})
        self.assertEqual((r.source, r.status, r.cost), ("litellm", "calculated", 0.0))

    def test_unknown_model_is_unavailable_not_free(self):
        r = self.run_detailed(model_name="nope", litellm_model="openai/nope")
        self.assertIsNone(r.cost)
        self.assertEqual((r.source, r.status), ("unknown", "unavailable"))

    def test_ollama_is_local_no_pricing(self):
        r = self.run_detailed(model_name="llama", litellm_model="ollama_chat/llama", local=True)
        self.assertEqual((r.source, r.status, r.cost), ("local_no_pricing", "calculated", 0.0))

    def test_all_steps_raise_is_failed(self):
        boom = MagicMock(side_effect=RuntimeError("boom"))
        mod = fake_litellm()
        mod.cost_per_token = boom
        with patch.dict(sys.modules, {"litellm": mod}), \
                patch.object(cc, "get_model_pricing", side_effect=RuntimeError("db")), \
                patch.object(cc, "_is_local_model", side_effect=RuntimeError("local")), \
                patch.object(cc, "extract_provider_cost", side_effect=RuntimeError("prov")):
            r = cc.calculate_cost_detailed("gpt-x", 10, 10, litellm_model="openai/gpt-x")
        self.assertIsNone(r.cost)
        self.assertEqual(r.status, "failed")
        self.assertTrue(r.error)


class TestLegacyWrapper(Base):
    def test_returns_float_and_str(self):
        with patch.dict(sys.modules, {"litellm": fake_litellm()}), \
                patch.object(cc, "get_model_pricing", return_value=custom()), \
                patch.object(cc, "_is_local_model", return_value=False):
            cost, source = cc.calculate_cost("gpt-x", 1000, 500)
        self.assertIsInstance(cost, float)
        self.assertEqual(source, "custom")

    def test_unpriced_returns_zero_unknown(self):
        with patch.dict(sys.modules, {"litellm": fake_litellm()}), \
                patch.object(cc, "get_model_pricing", return_value=None), \
                patch.object(cc, "_is_local_model", return_value=False):
            self.assertEqual(cc.calculate_cost("nope", 10, 10), (0.0, "unknown"))


class TestAccumulatorAndSnapshot(unittest.TestCase):
    def _r(self, cost, source="litellm", status="calculated"):
        return cc.CostResult(cost=cost, source=source, status=status,
                             rates={"input": 1.0, "output": 2.0, "cache_read": 1.0, "cache_write": 1.0},
                             pricing_version="litellm==1")

    def test_sum_and_single_source(self):
        acc = cc.CostAccumulator()
        acc.add(self._r(0.1), 10, 5)
        acc.add(self._r(0.2), 20, 5, 3, 2)
        out = acc.finalize()
        self.assertAlmostEqual(out["cost"], 0.3)
        self.assertEqual((out["source"], out["status"]), ("litellm", "calculated"))
        snap = out["snapshot"]
        self.assertEqual(snap["schema_version"], 1)
        self.assertEqual(snap["tokens"], {"input": 30, "cached": 3, "cache_creation": 2, "output": 10})
        self.assertEqual(len(snap["rounds"]), 2)

    def test_mixed_source(self):
        acc = cc.CostAccumulator()
        acc.add(self._r(0.1, "custom"))
        acc.add(self._r(0.1, "provider_reported"))
        out = acc.finalize()
        self.assertEqual(out["source"], "mixed")
        self.assertEqual(out["snapshot"]["rates"]["input"], None)

    def test_unpriced_round_marks_unavailable_but_keeps_priced_sum(self):
        acc = cc.CostAccumulator()
        acc.add(self._r(0.1))
        acc.add(self._r(None, "unknown", "unavailable"))
        out = acc.finalize()
        self.assertAlmostEqual(out["cost"], 0.1)
        self.assertEqual(out["status"], "unavailable")
        self.assertEqual(out["snapshot"]["rounds"][1], {"source": "unknown", "cost": None})

    def test_all_unpriced_cost_none(self):
        acc = cc.CostAccumulator()
        acc.add(self._r(None, "unknown", "failed"))
        out = acc.finalize()
        self.assertIsNone(out["cost"])
        self.assertEqual((out["source"], out["status"]), ("unknown", "failed"))


class TestResolveRunCost(Base):
    def test_trusts_provider_status(self):
        payload = {"cost": 0.5, "cost_source": "custom", "cost_status": "calculated", "cost_snapshot": {"a": 1}}
        out = cc.resolve_run_cost(payload, "gpt-x", None, 1, 1)
        self.assertEqual((out["cost"], out["source"], out["status"]), (0.5, "custom", "calculated"))
        self.assertEqual(out["snapshot_json"], '{"a": 1}')

    def test_unpriced_provider_payload_keeps_none(self):
        payload = {"cost": None, "cost_source": "unknown", "cost_status": "unavailable"}
        out = cc.resolve_run_cost(payload, "gpt-x", None, 1, 1)
        self.assertIsNone(out["cost"])
        self.assertEqual(out["status"], "unavailable")

    def test_legacy_payload_priced_here_zero_not_repriced_as_free(self):
        with patch.dict(sys.modules, {"litellm": fake_litellm()}), \
                patch.object(cc, "get_model_pricing", return_value=None), \
                patch.object(cc, "_is_local_model", return_value=False):
            out = cc.resolve_run_cost({"cost": 0.0}, "nope", "openai/nope", 10, 10)
        self.assertIsNone(out["cost"])
        self.assertEqual((out["source"], out["status"]), ("unknown", "unavailable"))


class TestGetEffectivePricing(unittest.TestCase):
    def _call(self, pricing, mod, local=False):
        from huf.huf.doctype.ai_model import ai_model

        frappe_mod = MagicMock()
        frappe_mod.db.get_value.return_value = None
        with patch.dict(sys.modules, {"litellm": mod}), \
                patch.object(cc, "get_model_pricing", return_value=pricing), \
                patch.object(cc, "_is_local_model", return_value=local), \
                patch.object(ai_model, "frappe", frappe_mod):
            return ai_model.get_effective_pricing("openai/gpt-x")

    def test_custom_overrides_litellm(self):
        out = self._call(custom(1.0, 2.0, read=0.1), fake_litellm())
        self.assertEqual(out["source"], "custom")
        self.assertTrue(out["custom_overrides_litellm"])
        self.assertEqual(out["rates"]["cache_read"], 0.1)
        self.assertEqual(out["litellm_rates"]["input"], 2.0)
        self.assertEqual(out["pricing_version"], "custom")
        self.assertEqual(out["litellm_version"], "1.2.3")

    def test_litellm_only(self):
        out = self._call(None, fake_litellm())
        self.assertEqual(out["source"], "litellm")
        self.assertFalse(out["custom_overrides_litellm"])
        self.assertEqual(out["rates"], out["litellm_rates"])
        self.assertEqual(out["pricing_version"], "litellm==1.2.3")

    def test_none_when_unknown(self):
        out = self._call(None, fake_litellm(model_cost={}))
        self.assertEqual(out["source"], "none")
        self.assertIsNone(out["litellm_rates"])
        self.assertEqual(out["rates"], {"input": None, "output": None, "cache_read": None, "cache_write": None})

    def test_local(self):
        out = self._call(None, fake_litellm(model_cost={}), local=True)
        self.assertEqual(out["source"], "local_no_pricing")


if __name__ == "__main__":
    unittest.main()


class TestCustomPricingLoader(unittest.TestCase):
	"""get_model_pricing(): a stored 0 cache-read rate means 'not set', not free.

	Frappe persists an empty Float field as 0, so a user who enables custom
	pricing and fills only input/output must not get cache hits billed at $0.
	"""

	def _load(self, row):
		fake = MagicMock()
		fake.cache.return_value.get_value.return_value = None
		fake.db.get_value.return_value = row
		with patch.object(cc_lookup, "frappe", fake):
			return cc.get_model_pricing("m")

	def test_zero_cache_rates_fall_back_to_input(self):
		row = dict(
			use_custom_pricing=1,
			input_cost_per_1m_tokens=1.0,
			output_cost_per_1m_tokens=2.0,
			cached_input_cost_per_1m_tokens=0.0,
			cached_input_write_cost_per_1m_tokens=0.0,
		)
		pricing = self._load(row)
		self.assertIsNone(pricing["cached_input_cost_per_1m_tokens"])
		rates = cc.get_custom_rates(pricing)
		self.assertEqual(rates["cache_read"], 1.0)
		self.assertEqual(rates["cache_write"], 1.0)
		# 4096 of 4197 input tokens cached + 6 output, all at input rate
		cost = cc._calculate_from_custom_pricing(pricing, input_tokens=4197, output_tokens=6, cached_tokens=4096)
		self.assertAlmostEqual(cost, 4197 * 1e-6 + 6 * 2e-6)
