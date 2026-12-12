"""Deterministic T0 tests for run_budget: frozen clock, cap boundaries, policy merging, rebuild.

No DB, network or LLM. ``frappe`` inside ``run_budget`` is replaced by a small fake so the
tests need no bound site.
"""

import json
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai import run_budget as rb

NOW = datetime(2026, 1, 15, 12, 0, 0)


class FrozenDatetime(datetime):
	@classmethod
	def now(cls, tz=None):
		return NOW


class _Throw(Exception):
	pass


def _throw(msg, exc=None):
	raise (exc or frappe.ValidationError)(msg)


class FakeFrappe:
	"""Just the surface run_budget touches."""

	ValidationError = frappe.ValidationError

	def __init__(self, singles=None, conf=None, site="t.local", site_config=None, hooks=None, attrs=None, parents=None):
		self.singles = singles or {}
		self.local = SimpleNamespace(conf=conf if conf is not None else {}, site=site)
		self._site_config = site_config
		self._hooks = hooks or []
		self._attrs = attrs or {}
		self._parents = parents or {}
		self.db = SimpleNamespace(get_single_value=lambda dt, f: self.singles.get(f), get_list=self._get_list)
		self.prior_runs = []
		self.logged = []

	def _get_list(self, *a, **k):
		if isinstance(self.prior_runs, Exception):
			raise self.prior_runs
		return self.prior_runs

	throw = staticmethod(_throw)

	def get_hooks(self, name):
		return self._hooks

	def get_attr(self, path):
		return self._attrs[path]

	def get_site_config(self):
		if isinstance(self._site_config, Exception):
			raise self._site_config
		return self._site_config or {}

	def logger(self, _name):
		return SimpleNamespace(error=lambda *a, **k: self.logged.append(a), warning=lambda *a, **k: self.logged.append(a))

	def get_value(self, doctype, name, fields, as_dict=False):
		return self._parents[name]

	def parse_json(self, s):
		return json.loads(s)


class Base(unittest.TestCase):
	def use(self, **kw):
		fake = FakeFrappe(**kw)
		for p in (patch.object(rb, "frappe", fake), patch.object(rb, "datetime", FrozenDatetime)):
			p.start()
			self.addCleanup(p.stop)
		return fake

	def budget(self, **kw):
		args = dict(deadline_at=NOW + timedelta(seconds=60), max_turns_ceiling=5, depth=0, ancestry=[], spend_cap_usd=0)
		args.update(kw)
		return rb.RunBudget(**args)


class TestDeadlineFrozenClock(Base):
	def setUp(self):
		self.use()

	def test_exactly_at_deadline_is_not_exceeded(self):
		self.assertFalse(self.budget(deadline_at=NOW).is_deadline_exceeded())

	def test_one_microsecond_past_deadline_is_exceeded(self):
		self.assertTrue(self.budget(deadline_at=NOW - timedelta(microseconds=1)).is_deadline_exceeded())

	def test_none_deadline_never_expires(self):
		b = self.budget(deadline_at=None)
		self.assertFalse(b.is_deadline_exceeded())
		b.check_deadline()

	def test_check_deadline_raises_budget_exceeded_when_expired(self):
		with self.assertRaises(rb.RunBudgetExceeded) as cm:
			self.budget(deadline_at=NOW - timedelta(seconds=1)).check_deadline()
		self.assertIn("deadline", str(cm.exception).lower())

	def test_kill_switch_wins_over_expired_deadline(self):
		b = self.budget(deadline_at=NOW - timedelta(seconds=1))
		b.ai_disabled = True
		with self.assertRaises(rb.AIDisabled) as cm:
			b.check_deadline()
		self.assertEqual(str(cm.exception), rb.AI_DISABLED)

	def test_ai_disabled_is_a_budget_exceeded(self):
		self.assertTrue(issubclass(rb.AIDisabled, rb.RunBudgetExceeded))


class TestSpendBoundaries(Base):
	def setUp(self):
		self.use()

	def test_exactly_at_cap_passes(self):
		self.budget(spend_cap_usd=0.75).check_spend(0.75)

	def test_cumulative_exactly_at_cap_passes(self):
		b = self.budget(spend_cap_usd=0.75)
		b.spend_so_far_usd = 0.25
		b.check_spend(0.5)

	def test_one_ulp_over_cap_raises(self):
		with self.assertRaises(rb.RunBudgetExceeded):
			self.budget(spend_cap_usd=0.75).check_spend(0.7500000001)

	def test_zero_estimate_when_already_over_cap_raises(self):
		b = self.budget(spend_cap_usd=1.0)
		b.spend_so_far_usd = 1.5
		with self.assertRaises(rb.RunBudgetExceeded):
			b.check_spend(0.0)

	def test_zero_estimate_at_cap_passes(self):
		b = self.budget(spend_cap_usd=1.0)
		b.spend_so_far_usd = 1.0
		b.check_spend(0.0)

	def test_zero_cap_is_unlimited_even_with_huge_spend(self):
		b = self.budget(spend_cap_usd=0)
		b.spend_so_far_usd = 1e9
		b.check_spend(1e9)

	def test_negative_estimate_is_a_refund(self):
		b = self.budget(spend_cap_usd=1.0)
		b.spend_so_far_usd = 1.0
		b.check_spend(-0.5)


