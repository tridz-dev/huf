# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Price cross-check: rule, row lifecycle, naming, digest, isolation, permissions.

Pure python: frappe is stubbed; DB access is patched at the price_check helper level.
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "testing"))
import _stub_env  # noqa: E402

_stub_env.install()

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from huf.ai.price_sync import price_check as pc  # noqa: E402

import types  # noqa: E402


def fake_frappe(**attrs):
	"""A stand-in for the frappe module: the bench has the real one, plain checkouts a stub."""
	f = MagicMock(name="frappe")
	f.utils.today.return_value = "2026-12-12"
	f.utils.escape_html.side_effect = lambda s: s
	f.utils.now.return_value = "2026-12-12 10:00:00"
	for k, v in attrs.items():
		setattr(f, k, v)
	return f


def patched(fake):
	return patch.multiple(pc, frappe=fake, _=lambda s: s)


R = lambda i, o, cr=None, cw=None: {"input": i, "output": o, "cache_read": cr, "cache_write": cw}  # noqa: E731


class TestCompare(unittest.TestCase):
	def flags(self, active, other, pct=5.0, abs_=0.01):
		return pc.compare_rates("genai_prices", active, {"litellm": other}, pct, abs_)

	def test_equal_rates_not_flagged(self):
		self.assertEqual(self.flags(R(2, 10), R(2, 10)), [])

	def test_both_thresholds_required(self):
		# 4% (below pct) and 0.4 abs (above abs): not flagged
		self.assertEqual(self.flags(R(10, 10), R(10.4, 10)), [])
		# 50% but 0.005 abs: not flagged
		self.assertEqual(self.flags(R(0.01, 0.01), R(0.015, 0.01)), [])
		# above both: flagged
		flags = self.flags(R(10, 10), R(11, 10))
		self.assertEqual([f["field"] for f in flags], ["input"])
		self.assertAlmostEqual(flags[0]["diff_pct"], 10.0)

	def test_each_field_checked(self):
		flags = self.flags(R(2, 10, 0.5, 2.5), R(4, 20, 1.5, 5.0))
		self.assertEqual([f["field"] for f in flags], ["input", "output", "cache_read", "cache_write"])

	def test_active_zero_or_missing_flags_when_other_above_abs(self):
		self.assertEqual(len(self.flags(R(0, 10), R(1, 10))), 1)
		flags = self.flags(R(None, 10), R(1, 10))
		self.assertEqual(flags[0]["diff_pct"], pc.MAX_DIFF_PCT)
		self.assertEqual(self.flags(R(0, 10), R(0.005, 10)), [])

	def test_blank_active_cache_compared_as_input_rate(self):
		# active has no cache rates: they bill at input (2.0); litellm cache defaults to the same.
		self.assertEqual(self.flags(R(2, 10), R(2, 10, 2, 2)), [])

	def test_custom_active_compared_with_lists(self):
		flags = pc.compare_rates("custom", R(1, 2), {"genai_prices": R(2, 2), "litellm": R(1, 2)})
		self.assertEqual([(f["other_source"], f["field"]) for f in flags], [("genai_prices", "input")])

	def test_missing_other_rate_skipped(self):
		self.assertEqual(self.flags(R(2, 10, 0.5), R(2, 10, None)), [])

	def test_no_active_rates(self):
		self.assertEqual(pc.compare_rates("x", None, {"litellm": R(1, 1)}), [])


class TestName(unittest.TestCase):
	def test_stable_and_distinct(self):
		a = pc.discrepancy_name("m", "input", "genai_prices", "litellm")
		self.assertEqual(a, pc.discrepancy_name("m", "input", "genai_prices", "litellm"))
		self.assertNotEqual(a, pc.discrepancy_name("m", "output", "genai_prices", "litellm"))
		self.assertNotEqual(a, pc.discrepancy_name("m", "input", "litellm", "genai_prices"))
		self.assertTrue(a.startswith("pd-"))


def flag(field="input", active="genai_prices", other="litellm", a=2.0, o=4.0):
	return {"field": field, "active_source": active, "other_source": other,
		"active_rate": a, "other_rate": o, "diff_pct": 100.0}


