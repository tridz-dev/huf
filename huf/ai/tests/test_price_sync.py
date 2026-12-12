# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Tests for the genai-prices sync/matching and the Price Source choice.

Pure python: frappe is stubbed and litellm replaced by a fake module.
"""

import json
import os
import sys
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "testing"))
import _stub_env  # noqa: E402

_stub_env.install()

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from huf.ai import cost_calculator as cc  # noqa: E402
from huf.ai.cost_calculator import lookup as cc_lookup  # noqa: E402
from huf.ai import price_sync  # noqa: E402
from huf.ai.tests.test_cost_calculator_sources import KNOWN, fake_litellm  # noqa: E402

RAW_FEED = [
	{
		"id": "openai",
		"models": [
			{
				"id": "gpt-4o-mini",
				"match": {"or": [{"equals": "gpt-4o-mini"}, {"equals": "gpt-4o-mini-2024-07-18"}]},
				"prices": {"input_mtok": 0.15, "cache_read_mtok": 0.075, "output_mtok": 0.6},
			},
			{"id": "o-series", "match": {"regex": "^o[134]"}, "prices": {"input_mtok": 2, "output_mtok": 8}},
			{"id": "no-input", "match": {"equals": "whisper"}, "prices": {"requests_kcount": 1}},
		],
	},
	{
		"id": "anthropic",
		"models": [
			{
				"id": "claude-haiku-4-5",
				"match": {"starts_with": "claude-haiku-4-5"},
				"prices": {"input_mtok": 1, "cache_write_mtok": 1.25, "cache_read_mtok": 0.1, "output_mtok": 5},
			},
			{
				"id": "claude-sonnet-x",
				"match": {"starts_with": "claude-sonnet-x"},
				"prices": [
					{"prices": {"input_mtok": {"base": 3, "tiers": [{"start": 200000, "price": 6}]}, "output_mtok": 15}},
					{"constraint": {"start_date": "2026-03-13"}, "prices": {"input_mtok": 3.5, "output_mtok": 16}},
					{"constraint": {"start_date": "2099-01-01"}, "prices": {"input_mtok": 99, "output_mtok": 99}},
				],
			},
			{
				"id": "claude-tiered",
				"match": {"equals": "claude-tiered"},
				"prices": {"input_mtok": {"base": 3, "tiers": [{"start": 200000, "price": 6}]}, "output_mtok": 15},
			},
		],
	},
	{
		"id": "google",
		"models": [
			{
				"id": "gemini-flash-lite",
				"match": {"and": [{"starts_with": "gemini-2.5-flash-lite"}, {"regex": "^(?!.*tts)"}]},
				"prices": {"input_mtok": 0.1, "output_mtok": 0.4},
			}
		],
	},
	{
		"id": "openrouter",
		"models": [
			{"id": "openai/gpt-4o", "match": {"equals": "openai/gpt-4o"}, "prices": {"input_mtok": 2.5, "output_mtok": 10}}
		],
	},
]


def parsed():
	return price_sync.parse_feed(RAW_FEED, today="2026-12-12")[0]


def compiled(raw=None):
	return price_sync.compile_feed(parsed() if raw is None else raw)


class TestParseFeed(unittest.TestCase):
	def test_flat_and_defaults(self):
		providers, count = price_sync.parse_feed(RAW_FEED, today="2026-12-12")
		self.assertEqual(count, 7)  # the model without input_mtok is skipped
		mini = providers["openai"][0]
		self.assertEqual(mini["r"], {"input": 0.15, "cache_read": 0.075, "output": 0.6})
		self.assertNotIn("t", mini)

	def test_conditional_picks_latest_started_dated_entry(self):
		entry = next(m for m in parsed()["anthropic"] if m["id"] == "claude-sonnet-x")
		self.assertEqual(entry["r"]["input"], 3.5)

	def test_conditional_before_start_date_uses_unconstrained_entry_and_flags_tiers(self):
		providers, _ = price_sync.parse_feed(RAW_FEED, today="2026-01-01")
		entry = next(m for m in providers["anthropic"] if m["id"] == "claude-sonnet-x")
		self.assertEqual(entry["r"]["input"], 3)
		self.assertEqual(entry["t"], {"input": [[200000, 6.0]]})

	def test_tiered_stores_base_and_tier_rates(self):
		entry = next(m for m in parsed()["anthropic"] if m["id"] == "claude-tiered")
		self.assertEqual((entry["r"]["input"], entry["t"]), (3.0, {"input": [[200000, 6.0]]}))

	def test_rejects_empty_or_non_list(self):
		for bad in ([], {}, None):
			with self.assertRaises(ValueError):
				price_sync.parse_feed(bad)


class TestMatchRule(unittest.TestCase):
	def test_operators(self):
		m = price_sync.match_rule
		self.assertTrue(m({"equals": "a"}, "a"))
		self.assertFalse(m({"equals": "a"}, "ab"))
		self.assertTrue(m({"starts_with": "gpt-"}, "gpt-4o"))
		self.assertTrue(m({"ends_with": "-latest"}, "x-latest"))
		self.assertTrue(m({"contains": "flash"}, "gemini-flash-1"))
		self.assertTrue(m({"regex": r"^o[134]"}, "o3-mini"))
		self.assertFalse(m({"regex": r"^o[134]"}, "gpt-o3"))
		self.assertTrue(m({"or": [{"equals": "x"}, {"equals": "y"}]}, "y"))
		self.assertFalse(m({"and": [{"starts_with": "a"}, {"ends_with": "z"}]}, "ab"))
		self.assertTrue(m({"and": [{"starts_with": "a"}, {"ends_with": "z"}]}, "abz"))

	def test_bad_regex_is_no_match(self):
		self.assertFalse(price_sync.match_rule({"regex": "("}, "a"))


class TestGenaiRates(unittest.TestCase):
	def _rates(self, model, provider, brand=None, **kw):
		with patch.object(price_sync, "load_feed", return_value=compiled()):
			return price_sync.get_genai_rates(model, provider, brand, **kw)

	def test_openai_defaults_cache_write_to_input(self):
		r = self._rates("gpt-4o-mini", "OpenAI")
		self.assertEqual(r, {"input": 0.15, "output": 0.6, "cache_read": 0.075, "cache_write": 0.15})

	def test_vendor_prefix_stripped(self):
		self.assertEqual(self._rates("openai/gpt-4o-mini", "OpenAI")["input"], 0.15)
		self.assertEqual(self._rates("anthropic/claude-haiku-4-5-20251001", "Anthropic")["cache_write"], 1.25)

	def test_openrouter_keeps_vendor_prefix(self):
		self.assertEqual(self._rates("openrouter/openai/gpt-4o", "OpenRouter")["input"], 2.5)

	def test_vertex_falls_back_to_anthropic_list(self):
		self.assertEqual(self._rates("claude-haiku-4-5", "Vertex AI")["input"], 1)
		self.assertEqual(self._rates("gemini-2.5-flash-lite", "Vertex AI")["input"], 0.1)

	def test_brand_wins_over_provider_name(self):
		self.assertEqual(self._rates("gpt-4o-mini", "My Company", brand="openai")["input"], 0.15)

	def test_unknown_provider_or_model_is_none(self):
		self.assertIsNone(self._rates("gpt-4o-mini", "Alibaba"))
		self.assertIsNone(self._rates("nonexistent", "OpenAI"))
		self.assertIsNone(self._rates("gemini-2.5-flash-lite-tts", "Google"))

	def test_extra_names_are_tried(self):
		self.assertEqual(self._rates("my-alias", "OpenAI", extra_names=("openai/gpt-4o-mini",))["output"], 0.6)

	def test_no_feed_is_none(self):
		with patch.object(price_sync, "load_feed", return_value=None):
			self.assertIsNone(price_sync.get_genai_rates("gpt-4o-mini", "OpenAI"))


class TestFreshness(unittest.TestCase):
	def _meta(self, synced):
		now = datetime(2026, 12, 12, 12, 0, 0)
		with patch.object(price_sync, "now_datetime", return_value=now), patch.object(
			price_sync, "get_datetime", side_effect=datetime.fromisoformat
		):
			return price_sync._with_freshness({"last_synced_at": synced})

	def test_fresh_within_14_days(self):
		self.assertTrue(self._meta("2026-12-01 00:00:00")["fresh"])

	def test_stale_after_14_days(self):
		self.assertFalse(self._meta("2026-11-20 00:00:00")["fresh"])

	def test_never_synced_is_not_fresh(self):
		self.assertFalse(self._meta(None)["fresh"])

	def test_pricing_version_label(self):
		self.assertEqual(price_sync.pricing_version({"feed_version": "2026-12-12.abc1234"}), "genai-prices@2026-12-12.abc1234")
		self.assertEqual(price_sync.pricing_version({"last_synced_at": "2026-12-12 01:00:00"}), "genai-prices@2026-12-12")


def big_feed(n=60):
	return [
		{
			"id": "openai",
			"models": [
				{"id": f"m{i}", "match": {"equals": f"m{i}"}, "prices": {"input_mtok": 1, "output_mtok": 2}}
				for i in range(n)
			],
		}
	]


class TestSync(unittest.TestCase):
	def _sync(self, payload=None, exc=None, headers=None):
		fake_frappe = MagicMock()
		response = MagicMock()
		body = json.dumps(payload).encode() if payload is not None else b"not json"
		response.headers = headers or {}
		response.iter_content.return_value = [body[i : i + 1000] for i in range(0, len(body), 1000)]
		get = MagicMock(side_effect=exc) if exc else MagicMock(return_value=response)
		fake_requests = MagicMock(get=get)
		with patch.object(price_sync, "frappe", fake_frappe), patch.dict(sys.modules, {"requests": fake_requests}), \
				patch.object(price_sync, "now_datetime", return_value=datetime(2026, 12, 12, 1, 0, 0)), \
				patch.object(price_sync, "nowdate", return_value="2026-12-12"), \
				patch.object(price_sync, "get_sync_meta", return_value={"fresh": False}):
			result = price_sync.sync_genai_prices()
		return result, fake_frappe, get

	def _written(self, fake_frappe):
		return [c.args[1] for c in fake_frappe.db.set_single_value.call_args_list]

	def test_good_feed_is_stored_with_short_timeout(self):
		result, fake_frappe, get = self._sync(big_feed())
		self.assertTrue(result["ok"], result)
		self.assertEqual(get.call_args.kwargs["timeout"], 10)
		self.assertTrue(get.call_args.kwargs["stream"])
		written = self._written(fake_frappe)[0]
		self.assertEqual(written["model_count"], 60)
		self.assertTrue(written["feed_version"].startswith("2026-12-12."))
		self.assertEqual(len(json.loads(written["prices_json"])["openai"]), 60)

	def test_tiny_feed_rejected_and_last_good_copy_kept(self):
		result, fake_frappe, _ = self._sync(big_feed(10))
		self.assertFalse(result["ok"])
		for written in self._written(fake_frappe):
			self.assertNotIn("prices_json", written)
			self.assertNotIn("last_synced_at", written)
		self.assertIn("Failed", self._written(fake_frappe)[0]["last_status"])

	def test_empty_feed_rejected(self):
		result, fake_frappe, _ = self._sync([])
		self.assertFalse(result["ok"])
		self.assertNotIn("prices_json", self._written(fake_frappe)[0])

	def test_network_error_keeps_last_good_copy(self):
		result, fake_frappe, _ = self._sync(exc=TimeoutError("timed out"))
		self.assertFalse(result["ok"])
		self.assertNotIn("prices_json", self._written(fake_frappe)[0])
		self.assertIn("timed out", result["status"])

	def test_invalid_json_rejected(self):
		result, _, _ = self._sync(payload=None)
		self.assertFalse(result["ok"])


	def test_declared_oversize_feed_aborts(self):
		result, fake_frappe, _ = self._sync(big_feed(), headers={"Content-Length": str(6 * 1024 * 1024)})
		self.assertFalse(result["ok"])
		self.assertIn("larger than", result["status"])
		self.assertNotIn("prices_json", self._written(fake_frappe)[0])

	def test_streamed_oversize_feed_aborts(self):
		with patch.object(price_sync, "MAX_FEED_BYTES", 500):
			result, fake_frappe, _ = self._sync(big_feed())
		self.assertFalse(result["ok"])
		self.assertIn("larger than", result["status"])

	def test_dropped_patterns_counted_in_status(self):
		feed = big_feed()
		feed[0]["models"].append({"id": "bad", "match": {"regex": "("}, "prices": {"input_mtok": 1, "output_mtok": 1}})
		feed[0]["models"].append(
			{"id": "long", "match": {"regex": "a" * 201}, "prices": {"input_mtok": 1, "output_mtok": 1}}
		)
		result, fake_frappe, _ = self._sync(feed)
		self.assertTrue(result["ok"], result)
		self.assertEqual(self._written(fake_frappe)[0]["last_status"], "OK: 60 models, 2 patterns dropped")


GENAI_RATES = {"input": 0.15, "output": 0.6, "cache_read": 0.075, "cache_write": 0.15}


def genai_found(rates=None, tiered=False, threshold=None, tier_applied=False):
	return {"rates": dict(rates or GENAI_RATES), "tiered": tiered, "threshold": threshold, "tier_applied": tier_applied}
LITELLM_ENTRY = KNOWN


class TestPriceSourceBranches(unittest.TestCase):
	def _run(self, source, *, genai=True, fresh=True, custom=None, provider_cost=None, found=None, tokens=1_000_000):
		meta = {"price_source": source, "provider": "OpenAI", "brand": "openai"}
		entry = found or (genai_found() if genai else None)
		mod = fake_litellm(model_cost={"openai/gpt-x": LITELLM_ENTRY})
		with patch.dict(sys.modules, {"litellm": mod}), \
				patch.object(cc, "get_model_pricing", return_value=custom), \
				patch.object(cc, "get_model_price_meta", return_value=meta), \
				patch.object(cc, "_is_local_model", return_value=False), \
				patch.object(price_sync, "get_genai_entry", return_value=entry) as get_entry, \
				patch.object(price_sync, "get_sync_meta", return_value={"feed_version": "2026-12-12.abc", "fresh": fresh}) as get_meta:
			result = cc.calculate_cost_detailed(
				"gpt-x", tokens, 1_000_000, litellm_model="openai/gpt-x", provider_cost=provider_cost
			)
		self.get_entry, self.get_meta = get_entry, get_meta
		return result

	def test_automatic_prefers_fresh_genai(self):
		r = self._run("Automatic")
		self.assertEqual(r.source, "genai_prices")
		self.assertAlmostEqual(r.cost, 0.75)
		self.assertEqual(r.pricing_version, "genai-prices@2026-12-12.abc")

	def test_automatic_stale_feed_falls_back_to_litellm(self):
		r = self._run("Automatic", fresh=False)
		self.assertEqual(r.source, "litellm")
		self.assertAlmostEqual(r.cost, 12.0)

	def test_automatic_unmatched_falls_back_to_litellm(self):
		self.assertEqual(self._run("Automatic", genai=False).source, "litellm")

	def test_litellm_ignores_genai(self):
		self.assertEqual(self._run("LiteLLM").source, "litellm")

	def test_genai_source_uses_genai_even_when_stale(self):
		r = self._run("genai-prices", fresh=False)
		self.assertEqual(r.source, "genai_prices")

	def test_genai_source_never_uses_litellm(self):
		r = self._run("genai-prices", genai=False)
		self.assertEqual((r.source, r.status, r.cost), ("unknown", "unavailable", None))

	def test_sync_meta_fetched_once_per_calculation(self):
		self._run("Automatic")
		self.assertEqual(self.get_meta.call_count, 1)

	def test_automatic_tiered_over_threshold_falls_to_litellm(self):
		found = genai_found(tiered=True, threshold=200_000)
		r = self._run("Automatic", found=found, tokens=300_000)
		self.assertEqual(r.source, "litellm")

	def test_automatic_tiered_under_threshold_uses_genai(self):
		found = genai_found(tiered=True, threshold=200_000)
		r = self._run("Automatic", found=found, tokens=100_000)
		self.assertEqual(r.source, "genai_prices")
		self.assertIsNone(r.note)

	def test_automatic_over_tier_litellm_miss_retries_genai_with_tier_rates(self):
		tier_rates = dict(GENAI_RATES, input=0.3, cache_write=0.3)
		tiered = genai_found(tier_rates, tiered=True, threshold=200_000, tier_applied=True)
		base = genai_found(tiered=True, threshold=200_000)
		meta = {"price_source": "Automatic", "provider": "OpenAI", "brand": "openai"}
		mod = fake_litellm(model_cost={})
		calls = []

		def get_entry(*a, **kw):
			calls.append(kw.get("input_tokens"))
			return tiered if kw.get("input_tokens") else base

		with patch.dict(sys.modules, {"litellm": mod}), \
				patch.object(cc, "get_model_pricing", return_value=None), \
				patch.object(cc, "get_model_price_meta", return_value=meta), \
				patch.object(cc, "_is_local_model", return_value=False), \
				patch.object(price_sync, "get_genai_entry", side_effect=get_entry), \
				patch.object(price_sync, "get_sync_meta", return_value={"feed_version": "v", "fresh": True}):
			r = cc.calculate_cost_detailed("gpt-x", 300_000, 1_000_000, litellm_model="openai/gpt-x")
		self.assertEqual(r.source, "genai_prices")
		self.assertAlmostEqual(r.cost, 0.3 * 0.3 + 0.6)
		self.assertEqual(r.rates["input"], 0.3)
		self.assertEqual(calls, [None, 300_000])

	def test_automatic_tiered_without_threshold_falls_to_litellm(self):
		r = self._run("Automatic", found=genai_found(tiered=True, threshold=None), tokens=10)
		self.assertEqual(r.source, "litellm")

	def test_explicit_genai_applies_stored_tier_rates(self):
		tier_rates = dict(GENAI_RATES, input=0.3, cache_write=0.3)
		found = genai_found(tier_rates, tiered=True, threshold=200_000, tier_applied=True)
		r = self._run("genai-prices", found=found, tokens=300_000)
		self.assertEqual(r.source, "genai_prices")
		self.assertAlmostEqual(r.cost, 0.3 * 0.3 + 0.6)
		self.assertEqual(r.rates["input"], 0.3)
		self.assertIsNone(r.note)
		self.assertEqual(self.get_entry.call_args.kwargs["input_tokens"], 300_000)

	def test_explicit_genai_tiered_without_tier_data_notes_base_rate(self):
		r = self._run("genai-prices", found=genai_found(tiered=True, threshold=None), tokens=300_000)
		self.assertEqual(r.source, "genai_prices")
		self.assertEqual(r.note, "tiered: base rate applied")

	def test_custom_without_rates_falls_back_like_automatic(self):
		# Custom with no usable custom rates prices from the lists, same as Automatic.
		r = self._run("Custom", custom=None)
		self.assertEqual(r.source, "genai_prices")
		self.assertEqual(self._run("Custom", custom=None, fresh=False).source, "litellm")

	def test_custom_wins(self):
		pricing = {
			"input_cost_per_1m_tokens": 1.0,
			"output_cost_per_1m_tokens": 1.0,
			"cached_input_cost_per_1m_tokens": None,
			"cached_input_write_cost_per_1m_tokens": None,
		}
		r = self._run("Custom", custom=pricing)
		self.assertEqual((r.source, r.cost), ("custom", 2.0))

	def test_provider_reported_beats_everything(self):
		for source in ("Automatic", "LiteLLM", "genai-prices", "Custom"):
			r = self._run(source, provider_cost=0.42)
			self.assertEqual((r.source, r.cost), ("provider_reported", 0.42))


class TestPriceMeta(unittest.TestCase):
	def _meta(self, row):
		fake = MagicMock()
		fake.cache.return_value.get_value.return_value = None
		fake.db.get_value.side_effect = [row, "Use global default", "openai"]
		fake.db.get_single_value.return_value = "Automatic"
		from huf.ai.cost_calculator import price_source as ps

		with patch.object(cc_lookup, "frappe", fake), patch.object(ps, "frappe", fake):
			return cc.get_model_price_meta("m")

	def test_legacy_flag_means_custom(self):
		meta = self._meta({"price_source": "Automatic", "use_custom_pricing": 1, "provider": "OpenAI"})
		self.assertEqual(meta["price_source"], "Custom")

	def test_stored_choice_and_provider(self):
		meta = self._meta({"price_source": "genai-prices", "use_custom_pricing": 0, "provider": "OpenAI"})
		self.assertEqual((meta["price_source"], meta["provider"], meta["brand"]), ("genai-prices", "OpenAI", "openai"))

	def test_blank_means_automatic(self):
		meta = self._meta({"price_source": None, "use_custom_pricing": 0, "provider": None})
		self.assertEqual(meta["price_source"], "Automatic")


class TestEffectivePricingSources(unittest.TestCase):
	def _call(self, source, *, fresh=True, genai=True, custom=None, litellm=True):
		from huf.huf.doctype.ai_model import ai_model

		frappe_mod = MagicMock()
		frappe_mod.db.get_value.return_value = None
		entry = genai_found(tiered=True, threshold=200_000) if genai else None
		mod = fake_litellm(model_cost={"openai/gpt-x": LITELLM_ENTRY} if litellm else {})
		meta = {
			"last_synced_at": "2026-12-10 00:00:00",
			"fresh": fresh,
			"feed_version": "2026-12-10.abc",
			"last_status": "OK: 100 models",
		}
		with patch.dict(sys.modules, {"litellm": mod}), \
				patch.object(cc, "get_model_pricing", return_value=custom), \
				patch.object(cc, "get_model_price_meta", return_value={"price_source": source, "provider": None, "brand": None}), \
				patch.object(cc, "_is_local_model", return_value=False), \
				patch.object(price_sync, "get_genai_entry", return_value=entry), \
				patch.object(price_sync, "get_sync_meta", return_value=meta), \
				patch.object(ai_model, "frappe", frappe_mod):
			return ai_model.get_effective_pricing("openai/gpt-x")

	def test_automatic_fresh_uses_genai(self):
		out = self._call("Automatic")
		self.assertEqual((out["source"], out["price_source"]), ("genai_prices", "Automatic"))
		self.assertEqual(out["genai_rates"], GENAI_RATES)
		self.assertTrue(out["genai_tiered"])
		self.assertEqual(out["genai_tier_threshold"], 200_000)
		self.assertFalse(out["genai_stale"])
		self.assertEqual(out["genai_synced_at"], "2026-12-10 00:00:00")
		self.assertEqual(out["pricing_version"], "genai-prices@2026-12-10.abc")

	def test_automatic_stale_uses_litellm_but_still_reports_genai(self):
		out = self._call("Automatic", fresh=False)
		self.assertEqual(out["source"], "litellm")
		self.assertTrue(out["genai_stale"])
		self.assertEqual(out["genai_rates"], GENAI_RATES)

	def test_litellm_choice(self):
		self.assertEqual(self._call("LiteLLM")["source"], "litellm")

	def test_custom_without_rates_matches_calculation_fallback(self):
		for fresh in (True, False):
			panel = self._call("Custom", fresh=fresh)["source"]
			run = TestPriceSourceBranches()._run("Custom", custom=None, fresh=fresh).source
			self.assertEqual(panel, run)

	def test_genai_choice_without_match_is_unpriced(self):
		out = self._call("genai-prices", genai=False)
		self.assertEqual(out["source"], "none")
		self.assertIsNone(out["genai_rates"])

	def test_genai_choice_when_stale_still_genai(self):
		self.assertEqual(self._call("genai-prices", fresh=False)["source"], "genai_prices")


FIXTURE_FEED = [
	{
		"id": "openai",
		"models": [
			{"id": "gpt-4o-mini", "match": {"or": [{"equals": "gpt-4o-mini"}, {"starts_with": "GPT-4o-mini-20"}]},
			 "prices": {"input_mtok": 0.15, "output_mtok": 0.6}},
			{"id": "gpt-4o", "match": {"or": [{"equals": "GPT-4o"}, {"starts_with": "gpt-4o-20"}]},
			 "prices": {"input_mtok": 2.5, "output_mtok": 10}},
			{"id": "gpt-4", "match": {"starts_with": "gpt-4"}, "prices": {"input_mtok": 30, "output_mtok": 60}},
		],
	},
	{
		"id": "anthropic",
		"models": [
			{"id": "claude-haiku-4-5", "match": {"or": [{"equals": "claude-haiku-4-5"}, {"starts_with": "claude-haiku-4-5-2"}]},
			 "prices": {"input_mtok": 1, "output_mtok": 5}},
			{"id": "claude-any", "match": {"starts_with": "claude-"}, "prices": {"input_mtok": 99, "output_mtok": 99}},
		],
	},
]


class TestMatchingOrder(unittest.TestCase):
	def _input(self, model, provider):
		feed = price_sync.compile_feed(price_sync.parse_feed(FIXTURE_FEED, today="2026-12-12")[0])
		entry = price_sync.find_genai_entry(feed, model, provider)
		return entry["id"] if entry else None

	def test_gpt_4o_vs_mini(self):
		self.assertEqual(self._input("gpt-4o", "OpenAI"), "gpt-4o")
		self.assertEqual(self._input("gpt-4o-mini", "OpenAI"), "gpt-4o-mini")

	def test_dated_suffixes(self):
		self.assertEqual(self._input("gpt-4o-mini-2024-07-18", "OpenAI"), "gpt-4o-mini")
		self.assertEqual(self._input("gpt-4o-2024-08-06", "OpenAI"), "gpt-4o")
		self.assertEqual(self._input("claude-haiku-4-5-20251001", "Anthropic"), "claude-haiku-4-5")

	def test_mixed_case_input_and_rule_args(self):
		self.assertEqual(self._input("GPT-4O-Mini", "OpenAI"), "gpt-4o-mini")

	def test_args_lowercased_at_sync(self):
		providers = price_sync.parse_feed(FIXTURE_FEED, today="2026-12-12")[0]
		self.assertEqual(providers["openai"][1]["m"], {"or": [{"equals": "gpt-4o"}, {"starts_with": "gpt-4o-20"}]})

	def test_earlier_slow_rule_beats_later_exact(self):
		raw = [{"id": "openai", "models": [
			{"id": "wide", "match": {"starts_with": "gpt-"}, "prices": {"input_mtok": 1, "output_mtok": 1}},
			{"id": "exact", "match": {"equals": "gpt-5"}, "prices": {"input_mtok": 2, "output_mtok": 2}},
		]}]
		feed = price_sync.compile_feed(price_sync.parse_feed(raw, today="2026-12-12")[0])
		self.assertEqual(price_sync.find_genai_entry(feed, "gpt-5", "OpenAI")["id"], "wide")


class TestPatternValidation(unittest.TestCase):
	def _parse(self, rule):
		raw = [{"id": "openai", "models": [{"id": "m", "match": rule, "prices": {"input_mtok": 1, "output_mtok": 1}}]}]
		stats = {}
		try:
			providers, count = price_sync.parse_feed(raw, today="2026-12-12", stats=stats)
		except ValueError:
			providers, count = {}, 0
		return providers, count, stats.get("dropped_patterns", 0)

	def test_invalid_and_overlong_regex_dropped_and_counted(self):
		self.assertEqual(self._parse({"regex": "("}), ({}, 0, 1))
		self.assertEqual(self._parse({"regex": "a" * 201}), ({}, 0, 1))

	def test_bad_branch_in_or_dropped_but_rest_kept(self):
		providers, count, dropped = self._parse({"or": [{"regex": "("}, {"equals": "X"}]})
		self.assertEqual((count, dropped), (1, 1))
		self.assertEqual(providers["openai"][0]["m"], {"or": [{"equals": "x"}]})

	def test_bad_regex_inside_and_drops_whole_rule(self):
		self.assertEqual(self._parse({"and": [{"starts_with": "a"}, {"regex": "("}]})[1:], (0, 1))


class TestTierRates(unittest.TestCase):
	def _entry(self, tokens):
		with patch.object(price_sync, "load_feed", return_value=compiled()):
			return price_sync.get_genai_entry("claude-tiered", "Anthropic", input_tokens=tokens)

	def test_threshold_and_base_without_tokens(self):
		found = self._entry(None)
		self.assertEqual((found["tiered"], found["threshold"], found["tier_applied"]), (True, 200000, False))
		self.assertEqual(found["rates"]["input"], 3.0)

	def test_tier_rates_above_threshold_only(self):
		self.assertEqual(self._entry(200000)["rates"]["input"], 3.0)
		over = self._entry(200001)
		self.assertEqual(over["rates"]["input"], 6.0)
		self.assertEqual(over["rates"]["cache_write"], 6.0)  # defaults follow the tier input rate
		self.assertTrue(over["tier_applied"])

	def test_legacy_entry_has_unknown_threshold(self):
		feed = price_sync.compile_feed({"openai": [{"id": "x", "m": {"equals": "x"}, "r": {"input": 1.0}, "t": 1}]})
		with patch.object(price_sync, "load_feed", return_value=feed):
			found = price_sync.get_genai_entry("x", "OpenAI", input_tokens=10**6)
		self.assertEqual((found["tiered"], found["threshold"], found["tier_applied"]), (True, None, False))


class TestLoadFeed(unittest.TestCase):
	def setUp(self):
		price_sync._memo.update(key=None, feed=None, failed=None)

	def test_none_feed_is_not_memoised(self):
		fake = MagicMock()
		fake.db.get_single_value.return_value = None
		with patch.object(price_sync, "frappe", fake), \
				patch.object(price_sync, "get_sync_meta", return_value={"last_synced_at": "2026-12-12 01:00:00"}):
			self.assertIsNone(price_sync.load_feed())
			fake.db.get_single_value.return_value = json.dumps(parsed())
			self.assertIsNotNone(price_sync.load_feed())

	def test_good_feed_memoised_by_timestamp(self):
		fake = MagicMock()
		fake.db.get_single_value.return_value = json.dumps(parsed())
		with patch.object(price_sync, "frappe", fake), \
				patch.object(price_sync, "get_sync_meta", return_value={"last_synced_at": "t1"}):
			first = price_sync.load_feed()
			self.assertIs(price_sync.load_feed(), first)
			self.assertEqual(fake.db.get_single_value.call_count, 1)

	def tearDown(self):
		price_sync._memo.update(key=None, feed=None, failed=None)


class TestSyncPriceSource(unittest.TestCase):
	def _sync(self, *, source, flag, is_new=False, changed=(), ):
		from types import SimpleNamespace

		from huf.huf.doctype.ai_model import ai_model

		values = {"price_source": source, "use_custom_pricing": flag}
		doc = SimpleNamespace(
			get=lambda key, default=None: values.get(key, default),
			is_new=lambda: is_new,
			has_value_changed=lambda key: key in changed,
			price_source=source,
			use_custom_pricing=flag,
		)
		ai_model.AIModel._sync_price_source(doc)
		return doc.price_source, doc.use_custom_pricing

	def test_unchecking_flag_on_custom_resets_to_inherit(self):
		self.assertEqual(
			self._sync(source="Custom", flag=0, changed=("use_custom_pricing",)), ("Use provider default", 0)
		)

	def test_custom_stays_when_source_was_edited_too(self):
		self.assertEqual(
			self._sync(source="Custom", flag=0, changed=("use_custom_pricing", "price_source")), ("Custom", 1)
		)

	def test_checking_flag_on_inheriting_model_means_custom(self):
		self.assertEqual(
			self._sync(source="Use provider default", flag=1, changed=("use_custom_pricing",)), ("Custom", 1)
		)

	def test_checking_flag_means_custom(self):
		self.assertEqual(self._sync(source="Automatic", flag=1, changed=("use_custom_pricing",)), ("Custom", 1))

	def test_ticking_flag_with_source_unchanged_non_automatic_means_custom(self):
		for source in ("LiteLLM", "genai-prices"):
			self.assertEqual(self._sync(source=source, flag=1, changed=("use_custom_pricing",)), ("Custom", 1))

	def test_ticking_flag_while_changing_source_keeps_chosen_source(self):
		self.assertEqual(
			self._sync(source="LiteLLM", flag=1, changed=("use_custom_pricing", "price_source")), ("LiteLLM", 0)
		)

	def test_unrelated_save_keeps_custom(self):
		self.assertEqual(self._sync(source="Custom", flag=1), ("Custom", 1))


class TestProviderCacheInvalidation(unittest.TestCase):
	def test_on_update_clears_price_keys_after_commit(self):
		from huf.huf.doctype.ai_provider import ai_provider

		fake = MagicMock()
		with patch.object(ai_provider, "frappe", fake), patch.object(cc_lookup, "frappe", fake):
			ai_provider.AIProvider._invalidate_price_caches(MagicMock())
			fake.cache.return_value.delete_keys.assert_not_called()  # waits for the commit
			(callback,) = fake.db.after_commit.add.call_args.args
			callback()
		cleared = [c.args[0] for c in fake.cache.return_value.delete_keys.call_args_list]
		self.assertEqual(cleared, ["huf_model_price_meta:", "huf_model_pricing:", "huf_provider_discount:"])


# ---------------------------------------------------------------- models.dev

RAW_MODELSDEV = {
	"openai": {
		"id": "openai",
		"models": {
			"gpt-4o-mini": {"id": "gpt-4o-mini", "cost": {"input": 0.15, "output": 0.6, "cache_read": 0.075}},
			"gpt-free": {"id": "gpt-free", "cost": {"output": 1}},
			"gpt-5-2025-08-07": {"id": "gpt-5-2025-08-07", "cost": {"input": 1.25, "output": 10}},
		},
	},
	"anthropic": {
		"id": "anthropic",
		"models": {
			"claude-haiku-4-5": {
				"id": "claude-haiku-4-5",
				"cost": {"input": 1, "output": 5, "cache_read": 0.1, "cache_write": 1.25},
			}
		},
	},
	"openrouter": {
		"id": "openrouter",
		"models": {"anthropic/claude-3.5-sonnet": {"id": "anthropic/claude-3.5-sonnet", "cost": {"input": 3, "output": 15}}},
	},
	"xai": {"id": "xai", "models": {"grok-4": {"id": "grok-4", "cost": {"input": 3, "output": 15}}}},
	"broken": {"id": "broken", "models": "nope"},
}


def modelsdev_compiled():
	return price_sync.compile_modelsdev(price_sync.parse_modelsdev(RAW_MODELSDEV)[0])


class TestModelsDevParse(unittest.TestCase):
	def test_parse_counts_priced_models_and_skips_bad_entries(self):
		providers, count = price_sync.parse_modelsdev(RAW_MODELSDEV)
		self.assertEqual(count, 5)
		self.assertNotIn("broken", providers)
		self.assertNotIn("gpt-free", providers["openai"])
		self.assertEqual(providers["anthropic"]["claude-haiku-4-5"]["cache_write"], 1.25)

	def test_empty_or_non_object_rejected(self):
		for bad in ({}, [], "x", None):
			with self.assertRaises(ValueError):
				price_sync.parse_modelsdev(bad)


class TestModelsDevMatch(unittest.TestCase):
	def _find(self, name, provider="OpenAI", brand=None):
		return price_sync.find_modelsdev_rates(modelsdev_compiled(), name, provider, brand)

	def test_exact_id(self):
		self.assertEqual(self._find("gpt-4o-mini")["output"], 0.6)

	def test_provider_prefix_stripped(self):
		self.assertEqual(self._find("openai/gpt-4o-mini")["input"], 0.15)

	def test_dated_suffix_fallback_both_directions(self):
		self.assertEqual(self._find("claude-haiku-4-5-20251001", "Anthropic")["output"], 5)
		self.assertEqual(self._find("gpt-5", "OpenAI")["input"], 1.25)

	def test_openrouter_keeps_vendor_prefix(self):
		self.assertEqual(self._find("openrouter/anthropic/claude-3.5-sonnet", "OpenRouter")["input"], 3)

	def test_provider_alias_xai(self):
		self.assertEqual(self._find("grok-4", "xAI")["output"], 15)

	def test_unknown_model_or_provider(self):
		self.assertIsNone(self._find("nope-1"))
		self.assertIsNone(self._find("gpt-4o-mini", "Unmapped"))

	def test_rates_default_cache_to_input(self):
		with patch.object(price_sync, "load_modelsdev", return_value=modelsdev_compiled()):
			rates = price_sync.get_modelsdev_rates("grok-4", "xAI")
		self.assertEqual(rates, {"input": 3.0, "output": 15.0, "cache_read": 3.0, "cache_write": 3.0})


class TestModelsDevMeta(unittest.TestCase):
	def test_stale_after_14_days(self):
		now = datetime(2026, 12, 12, 12, 0, 0)
		with patch.object(price_sync, "now_datetime", return_value=now), patch.object(
			price_sync, "get_datetime", side_effect=datetime.fromisoformat
		):
			self.assertTrue(price_sync._with_freshness({"last_synced_at": "2026-12-01 00:00:00"})["fresh"])
			self.assertFalse(price_sync._with_freshness({"last_synced_at": "2026-11-20 00:00:00"})["fresh"])

	def test_version_label(self):
		self.assertEqual(
			price_sync.modelsdev_pricing_version({"feed_version": "2026-12-12.abc1234"}),
			"models.dev@2026-12-12.abc1234",
		)


class TestModelsDevOrder(unittest.TestCase):
	def test_automatic_order_unchanged_plus_modelsdev_last(self):
		self.assertEqual(cc.price_list_order("Automatic", True), ["genai_prices", "litellm"])
		self.assertEqual(cc.price_list_order("Automatic", True, True), ["genai_prices", "litellm", "models_dev"])
		self.assertEqual(cc.price_list_order("Automatic", False, True), ["litellm", "models_dev"])

	def test_pinned_sources(self):
		self.assertEqual(cc.price_list_order("models.dev", True, False), ["models_dev"])
		self.assertEqual(cc.price_list_order("LiteLLM", True, True), ["litellm"])
		self.assertEqual(cc.price_list_order("genai-prices", True, True), ["genai_prices"])


class TestModelsDevCost(unittest.TestCase):
	RATES = {"input": 2.0, "output": 4.0, "cache_read": 1.0, "cache_write": 2.0}

	def _run(self, source, *, genai=None, fresh=True, rates=RATES):
		meta = {"price_source": source, "provider": "OpenAI", "brand": "openai"}
		mod = fake_litellm(model_cost={})
		with patch.dict(sys.modules, {"litellm": mod}), \
				patch.object(cc, "get_model_pricing", return_value=None), \
				patch.object(cc, "get_model_price_meta", return_value=meta), \
				patch.object(cc, "_is_local_model", return_value=False), \
				patch.object(price_sync, "get_genai_entry", return_value=genai), \
				patch.object(price_sync, "get_sync_meta", return_value={"fresh": True}), \
				patch.object(price_sync, "get_modelsdev_meta", return_value={"feed_version": "2026-12-12.def", "fresh": fresh}), \
				patch.object(price_sync, "get_modelsdev_rates", return_value=rates):
			return cc.calculate_cost_detailed("gpt-x", 1_000_000, 1_000_000, litellm_model="openai/gpt-x")

	def test_last_resort_when_genai_and_litellm_miss(self):
		r = self._run("Automatic")
		self.assertEqual(r.source, "models_dev")
		self.assertAlmostEqual(r.cost, 6.0)
		self.assertEqual(r.pricing_version, "models.dev@2026-12-12.def")

	def test_stale_modelsdev_not_used_in_automatic(self):
		self.assertNotEqual(self._run("Automatic", fresh=False).source, "models_dev")

	def test_pinned_even_when_stale(self):
		self.assertEqual(self._run("models.dev", fresh=False).source, "models_dev")

	def test_genai_still_wins_when_it_knows_the_model(self):
		self.assertEqual(self._run("Automatic", genai=genai_found()).source, "genai_prices")


class TestModelsDevSync(unittest.TestCase):
	def _sync(self, payload, headers=None):
		fake_frappe = MagicMock()
		response = MagicMock()
		body = json.dumps(payload).encode()
		response.headers = headers or {}
		response.iter_content.return_value = [body[i : i + 1000] for i in range(0, len(body), 1000)]
		get = MagicMock(return_value=response)
		with patch.object(price_sync, "frappe", fake_frappe), patch.dict(sys.modules, {"requests": MagicMock(get=get)}), \
				patch.object(price_sync, "now_datetime", return_value=datetime(2026, 12, 12, 1, 0, 0)), \
				patch.object(price_sync, "get_modelsdev_meta", return_value={"fresh": False}):
			result = price_sync.sync_modelsdev_prices()
		return result, [c.args[1] for c in fake_frappe.db.set_single_value.call_args_list], get

	@staticmethod
	def _feed(n):
		return {"openai": {"models": {f"m{i}": {"cost": {"input": 1, "output": 2}} for i in range(n)}}}

	def test_good_feed_stored_separately(self):
		result, written, get = self._sync(self._feed(60))
		self.assertTrue(result["ok"], result)
		self.assertEqual(get.call_args.args[0], price_sync.MODELSDEV_URL)
		self.assertEqual(written[0]["modelsdev_model_count"], 60)
		self.assertTrue(written[0]["modelsdev_feed_version"].startswith("2026-12-12."))
		self.assertNotIn("prices_json", written[0])
		self.assertEqual(len(json.loads(written[0]["modelsdev_prices_json"])["openai"]), 60)

	def test_tiny_feed_rejected_last_copy_kept(self):
		result, written, _ = self._sync(self._feed(5))
		self.assertFalse(result["ok"])
		self.assertEqual(written, ["modelsdev_last_status"])

	def test_size_cap_is_15mb(self):
		self.assertEqual(price_sync.MODELSDEV_MAX_BYTES, 15 * 1024 * 1024)
		result, _, _ = self._sync(self._feed(60), headers={"Content-Length": str(16 * 1024 * 1024)})
		self.assertFalse(result["ok"])
		self.assertIn("larger than 15 MB", result["status"])
		result, _, _ = self._sync(self._feed(60), headers={"Content-Length": str(7 * 1024 * 1024)})
		self.assertTrue(result["ok"], result)


class TestModelsDevSnapshots(unittest.TestCase):
	@staticmethod
	def _compiled(ids):
		raw = {"openai": {"models": {i: {"id": i, "cost": {"input": float(n), "output": 1}} for n, i in enumerate(ids, 1)}}}
		return price_sync.compile_modelsdev(price_sync.parse_modelsdev(raw)[0])

	def _input(self, ids, name):
		found = price_sync.find_modelsdev_rates(self._compiled(ids), name, "openai")
		return found["input"] if found else None

	def test_unknown_dated_request_prefers_undated_id_regardless_of_order(self):
		for ids in (
			["gpt-4o", "gpt-4o-2024-05-13", "gpt-4o-2024-08-06"],
			["gpt-4o-2024-08-06", "gpt-4o-2024-05-13", "gpt-4o"],
		):
			self.assertEqual(self._input(ids, "gpt-4o-2024-11-20"), ids.index("gpt-4o") + 1)

	def test_without_undated_id_latest_snapshot_wins(self):
		for ids in (
			["gpt-4o-2024-05-13", "gpt-4o-2024-08-06"],
			["gpt-4o-2024-08-06", "gpt-4o-2024-05-13"],
		):
			expected = ids.index("gpt-4o-2024-08-06") + 1
			self.assertEqual(self._input(ids, "gpt-4o-2024-11-20"), expected)
			self.assertEqual(self._input(ids, "gpt-4o"), expected)

	def test_exact_dated_id_still_wins(self):
		ids = ["gpt-4o", "gpt-4o-2024-05-13", "gpt-4o-2024-08-06"]
		self.assertEqual(self._input(ids, "gpt-4o-2024-05-13"), 2)


class TestModelsDevTiers(unittest.TestCase):
	RAW = {
		"google": {
			"models": {
				"gemini-pro": {"cost": {"input": 1.25, "output": 10, "cache_read": 0.31, "context_over_200k": {"input": 2.5, "output": 15}}},
				"tiered": {
					"cost": {
						"input": 0.2,
						"output": 1.2,
						"tiers": [{"input": 0.4, "output": 1.8, "tier": {"type": "context", "size": 272000}}],
						"context_over_200k": {"input": 9, "output": 9},
					}
				},
				"plain": {"cost": {"input": 1, "output": 2}},
			}
		}
	}

	def _rates(self, name, tokens):
		compiled = price_sync.compile_modelsdev(price_sync.parse_modelsdev(self.RAW)[0])
		with patch.object(price_sync, "load_modelsdev", return_value=compiled):
			return price_sync.get_modelsdev_rates(name, "google", input_tokens=tokens)

	def test_context_over_200k_applies_only_above_200k(self):
		self.assertEqual(self._rates("gemini-pro", None)["input"], 1.25)
		self.assertEqual(self._rates("gemini-pro", 200_000)["input"], 1.25)
		above = self._rates("gemini-pro", 200_001)
		self.assertEqual((above["input"], above["output"]), (2.5, 15))
		self.assertEqual(above["cache_read"], 0.31)  # not tiered: stays at its base rate

	def test_explicit_tiers_win_over_context_over_200k(self):
		self.assertEqual(self._rates("tiered", 250_000)["input"], 0.2)
		self.assertEqual(self._rates("tiered", 272_001)["input"], 0.4)

	def test_untiered_model_uses_base_rate(self):
		self.assertEqual(self._rates("plain", 5_000_000)["input"], 1)


class TestModelsDevLoadMemo(unittest.TestCase):
	def setUp(self):
		price_sync._modelsdev_memo.update(key=None, feed=None, failed=None)
		price_sync._memo.update(key=None, feed=None, failed=None)

	tearDown = setUp

	def test_corrupt_json_parsed_once_per_sync(self):
		fake = MagicMock()
		fake.db.get_single_value.return_value = "{not json"
		with patch.object(price_sync, "frappe", fake), \
				patch.object(price_sync, "get_modelsdev_meta", return_value={"last_synced_at": "t1"}):
			self.assertIsNone(price_sync.load_modelsdev())
			self.assertIsNone(price_sync.load_modelsdev())
			self.assertEqual(fake.db.get_single_value.call_count, 1)
			price_sync.get_modelsdev_meta.return_value = {"last_synced_at": "t2"}
			fake.db.get_single_value.return_value = json.dumps({"openai": {"gpt-4o": {"input": 1}}})
			self.assertIsNotNone(price_sync.load_modelsdev())

	def test_genai_corrupt_json_parsed_once_per_sync(self):
		fake = MagicMock()
		fake.db.get_single_value.return_value = "{not json"
		with patch.object(price_sync, "frappe", fake), \
				patch.object(price_sync, "get_sync_meta", return_value={"last_synced_at": "t1"}):
			self.assertIsNone(price_sync.load_feed())
			self.assertIsNone(price_sync.load_feed())
			self.assertEqual(fake.db.get_single_value.call_count, 1)


class TestSyncAll(unittest.TestCase):
	def test_one_feed_raising_does_not_stop_the_other(self):
		ok = {"ok": True, "status": "OK: 60 models"}
		with patch.object(price_sync, "frappe", MagicMock()) as fake, \
				patch.object(price_sync, "sync_genai_prices", side_effect=RuntimeError("boom")), \
				patch.object(price_sync, "sync_modelsdev_prices", return_value=ok) as md:
			result = price_sync.sync_all_prices()
		md.assert_called_once()
		fake.log_error.assert_called_once()
		self.assertFalse(result["ok"])
		self.assertFalse(result["genai"]["ok"])
		self.assertIn("boom", result["genai"]["status"])
		self.assertEqual(result["modelsdev"], ok)

	def test_sync_prices_now_top_level_mirrors_genai(self):
		genai = {"ok": True, "status": "OK", "model_count": 60}
		both = {"ok": False, "genai": genai, "modelsdev": {"ok": False, "status": "Failed: x"}}
		with patch.object(price_sync, "frappe", MagicMock()), patch.object(price_sync, "sync_all_prices", return_value=both):
			result = price_sync.sync_prices_now()
		self.assertTrue(result["ok"])
		self.assertFalse(result["combined_ok"])
		self.assertEqual(result["model_count"], 60)


if __name__ == "__main__":
	unittest.main()