class TestDepth(Base):
	def test_default_max_depth_is_five(self):
		self.use(singles={})
		b = self.budget(depth=4)
		b.check_depth()
		b.current_depth = 5
		with self.assertRaises(rb.RunBudgetExceeded):
			b.check_depth()

	def test_settings_max_depth_zero_falls_back_to_five(self):
		self.use(singles={"max_depth": "0"})
		self.budget(depth=4).check_depth()

	def test_explicit_max_depth_overrides_settings(self):
		self.use(singles={"max_depth": "9"})
		with self.assertRaises(rb.RunBudgetExceeded):
			self.budget(depth=1).check_depth(max_depth=1)


class TestLowestCap(unittest.TestCase):
	def test_table(self):
		for caps, want in [((), 0), ((0,), 0), ((0, 0), 0), ((5, 0), 5), ((0, 5), 5), ((5, 3), 3), ((3, 3), 3), ((-1, 4), 4)]:
			with self.subTest(caps=caps):
				self.assertEqual(rb._lowest_cap(*caps), want)


class TestMaxTurns(Base):
	def test_table(self):
		cases = [
			({}, 0, 20), ({}, None, 20), ({"max_turns_ceiling": "5"}, 0, 5), ({"max_turns_ceiling": "5"}, 9, 5),
			({"max_turns_ceiling": "5"}, 3, 3), ({"max_turns_ceiling": "50"}, 30, 30), ({}, -3, 1), ({}, "7", 7),
		]
		for singles, agent_turns, want in cases:
			with self.subTest(singles=singles, agent=agent_turns):
				self.use(singles=singles)
				self.assertEqual(rb.effective_max_turns(agent_turns), want)
				patch.stopall()


class TestSiteSwitch(Base):
	def test_cached_conf_off(self):
		self.use(conf={"huf_ai_disabled": "1"})
		self.assertTrue(rb._site_switch_off())

	def test_conf_zero_string_is_on(self):
		self.use(conf={"huf_ai_disabled": "0"}, site_config={})
		self.assertFalse(rb._site_switch_off())

	def test_file_off_while_cache_on_stops_a_running_process(self):
		self.use(conf={}, site_config={"huf_ai_disabled": 1})
		self.assertTrue(rb._site_switch_off())

	def test_unreadable_file_keeps_cached_value(self):
		self.use(conf={}, site_config=OSError("boom"))
		self.assertFalse(rb._site_switch_off())
		patch.stopall()
		self.use(conf={"huf_ai_disabled": 1}, site_config=OSError("boom"))
		self.assertTrue(rb._site_switch_off())

	def test_no_site_bound_is_never_off(self):
		self.use(conf={}, site=None, site_config={"huf_ai_disabled": 1})
		self.assertFalse(rb._site_switch_off())


class TestAiPolicy(Base):
	def _policy(self, providers, agent="A"):
		hooks = list(providers)
		self.use(hooks=hooks, attrs={k: v for k, v in providers.items()})
		return rb.ai_policy(agent)

	def test_no_providers_is_enabled_unlimited(self):
		self.assertEqual(self._policy({}), {"enabled": True, "spend_cap_usd": 0.0})

	def test_provider_returning_none_is_skipped(self):
		self.assertEqual(self._policy({"p": lambda agent: None}), {"enabled": True, "spend_cap_usd": 0.0})

	def test_lowest_positive_cap_wins_and_zero_is_ignored(self):
		got = self._policy({"a": lambda agent: {"spend_cap_usd": 9}, "b": lambda agent: {"spend_cap_usd": 0}, "c": lambda agent: {"spend_cap_usd": "2.5"}})
		self.assertEqual(got["spend_cap_usd"], 2.5)

	def test_any_provider_can_disable(self):
		got = self._policy({"a": lambda agent: {"enabled": True}, "b": lambda agent: {"enabled": False}})
		self.assertFalse(got["enabled"])

	def test_failing_provider_fails_closed(self):
		def boom(agent):
			raise RuntimeError("x")

		fake_logged = self._policy({"a": boom, "b": lambda agent: {"spend_cap_usd": 3}})
		self.assertFalse(fake_logged["enabled"])
		self.assertEqual(fake_logged["spend_cap_usd"], 3)

	def test_provider_receives_agent_name(self):
		seen = []
		self._policy({"a": lambda agent: seen.append(agent)}, agent="Bot")
		self.assertEqual(seen, ["Bot"])

	def test_site_switch_short_circuits_providers(self):
		self.use(conf={"huf_ai_disabled": 1}, hooks=["a"], attrs={"a": lambda agent: {"spend_cap_usd": 1}})
		self.assertEqual(rb.ai_policy("A"), {"enabled": False, "spend_cap_usd": 0.0})

	def test_assert_ai_enabled_raises_ai_disabled(self):
		self.use(conf={"huf_ai_disabled": 1})
		with self.assertRaises(rb.AIDisabled):
			rb.assert_ai_enabled("A")