class TestPlan(unittest.TestCase):
	def name(self, f="input"):
		return pc.discrepancy_name("m", f, "genai_prices", "litellm")

	def test_create_update_resolve_reopen(self):
		now = "2026-12-12 10:00:00"
		plan = pc.plan_changes({}, {"m": [flag()]}, {"m"}, now)
		self.assertEqual(len(plan["create"]), 1)
		self.assertEqual(plan["create"][0]["status"], "Open")
		self.assertEqual(plan["create"][0]["name"], self.name())

		existing = {self.name(): {"status": "Open", "ai_model": "m"}}
		plan = pc.plan_changes(existing, {"m": [flag(o=5.0)]}, {"m"}, now)
		self.assertEqual((len(plan["create"]), len(plan["update"])), (0, 1))
		self.assertEqual(plan["update"][0]["other_rate"], 5.0)
		self.assertNotIn("status", plan["update"][0])

		plan = pc.plan_changes(existing, {"m": []}, {"m"}, now)
		self.assertEqual(plan["resolve"], [self.name()])

		resolved = {self.name(): {"status": "Resolved", "ai_model": "m"}}
		plan = pc.plan_changes(resolved, {"m": [flag()]}, {"m"}, now)
		self.assertEqual([r["name"] for r in plan["reopen"]], [self.name()])
		self.assertEqual(plan["create"], [])

	def test_acknowledged_stays_acknowledged_and_resolves(self):
		ack = {self.name(): {"status": "Acknowledged", "ai_model": "m"}}
		plan = pc.plan_changes(ack, {"m": [flag()]}, {"m"}, "now")
		self.assertEqual(len(plan["update"]), 1)
		self.assertEqual(plan["reopen"], [])
		self.assertEqual(pc.plan_changes(ack, {"m": []}, {"m"}, "now")["resolve"], [self.name()])

	def test_out_of_scope_model_resolves_but_never_creates(self):
		existing = {self.name(): {"status": "Open", "ai_model": "m"}}
		plan = pc.plan_changes(existing, {"m": []}, set(), "now")
		self.assertEqual(plan["resolve"], [self.name()])
		plan = pc.plan_changes({}, {"m": [flag()]}, set(), "now")
		self.assertEqual(plan["create"], [])

	def test_unchecked_model_left_alone(self):
		existing = {self.name(): {"status": "Open", "ai_model": "m"}}
		plan = pc.plan_changes(existing, {}, {"m"}, "now")
		self.assertEqual(plan["resolve"], [])

	def test_rows_for_other_flag_resolve_when_no_longer_flagged(self):
		existing = {self.name("input"): {"status": "Open", "ai_model": "m"},
			self.name("output"): {"status": "Open", "ai_model": "m"}}
		plan = pc.plan_changes(existing, {"m": [flag("input")]}, {"m"}, "now")
		self.assertEqual(plan["resolve"], [self.name("output")])


class TestRunPriceCheck(unittest.TestCase):
	def run_job(self, settings=None, collected=None, existing=None, scope=("m",), digest=None, exists=True):
		settings = settings or {"enabled": True, "tolerance_pct": 5, "tolerance_abs": 0.01, "lookback_days": 30}
		with patch.object(pc, "get_settings", return_value=settings), \
				patch.object(pc, "_existing_rows", return_value=existing or {}), \
				patch.object(pc, "models_in_scope", return_value=set(scope)), \
				patch.object(pc, "collect_rates", return_value=collected) as collect, \
				patch.object(pc, "_apply") as apply, \
				patch.object(pc, "send_digest", return_value=digest or {"sent": 0}) as digest_mock, \
				patched(fake_frappe()) as _p:
			out = pc.run_price_check()
		return out, collect, apply, digest_mock

	def test_flag_off_is_noop(self):
		out, collect, apply, digest = self.run_job(settings={"enabled": False})
		self.assertEqual(out, {"skipped": "disabled"})
		collect.assert_not_called()
		apply.assert_not_called()
		digest.assert_not_called()

	def test_seeded_discrepancy_creates_one_open_row(self):
		out, _, apply, digest = self.run_job(collected=("genai_prices", R(2, 10), {"litellm": R(4, 10)}))
		plan = apply.call_args[0][0]
		self.assertEqual(len(plan["create"]), 1)
		self.assertEqual(plan["create"][0]["field"], "input")
		digest.assert_called_once()
		self.assertEqual(out["create"], 1)

	def test_model_error_isolated(self):
		with patch.object(pc, "collect_rates", side_effect=RuntimeError("x")), \
				patch.object(pc, "get_settings", return_value={"enabled": True, "tolerance_pct": 5, "tolerance_abs": 0.01, "lookback_days": 1}), \
				patch.object(pc, "_existing_rows", return_value={}), \
				patch.object(pc, "models_in_scope", return_value={"m"}), \
				patch.object(pc, "_apply"), patch.object(pc, "send_digest", return_value={}), \
				patched(fake_frappe()):
			out = pc.run_price_check()
		self.assertEqual(out["errors"], 1)

	def test_sync_all_prices_survives_price_check_failure(self):
		from huf.ai import price_sync

		ok = {"ok": True, "status": "ok"}
		with patch.object(price_sync, "sync_genai_prices", return_value=ok), \
				patch.object(price_sync, "sync_modelsdev_prices", return_value=ok), \
				patch.object(pc, "run_price_check", side_effect=RuntimeError("boom")), \
				patch.object(price_sync.frappe, "log_error") as log:
			result = price_sync.sync_all_prices()
		self.assertTrue(result["ok"])
		log.assert_called_once()

	def test_sync_all_prices_calls_price_check(self):
		from huf.ai import price_sync

		ok = {"ok": True, "status": "ok"}
		with patch.object(price_sync, "sync_genai_prices", return_value=ok), \
				patch.object(price_sync, "sync_modelsdev_prices", return_value=ok), \
				patch.object(pc, "run_price_check") as run:
			price_sync.sync_all_prices()
		run.assert_called_once()


