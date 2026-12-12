# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Price source hierarchy: global (Agent Settings) -> provider -> model.

Pure python: frappe is replaced by a small in-memory fake (rows, single values, cache).
"""

import itertools
import os
import sqlite3
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "testing"))
import _stub_env  # noqa: E402

_stub_env.install()

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from huf.ai import cost_calculator as cc  # noqa: E402
from huf.ai import price_sync  # noqa: E402
from huf.ai.cost_calculator import discounts  # noqa: E402
from huf.ai.cost_calculator import lookup as cc_lookup  # noqa: E402
from huf.ai.cost_calculator import price_source as ps  # noqa: E402
from huf.ai.cost_calculator import discount_apply  # noqa: E402
from huf.ai.tests.test_cost_calculator_sources import custom, fake_litellm  # noqa: E402

INH_M, INH_P = ps.MODEL_INHERIT, ps.PROVIDER_INHERIT


class ValidationError(Exception):
	pass


class FakeFrappe:
	"""Just enough of frappe for lookups, the resolver, validation and the whitelisted APIs."""

	def __init__(self, models=None, providers=None, global_source="Automatic"):
		self.models = models or {}
		self.providers = providers or {}
		self.global_source = global_source
		self.store = {}
		self.commit_hooks = []
		self.permission_calls = []
		self.only_for_calls = []
		self.db = SimpleNamespace(
			get_value=self._get_value,
			get_single_value=lambda doctype, field: self.global_source,
			after_commit=SimpleNamespace(add=self.commit_hooks.append),
			value_cache={},
		)
		cache = MagicMock()
		cache.get_value.side_effect = lambda k: self.store.get(k)
		cache.set_value.side_effect = lambda k, v, expires_in_sec=None: self.store.__setitem__(k, v)
		cache.delete_key.side_effect = lambda k: self.store.pop(k, None)
		cache.delete_keys.side_effect = lambda prefix: [
			self.store.pop(k) for k in [k for k in self.store if k.startswith(prefix)]
		]
		self.cache = lambda: cache
		self.logger = lambda *a, **k: MagicMock()
		self.log_error = MagicMock()

	def _get_value(self, doctype, name, fields, as_dict=False):
		if doctype == "AI Model":
			row = self.models.get(name)
			if row is None:
				return None
			return {f: row.get(f) for f in fields} if isinstance(fields, list) else row.get(fields)
		if doctype == "AI Provider":
			row = self.providers.get(name)
			return None if row is None else row.get(fields)
		return None

	def commit(self):
		hooks, self.commit_hooks[:] = list(self.commit_hooks), []
		for hook in hooks:
			hook()

	def has_permission(self, doctype, ptype, name=None, throw=False):
		self.permission_calls.append((doctype, ptype, name, throw))
		return True

	def only_for(self, role):
		self.only_for_calls.append(role)

	def throw(self, msg, *a, **k):
		raise ValidationError(msg)


def model_row(setting=INH_M, provider="OpenAI", custom_flag=0):
	return {"price_source": setting, "use_custom_pricing": custom_flag, "provider": provider}


def patched(fake):
	modules = (cc_lookup, ps)
	return [patch.object(m, "frappe", fake) for m in modules]


class Patched(unittest.TestCase):
	def use(self, fake):
		self.fake = fake
		for p in patched(fake):
			p.start()
			self.addCleanup(p.stop)
		return fake


class TestResolverMatrix(unittest.TestCase):
	MODEL = (INH_M, "genai-prices", "LiteLLM")
	PROVIDER = (INH_P, "models.dev", "Automatic")
	GLOBAL = ("Automatic", "LiteLLM", "genai-prices")

	def test_three_by_three_most_specific_wins(self):
		for model, provider, glob in itertools.product(self.MODEL, self.PROVIDER, self.GLOBAL):
			info = ps.resolve_from_settings(model, provider, glob)
			if model != INH_M:
				want = (model, "model")
			elif provider != INH_P:
				want = (provider, "provider")
			else:
				want = (glob, "global")
			self.assertEqual((info["effective"], info["level"]), want, (model, provider, glob))
			self.assertEqual(
				(info["model_setting"], info["provider_setting"], info["global_setting"]), (model, provider, glob)
			)

	def test_custom_beats_every_level(self):
		for provider, glob in itertools.product(self.PROVIDER, self.GLOBAL):
			info = ps.resolve_from_settings("Custom", provider, glob)
			self.assertEqual((info["effective"], info["level"]), ("Custom", "model"))
			flagged = ps.resolve_from_settings(INH_M, provider, glob, custom=True)
			self.assertEqual(flagged["effective"], "Custom")

	def test_blank_and_invalid_values_inherit_or_default(self):
		info = ps.resolve_from_settings(None, None, "not a source")
		self.assertEqual((info["effective"], info["level"]), ("Automatic", "global"))

	def test_resolve_price_source_reads_all_three_levels(self):
		fake = FakeFrappe(
			models={"m": model_row()}, providers={"OpenAI": {"price_source": "models.dev"}}, global_source="LiteLLM"
		)
		with patch.object(ps, "frappe", fake):
			info = ps.resolve_price_source("m")
		self.assertEqual((info["effective"], info["level"], info["provider"]), ("models.dev", "provider", "OpenAI"))
		self.assertEqual(info["global_setting"], "LiteLLM")

	def test_unknown_model_uses_global(self):
		fake = FakeFrappe(global_source="genai-prices")
		with patch.object(ps, "frappe", fake):
			info = ps.resolve_price_source("missing")
		self.assertEqual((info["effective"], info["level"]), ("genai-prices", "global"))


GENAI = {
	"rates": {"input": 1.0, "output": 2.0, "cache_read": None, "cache_write": None},
	"tiered": False, "threshold": None, "tier_applied": False,
}


class PricedRun(Patched):
	"""Runs the real calculator against the fake store."""

	def price(self, fake, **kwargs):
		self.use(fake)
		kwargs.setdefault("model_name", "m")
		kwargs.setdefault("input_tokens", 1_000_000)
		kwargs.setdefault("output_tokens", 1_000_000)
		kwargs.setdefault("litellm_model", "openai/gpt-x")
		sync = {"fresh": True, "last_synced_at": "2026-12-10 00:00:00"}
		with patch.dict(sys.modules, {"litellm": fake_litellm()}), \
				patch.object(cc, "frappe", fake), patch.object(discount_apply, "_cc", return_value=cc), \
				patch.object(cc, "_is_local_model", return_value=False), \
				patch.object(price_sync, "get_genai_entry", return_value=GENAI), \
				patch.object(price_sync, "get_sync_meta", return_value=sync), \
				patch.object(price_sync, "get_modelsdev_meta", return_value={}), \
				patch.object(price_sync, "get_modelsdev_rates", return_value=None), \
				patch.object(price_sync, "pricing_version", return_value="v"), \
				patch.object(discounts, "resolve_discount", return_value=kwargs.pop("discount", None)):
			return cc.calculate_cost_detailed(**kwargs)

	def test_hierarchy_picks_the_price_list(self):
		cases = [
			(INH_M, INH_P, "LiteLLM", "litellm", "global"),
			(INH_M, "genai-prices", "LiteLLM", "genai_prices", "provider"),
			("LiteLLM", "genai-prices", "genai-prices", "litellm", "model"),
			(INH_M, INH_P, "genai-prices", "genai_prices", "global"),
		]
		for model, provider, glob, source, level in cases:
			fake = FakeFrappe({"m": model_row(model)}, {"OpenAI": {"price_source": provider}}, glob)
			with self.subTest(model=model, provider=provider, glob=glob):
				result = self.price(fake)
				self.assertEqual((result.source, result.price_source_level), (source, level))
				self.assertEqual(result.price_source_provider, "OpenAI")

	def test_snapshot_records_level_setting_and_concrete_list(self):
		fake = FakeFrappe({"m": model_row()}, {"OpenAI": {"price_source": INH_P}}, "Automatic")
		result = self.price(fake)
		acc = cc.CostAccumulator()
		acc.add(result, 1_000_000, 1_000_000)
		snap = acc.finalize()["snapshot"]
		self.assertEqual(snap["schema_version"], 2)
		self.assertEqual(
			(snap["price_source_level"], snap["price_source_setting"], snap["price_source_resolved"]),
			("global", "Automatic", "genai-prices"),
		)

	def test_provider_reported_comes_first_and_has_its_own_level(self):
		fake = FakeFrappe({"m": model_row("LiteLLM")}, {"OpenAI": {"price_source": "genai-prices"}}, "models.dev")
		result = self.price(fake, provider_cost=0.5)
		self.assertEqual((result.source, result.cost, result.price_source_level), ("provider_reported", 0.5, "provider_reported"))
		self.assertIsNone(result.price_source_setting)
		snap = cc.build_pricing_snapshot(result)
		self.assertEqual(snap["price_source_level"], "provider_reported")

	def test_custom_beats_all_and_is_never_discounted(self):
		fake = FakeFrappe({"m": model_row("Custom", custom_flag=1)}, {"OpenAI": {"price_source": "genai-prices"}}, "LiteLLM")
		rule = {"type": "percent", "percent": 50, "rule_ref": "r", "level": "row"}
		with patch.object(cc, "get_model_pricing", return_value=custom(1.0, 2.0)):
			result = self.price(fake, discount=rule)
		self.assertEqual((result.source, result.cost), ("custom", 3.0))
		self.assertFalse(result.discount["applied"])
		self.assertEqual((result.price_source_setting, result.price_source_level), ("Custom", "model"))

	def test_discount_applies_after_list_price_at_any_level(self):
		rule = {"type": "percent", "percent": 10, "rule_ref": "r", "level": "row"}
		for model, provider in ((INH_M, INH_P), (INH_M, "genai-prices"), ("genai-prices", INH_P)):
			fake = FakeFrappe({"m": model_row(model)}, {"OpenAI": {"price_source": provider}}, "genai-prices")
			with self.subTest(model=model, provider=provider):
				result = self.price(fake, discount=rule)
				self.assertAlmostEqual(result.list_cost, 3.0)
				self.assertAlmostEqual(result.cost, 2.7)
				self.assertTrue(result.discount["applied"])


class TestOldSnapshots(unittest.TestCase):
	def test_old_snapshot_without_level_fields_is_still_valid_json_shape(self):
		old = {"schema_version": 1, "source": "litellm", "price_list": "LiteLLM", "rates": {}}
		self.assertIsNone(old.get("price_source_level"))
		new = cc.build_pricing_snapshot(cc.CostResult(1.0, source="litellm"))
		for key in ("price_source_level", "price_source_setting", "price_source_provider", "price_source_resolved"):
			self.assertIn(key, new)


class TestCacheInvalidation(PricedRun):
	def test_provider_save_changes_next_priced_run_after_commit(self):
		fake = FakeFrappe({"m": model_row()}, {"OpenAI": {"price_source": INH_P}}, "LiteLLM")
		first = self.price(fake)
		self.assertEqual((first.source, first.price_source_level), ("litellm", "global"))
		self.assertIn("huf_model_price_meta:m", fake.store)
		# The provider is edited: the stale cache still serves until the commit lands.
		fake.providers["OpenAI"]["price_source"] = "genai-prices"
		from huf.huf.doctype.ai_provider import ai_provider

		with patch.object(ai_provider, "frappe", fake):
			ai_provider.AIProvider._invalidate_price_caches(MagicMock(name="OpenAI"))
		self.assertIn("huf_model_price_meta:m", fake.store)
		fake.commit()
		self.assertNotIn("huf_model_price_meta:m", fake.store)
		second = self.price(fake)
		self.assertEqual((second.source, second.price_source_level), ("genai_prices", "provider"))

	def test_agent_settings_save_clears_every_price_cache_after_commit(self):
		fake = FakeFrappe({"m": model_row()}, {"OpenAI": {}}, "LiteLLM")
		fake.store.update({
			"huf_model_price_meta:m": {"price_source": "x"},
			"huf_model_pricing:m": {},
			"huf_provider_discount:OpenAI": {},
			"unrelated": 1,
		})
		self.use(fake)
		from huf.huf.doctype.agent_settings import agent_settings

		agent_settings.AgentSettings.on_update(MagicMock())
		self.assertEqual(len(fake.store), 4)
		fake.commit()
		self.assertEqual(list(fake.store), ["unrelated"])

	def test_provider_trash_clears_caches_too(self):
		fake = FakeFrappe({"m": model_row()}, {"OpenAI": {}})
		fake.store["huf_model_pricing:m"] = {}
		self.use(fake)
		from huf.huf.doctype.ai_provider import ai_provider

		with patch.object(ai_provider, "frappe", fake):
			ai_provider.AIProvider.on_trash(MagicMock())
			ai_provider.AIProvider._invalidate_price_caches(MagicMock())
		fake.commit()
		self.assertNotIn("huf_model_pricing:m", fake.store)

	def test_no_per_process_memo_of_the_resolved_source(self):
		fake = FakeFrappe({"m": model_row()}, {"OpenAI": {"price_source": INH_P}}, "LiteLLM")
		self.use(fake)
		self.assertEqual(cc.get_model_price_meta("m")["price_source"], "LiteLLM")
		fake.store.clear()
		fake.global_source = "genai-prices"
		self.assertEqual(cc.get_model_price_meta("m")["price_source"], "genai-prices")


class TestValidation(unittest.TestCase):
	def test_agent_settings_rejects_custom_and_inherit(self):
		from huf.huf.doctype.agent_settings import agent_settings

		fake = FakeFrappe()
		for bad in ("Custom", INH_M, INH_P):
			doc = SimpleNamespace(get=lambda k, d=None, bad=bad: bad, default_price_source=bad)
			with patch.object(agent_settings, "frappe", fake), self.assertRaises(ValidationError):
				agent_settings.AgentSettings.validate(doc)
		doc = SimpleNamespace(get=lambda k, d=None: None, default_price_source=None)
		agent_settings.AgentSettings.validate(doc)
		self.assertEqual(doc.default_price_source, "Automatic")

	def test_provider_rejects_custom_and_model_inherit_value(self):
		from huf.huf.doctype.ai_provider import ai_provider

		fake = FakeFrappe()
		for bad in ("Custom", INH_M):
			doc = SimpleNamespace(get=lambda k, d=None, bad=bad: bad, price_source=bad)
			with patch.object(ai_provider, "frappe", fake), self.assertRaises(ValidationError):
				ai_provider.AIProvider.validate_price_source(doc)
		doc = SimpleNamespace(get=lambda k, d=None: None, price_source=None)
		ai_provider.AIProvider.validate_price_source(doc)
		self.assertEqual(doc.price_source, INH_P)

	def test_model_sync_inherit_default_and_custom(self):
		from huf.huf.doctype.ai_model import ai_model

		def sync(source, flag, is_new=True):
			values = {"price_source": source, "use_custom_pricing": flag}
			doc = SimpleNamespace(
				get=lambda k, d=None: values.get(k, d), is_new=lambda: is_new,
				has_value_changed=lambda k: False, price_source=source, use_custom_pricing=flag,
			)
			ai_model.AIModel._sync_price_source(doc)
			return doc.price_source, doc.use_custom_pricing

		self.assertEqual(sync(None, 0), (INH_M, 0))
		self.assertEqual(sync("Custom", 0), ("Custom", 1))
		self.assertEqual(sync(INH_M, 1), ("Custom", 1))
		self.assertEqual(sync("LiteLLM", 0), ("LiteLLM", 0))


class TestPermissionsAndApis(Patched):
	def _models(self):
		return [
			{"price_source": INH_M, "use_custom_pricing": 0, "n": 3},
			{"price_source": "LiteLLM", "use_custom_pricing": 0, "n": 2},
			{"price_source": "Custom", "use_custom_pricing": 1, "n": 1},
		]

	def test_provider_context_checks_permission_and_hides_model_names(self):
		from huf.huf.doctype.ai_provider import ai_provider

		fake = self.use(FakeFrappe(providers={"OpenAI": {"price_source": "genai-prices"}}, global_source="LiteLLM"))
		fake.get_list = MagicMock(return_value=self._models())
		with patch.object(ai_provider, "frappe", fake):
			out = ai_provider.get_price_source_context("OpenAI")
		self.assertEqual(fake.permission_calls, [("AI Provider", "read", "OpenAI", True)])
		self.assertEqual((out["inherit"], out["override"], out["custom"]), (3, 2, 1))
		self.assertEqual(out["by_source"], {"genai-prices": 3, "LiteLLM": 2, "Custom": 1})
		self.assertTrue(out["is_override"])
		self.assertNotIn("name", fake.get_list.call_args.kwargs["fields"])
		self.assertNotIn("model_name", fake.get_list.call_args.kwargs["fields"])
		self.assertEqual(fake.get_list.call_args.args[0], "AI Model")

	def test_global_settings_lists_overriding_providers_and_counts(self):
		from huf.huf.doctype.agent_settings import agent_settings

		fake = self.use(FakeFrappe(global_source="LiteLLM"))
		providers = [{"name": "A", "price_source": "genai-prices"}, {"name": "B", "price_source": INH_P}]
		models = [
			{"provider": "A", "price_source": INH_M, "use_custom_pricing": 0},
			{"provider": "B", "price_source": INH_M, "use_custom_pricing": 0},
			{"provider": "B", "price_source": "models.dev", "use_custom_pricing": 0},
			{"provider": "B", "price_source": "Custom", "use_custom_pricing": 1},
		]
		fake.get_list = MagicMock(side_effect=lambda doctype, **kw: providers if doctype == "AI Provider" else models)
		with patch.object(agent_settings, "frappe", fake):
			out = agent_settings.get_global_price_settings()
		self.assertEqual(out["default"], "LiteLLM")
		self.assertEqual(out["providers"], [{"name": "A", "setting": "genai-prices"}])
		self.assertEqual(out["counts"], {"models": 4, "global": 1, "provider": 1, "model": 1, "custom": 1})

	def test_set_global_price_source_is_system_manager_post_only(self):
		from huf.huf.doctype.agent_settings import agent_settings

		fake = FakeFrappe()
		fake.get_doc = MagicMock()
		fake.get_list = MagicMock(return_value=[])
		with patch.object(agent_settings, "frappe", fake), patch.object(ps, "frappe", fake):
			agent_settings.set_global_price_source("models.dev")
		self.assertEqual(fake.only_for_calls, ["System Manager"])
		doc = fake.get_doc.return_value
		self.assertEqual(doc.default_price_source, "models.dev")
		doc.save.assert_called_once()


class TestPatch(unittest.TestCase):
	def _run(self, rows):
		from huf.patches.v1 import ai_model_price_source_inherit as patch_mod

		conn = sqlite3.connect(":memory:")
		conn.execute("CREATE TABLE `tabAI Model` (name TEXT, price_source TEXT, use_custom_pricing INT)")
		conn.executemany("INSERT INTO `tabAI Model` VALUES (?,?,?)", rows)

		def sql(query, *a, **k):
			return conn.execute(query).fetchall()

		fake = SimpleNamespace(
			db=SimpleNamespace(has_column=lambda *a: True, sql=sql),
			logger=lambda *x: MagicMock(),
			clear_cache=MagicMock(),
		)
		with patch.object(patch_mod, "frappe", fake), patch.object(cc_lookup, "frappe", fake), \
				patch.object(cc_lookup, "clear_price_caches") as clear:
			patch_mod.execute()
		return conn, clear

	ROWS = [
		("a", "Automatic", 0), ("b", None, 0), ("c", "", 0), ("d", "LiteLLM", 0),
		("e", "Custom", 1), ("f", "Automatic", 1), ("g", "genai-prices", 0), ("h", INH_M, 0),
	]

	def test_only_automatic_or_blank_non_custom_models_convert(self):
		conn, _ = self._run(self.ROWS)
		got = dict(conn.execute("SELECT name, price_source FROM `tabAI Model`").fetchall())
		self.assertEqual(
			got,
			{"a": INH_M, "b": INH_M, "c": INH_M, "d": "LiteLLM", "e": "Custom", "f": "Automatic",
			 "g": "genai-prices", "h": INH_M},
		)

	def test_idempotent_and_clears_caches(self):
		conn, clear = self._run(self.ROWS)
		clear.assert_called_once()
		before = conn.execute("SELECT * FROM `tabAI Model` ORDER BY name").fetchall()
		from huf.patches.v1 import ai_model_price_source_inherit as patch_mod

		fake = SimpleNamespace(
			db=SimpleNamespace(has_column=lambda *a: True, sql=lambda q, *a, **k: conn.execute(q).fetchall()),
			logger=lambda *x: MagicMock(),
			clear_cache=MagicMock(),
		)
		with patch.object(patch_mod, "frappe", fake), patch.object(cc_lookup, "clear_price_caches"):
			patch_mod.execute()
		self.assertEqual(before, conn.execute("SELECT * FROM `tabAI Model` ORDER BY name").fetchall())

	def test_no_behaviour_change_for_converted_models(self):
		"""A model that was Automatic prices the same after the patch (provider and global default Automatic)."""
		before = ps.resolve_from_settings("Automatic", INH_P, "Automatic")
		after = ps.resolve_from_settings(INH_M, INH_P, "Automatic")
		self.assertEqual(before["effective"], after["effective"])


if __name__ == "__main__":
	unittest.main()