class TestFromAgent(Base):
	def agent(self, turns=10):
		return SimpleNamespace(name="A", max_turns=turns)

	def test_deadline_uses_settings_and_frozen_clock(self):
		self.use(singles={"deadline_seconds": "120"})
		self.assertEqual(rb.RunBudget.from_agent(self.agent()).deadline_at, NOW + timedelta(seconds=120))

	def test_deadline_falls_back_to_900_when_unset_or_zero(self):
		for v in (None, 0, "0", ""):
			with self.subTest(v=v):
				self.use(singles={"deadline_seconds": v})
				self.assertEqual(rb.RunBudget.from_agent(self.agent()).deadline_at, NOW + timedelta(seconds=900))
				patch.stopall()

	def test_explicit_deadline_secs_wins(self):
		self.use(singles={"deadline_seconds": 120})
		self.assertEqual(rb.RunBudget.from_agent(self.agent(), deadline_secs=5).deadline_at, NOW + timedelta(seconds=5))

	def test_unset_spend_cap_is_unlimited_not_a_default(self):
		self.use(singles={})
		self.assertEqual(rb.RunBudget.from_agent(self.agent()).spend_cap_usd, 0)

	def test_site_cap_vs_policy_cap_lowest_wins(self):
		for site, pol, want in [(10, 5, 5), (0, 5, 5), (5, 0, 5), (3, 7, 3), (0, 0, 0)]:
			with self.subTest(site=site, pol=pol):
				self.use(singles={"spend_cap_usd": site}, hooks=["p"], attrs={"p": lambda agent, c=pol: {"spend_cap_usd": c}})
				self.assertEqual(rb.RunBudget.from_agent(self.agent()).spend_cap_usd, want)
				patch.stopall()

	def test_disabled_site_raises_before_building(self):
		self.use(conf={"huf_ai_disabled": 1})
		with self.assertRaises(rb.AIDisabled):
			rb.RunBudget.from_agent(self.agent())

	def test_max_turns_clipped_to_ceiling(self):
		self.use(singles={"max_turns_ceiling": 4})
		self.assertEqual(rb.RunBudget.from_agent(self.agent(99)).max_turns_ceiling, 4)

	def test_child_inherits_ancestry_and_depth(self):
		self.use(parents={"R1": {"budget_ancestry": json.dumps(["R0"]), "budget_depth": 1}})
		b = rb.RunBudget.from_agent(self.agent(), parent_run_id="R1")
		self.assertEqual((b.ancestry, b.current_depth), (["R0", "R1"], 2))

	def test_parent_without_budget_fields_is_depth_one(self):
		self.use(parents={"R1": {"budget_ancestry": None, "budget_depth": None}})
		b = rb.RunBudget.from_agent(self.agent(), parent_run_id="R1")
		self.assertEqual((b.ancestry, b.current_depth), (["R1"], 1))


class TestFromRunDoc(Base):
	def test_missing_deadline_gets_900s_from_frozen_now(self):
		self.use()
		self.assertEqual(rb.RunBudget.from_run_doc({}).deadline_at, NOW + timedelta(seconds=900))

	def test_string_deadline_is_parsed(self):
		self.use()
		b = rb.RunBudget.from_run_doc({"budget_deadline_at": "2026-01-15 12:00:30"})
		self.assertEqual(b.deadline_at, NOW + timedelta(seconds=30))

	def test_ancestry_json_string_and_empty(self):
		self.use()
		self.assertEqual(rb.RunBudget.from_run_doc({"budget_ancestry": '["a","b"]'}).ancestry, ["a", "b"])
		self.assertEqual(rb.RunBudget.from_run_doc({"budget_ancestry": None}).ancestry, [])

	def test_spend_so_far_none_is_zero_and_persisted_value_is_kept(self):
		self.use()
		self.assertEqual(rb.RunBudget.from_run_doc({"budget_spend_usd": None}).spend_so_far_usd, 0.0)
		self.assertEqual(rb.RunBudget.from_run_doc({"budget_spend_usd": 0.4}).spend_so_far_usd, 0.4)

	def test_resumed_run_counts_prior_spend_against_cap(self):
		self.use(singles={"spend_cap_usd": 1.0})
		b = rb.RunBudget.from_run_doc({"budget_spend_usd": 0.75})
		b.check_spend(0.25)
		with self.assertRaises(rb.RunBudgetExceeded):
			b.check_spend(0.26)

	def test_killed_site_marks_budget_and_check_deadline_raises(self):
		self.use(conf={"huf_ai_disabled": 1})
		b = rb.RunBudget.from_run_doc({"budget_deadline_at": NOW + timedelta(seconds=60)})
		self.assertTrue(b.ai_disabled)
		with self.assertRaises(rb.AIDisabled):
			b.check_deadline()

	def test_depth_defaults_to_zero(self):
		self.use()
		self.assertEqual(rb.RunBudget.from_run_doc({"budget_depth": None}).current_depth, 0)


if __name__ == "__main__":
	unittest.main()