class TestActiveZero(unittest.TestCase):
	def test_flag_carries_active_zero(self):
		zero = pc.compare_rates("genai_prices", R(0, 10), {"litellm": R(1, 10)})
		self.assertTrue(zero[0]["active_zero"])
		self.assertEqual(zero[0]["diff_pct"], pc.MAX_DIFF_PCT)
		none = pc.compare_rates("genai_prices", R(None, 10), {"litellm": R(1, 10)})
		self.assertTrue(none[0]["active_zero"])
		nonzero = pc.compare_rates("genai_prices", R(10, 10), {"litellm": R(11, 10)})
		self.assertFalse(nonzero[0]["active_zero"])

	def test_new_row_does_not_get_unknown_field(self):
		flags = pc.compare_rates("genai_prices", R(0, 10), {"litellm": R(1, 10)})
		plan = pc.plan_changes({}, {"m": flags}, {"m"}, "now")
		self.assertNotIn("active_zero", plan["create"][0])

	def test_api_rows_expose_active_zero(self):
		fake = fake_frappe()
		fake.get_all.return_value = [{"name": "a", "active_rate": 0.0}, {"name": "b", "active_rate": 2.0}]
		with patched(fake):
			rows = pc.list_discrepancies()
			model_rows = pc.get_model_discrepancies("m")
		self.assertEqual([r["active_zero"] for r in rows], [True, False])
		self.assertEqual([r["active_zero"] for r in model_rows], [True, False])


class TestApplyDuplicate(unittest.TestCase):
	def test_insert_race_falls_back_to_update(self):
		fake = fake_frappe()
		doc = MagicMock()
		doc.insert.side_effect = pc.DuplicateEntryError("pd-1")
		fake.new_doc.return_value = doc
		item = {"name": "pd-1", "ai_model": "m", "active_rate": 1.0, "other_rate": 2.0, "diff_pct": 100.0,
			"last_seen": "now", "status": "Open"}
		with patched(fake):
			pc._apply({"create": [item], "update": [], "reopen": [], "resolve": []}, "now")
		fake.db.set_value.assert_called_once_with(
			pc.DOCTYPE, "pd-1", {"active_rate": 1.0, "other_rate": 2.0, "diff_pct": 100.0, "last_seen": "now"},
			update_modified=False,
		)

	def test_other_insert_errors_still_raise(self):
		fake = fake_frappe()
		fake.new_doc.return_value.insert.side_effect = RuntimeError("db down")
		with patched(fake), self.assertRaises(RuntimeError):
			pc._apply({"create": [{"name": "x"}], "update": [], "reopen": [], "resolve": []}, "now")


class TestDigest(unittest.TestCase):
	def setUp(self):
		self.cache = {}
		cache = MagicMock()
		cache.make_key.side_effect = lambda k: "site|" + k
		self.set_calls = []

		def set_nx(k, v, nx=False, ex=None):
			self.set_calls.append((k, nx, ex))
			if nx and k in self.cache:
				return None
			self.cache[k] = v
			return True

		cache.set.side_effect = set_nx
		cache.delete.side_effect = lambda k: self.cache.pop(k, None)
		self.fake = fake_frappe()
		self.fake.cache.return_value = cache
		self.enq = MagicMock()
		mods = {}
		for name in (
			"frappe.desk",
			"frappe.desk.doctype",
			"frappe.desk.doctype.notification_log",
		):
			mods[name] = sys.modules.get(name) or types.ModuleType(name)
		leaf = types.ModuleType("frappe.desk.doctype.notification_log.notification_log")
		leaf.enqueue_create_notification = self.enq
		mods[leaf.__name__] = leaf
		for patcher in (
			patched(self.fake),
			patch.dict(sys.modules, mods),
			patch.object(pc, "system_manager_users", return_value=["a@x.com", "b@x.com"]),
		):
			patcher.start()
			self.addCleanup(patcher.stop)
		self.rows = [{"name": "pd-1", "ai_model": "gpt-x", "active_source": "genai_prices", "other_source": "litellm"}]

	def send(self, rows):
		self.fake.get_all.return_value = rows
		return pc.send_digest()

	def test_one_notification_per_system_manager_then_deduped(self):
		out = self.send(self.rows)
		self.assertEqual(out["sent"], 2)
		self.assertEqual([c.args[0] for c in self.enq.call_args_list], [["a@x.com"], ["b@x.com"]])
		self.fake.db.set_value.assert_called_with(pc.DOCTYPE, "pd-1", "notified_on", "2026-12-12", update_modified=False)
		self.assertEqual(self.fake.publish_realtime.call_count, 2)
		self.enq.reset_mock()
		out2 = self.send(self.rows)
		self.assertEqual(out2["sent"], 0)
		self.enq.assert_not_called()

	def test_day_is_claimed_atomically_with_expiry(self):
		self.send(self.rows)
		self.assertEqual(self.set_calls, [("site|huf:price_check:digest:2026-12-12", True, 172800)])

	def test_second_overlapping_run_cannot_claim_so_sends_nothing(self):
		self.cache["site|huf:price_check:digest:2026-12-12"] = 1  # another run holds today's claim
		out = self.send(self.rows)
		self.assertEqual(out, {"sent": 0, "reason": "already sent today"})
		self.enq.assert_not_called()
		self.fake.get_all.assert_not_called()
		self.fake.db.set_value.assert_not_called()

	def test_rows_stamped_before_any_notification_goes_out(self):
		order = []
		self.fake.db.set_value.side_effect = lambda *a, **k: order.append("stamp")
		self.enq.side_effect = lambda *a, **k: order.append("send")
		self.send(self.rows)
		self.assertEqual(order[0], "stamp")
		self.assertLess(order.index("stamp"), order.index("send"))

	def test_claim_released_when_nothing_was_sent(self):
		self.send([])
		self.assertEqual(self.cache, {})
		out = self.send(self.rows)  # news arrives later the same day
		self.assertEqual(out["sent"], 2)

	def test_filters_only_open_unnotified_rows(self):
		self.send(self.rows)
		filters = self.fake.get_all.call_args.kwargs["filters"]
		self.assertEqual(filters["status"], "Open")
		self.assertEqual(filters["notified_on"], ["is", "not set"])

	def test_nothing_new_sends_nothing(self):
		out = self.send([])
		self.assertEqual(out["sent"], 0)
		self.enq.assert_not_called()

	def test_digest_copy(self):
		self.assertEqual(
			pc.digest_lines(self.rows),
			["Price for gpt-x in your active list (genai-prices) differs from LiteLLM. Review and set a custom price if needed."],
		)


class TestPermissions(unittest.TestCase):
	def test_apis_require_system_manager(self):
		fake = fake_frappe()
		fake.only_for.side_effect = PermissionError("denied")
		with patched(fake):
			for fn, args in ((pc.list_discrepancies, ()), (pc.acknowledge, ("pd-1",)), (pc.get_model_discrepancies, ("m",))):
				with self.assertRaises(PermissionError):
					fn(*args)
		fake.db.set_value.assert_not_called()

	def test_acknowledge_sets_status_and_user(self):
		fake = fake_frappe()
		fake.db.get_value.side_effect = lambda dt, n, f: {"status": "Open", "notified_on": None}[f]
		fake.session.user = "admin@x.com"
		with patched(fake):
			out = pc.acknowledge("pd-1")
		self.assertEqual(out, {"acknowledged": ["pd-1"]})
		values = fake.db.set_value.call_args[0][2]
		self.assertEqual((values["status"], values["acknowledged_by"]), ("Acknowledged", "admin@x.com"))
		self.assertEqual(values["notified_on"], "2026-12-12")

	def test_acknowledge_skips_resolved(self):
		fake = fake_frappe()
		fake.db.get_value.return_value = "Resolved"
		with patched(fake):
			self.assertEqual(pc.acknowledge("pd-1"), {"acknowledged": []})
		fake.db.set_value.assert_not_called()

	def test_list_hides_resolved_by_default(self):
		fake = fake_frappe()
		with patched(fake):
			pc.list_discrepancies()
		self.assertEqual(fake.get_all.call_args.kwargs["filters"], {"status": ["!=", "Resolved"]})


if __name__ == "__main__":
	unittest.main()
