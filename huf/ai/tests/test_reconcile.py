# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Reconciliation math, coverage, calibration hints (display-only) and API gating."""

import copy
import os
import sys
import unittest
from datetime import date, datetime
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "testing"))
import _stub_env  # noqa: E402

_stub_env.install()

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from huf.ai.billing import api, reconcile  # noqa: E402


def est(day, model, net, lst=None, runs=1):
	return {"date": day, "model": model, "net": net, "list": net if lst is None else lst, "runs": runs}


def bill(day, model, amount, ai_model=None):
	return {"date": day, "model": model, "ai_model": ai_model, "amount": amount, "currency": "USD", "billing_account": "a"}


class TestBuild(unittest.TestCase):
	def setUp(self):
		self.estimated = [
			est("2026-12-10", "gpt-4.1", 9.0, 10.0, 5),
			est("2026-12-11", "gpt-4.1", 9.0, 10.0, 5),
			est("2026-12-12", "gpt-4.1", 4.0, 4.0, 2),  # day not synced
		]
		self.billed = [
			bill("2026-12-10", "gpt-4.1-2025", 10.0, "gpt-4.1"),
			bill("2026-12-11", "gpt-4.1-2025", 10.0, "gpt-4.1"),
			bill("2026-12-10", "mystery-model", 2.5),
		]

	def test_rows_totals_and_variance_to_the_cent(self):
		out = reconcile.build_reconciliation(self.estimated, self.billed)
		row = next(r for r in out["rows"] if r["date"] == "2026-12-10" and r["model"] == "gpt-4.1")
		self.assertEqual((row["estimated_net"], row["estimated_list"], row["billed"]), (9.0, 10.0, 10.0))
		self.assertEqual((row["variance"], row["variance_pct"], row["runs"]), (1.0, 10.0, 5))
		self.assertEqual(out["totals"]["billed"], 22.5)
		self.assertEqual(out["totals"]["estimated_net"], 22.0)
		self.assertEqual(out["totals"]["variance"], 0.5)
		self.assertEqual(out["totals"]["variance_pct"], 2.22)

	def test_unmapped_models_flagged_in_coverage(self):
		out = reconcile.build_reconciliation(self.estimated, self.billed)
		cov = out["coverage"]
		self.assertEqual(cov["unmapped_models"], [{"model": "mystery-model", "billed": 2.5}])
		self.assertEqual(cov["billed_mapped_share"], round(20 / 22.5, 4))
		self.assertEqual(cov["synced_days"], 2)
		self.assertEqual(cov["estimated_in_synced_days_share"], round(18 / 22, 4))
		mystery = next(r for r in out["rows"] if r["model"] == "mystery-model")
		self.assertFalse(mystery["mapped"])
		self.assertEqual(mystery["estimated_net"], 0.0)

	def test_group_by_model_and_day(self):
		by_model = reconcile.build_reconciliation(self.estimated, self.billed, "model")
		gpt = next(r for r in by_model["rows"] if r["model"] == "gpt-4.1")
		self.assertEqual((gpt["billed"], gpt["estimated_net"], gpt["runs"]), (20.0, 22.0, 12))
		by_day = reconcile.build_reconciliation(self.estimated, self.billed, "day")
		d10 = next(r for r in by_day["rows"] if r["date"] == "2026-12-10")
		self.assertEqual((d10["billed"], d10["estimated_net"]), (12.5, 9.0))
		self.assertEqual(reconcile.build_reconciliation([], [], "bogus")["rows"], [])

	def test_empty_data(self):
		out = reconcile.build_reconciliation([], [])
		self.assertEqual(out["totals"]["billed"], 0)
		self.assertIsNone(out["totals"]["variance_pct"])
		self.assertIsNone(out["coverage"]["billed_mapped_share"])
		self.assertEqual(out["calibration"], [])

	def test_inputs_are_not_mutated(self):
		e, b = copy.deepcopy(self.estimated), copy.deepcopy(self.billed)
		reconcile.build_reconciliation(self.estimated, self.billed)
		self.assertEqual((self.estimated, self.billed), (e, b))


class TestCalibration(unittest.TestCase):
	def days(self, n, est_amount, billed_amount):
		return (
			[est(f"2026-12-{d:02d}", "gpt-4.1", est_amount) for d in range(1, n + 1)],
			[bill(f"2026-12-{d:02d}", "gpt-4.1", billed_amount, "gpt-4.1") for d in range(1, n + 1)],
		)

	def test_under_estimate_suggestion_text(self):
		e, b = self.days(14, 9.2, 10.0)
		out = reconcile.build_reconciliation(e, b)
		self.assertEqual(len(out["calibration"]), 1)
		hint = out["calibration"][0]
		self.assertEqual((hint["model"], hint["direction"], hint["days"]), ("gpt-4.1", "under", 14))
		self.assertEqual(hint["message"], "Estimated is 9% under billed for gpt-4.1 over 14 days; check custom price or cache rates.")

	def test_over_estimate(self):
		e, b = self.days(5, 11.0, 10.0)
		self.assertEqual(reconcile.build_reconciliation(e, b)["calibration"][0]["direction"], "over")

	def test_no_hint_when_close_or_too_few_days(self):
		e, b = self.days(14, 9.9, 10.0)
		self.assertEqual(reconcile.build_reconciliation(e, b)["calibration"], [])
		e, b = self.days(2, 5.0, 10.0)
		self.assertEqual(reconcile.build_reconciliation(e, b)["calibration"], [])

	def test_hint_does_not_write_anything(self):
		src = open(reconcile.__file__).read()
		for needle in ("set_value", ".save(", ".insert(", "db.delete", "new_doc", "INSERT ", "UPDATE ", "DELETE "):
			self.assertNotIn(needle, src)


class TestDates(unittest.TestCase):
	def test_utc_day_conversion(self):
		# 23:30 in New York on 12-10 is already 12-11 in UTC.
		self.assertEqual(reconcile.to_utc_date(datetime(2026, 12, 10, 23, 30), "America/New_York"), "2026-12-11")
		self.assertEqual(reconcile.to_utc_date(datetime(2026, 12, 10, 1, 0), "UTC"), "2026-12-10")
		self.assertEqual(reconcile.to_utc_date("2026-12-10 01:00:00", None), "2026-12-10")

	def test_window_bounds_in_site_tz(self):
		lo, hi = reconcile.utc_window_in_site_tz(date(2026, 12, 10), date(2026, 12, 10), "America/New_York")
		self.assertEqual((lo, hi), (datetime(2026, 12, 9, 19, 0), datetime(2026, 12, 10, 19, 0)))


class TestEstimatedQuery(unittest.TestCase):
	"""Estimated cost is aggregated in SQL, one grouped query per UTC day, never row by row."""

	def fake(self, by_day=None):
		fake = MagicMock()
		fake.utils.get_system_timezone.return_value = "America/New_York"
		self.calls = []

		def sql(query, values=None, as_dict=False):
			self.calls.append((query, values))
			return (by_day or {}).get(values["lo"], [])

		fake.db.sql.side_effect = sql
		return fake

	def test_one_grouped_select_per_utc_day_with_site_tz_bounds(self):
		fake = self.fake()
		with patch.object(reconcile, "frappe", fake):
			rows, truncated = reconcile.collect_estimated(date(2026, 12, 10), date(2026, 12, 11))
		self.assertEqual((rows, truncated), ([], False))
		self.assertEqual(len(self.calls), 2)
		query, values = self.calls[0]
		self.assertIn("GROUP BY provider, model", query)
		self.assertIn("SUM(cost)", query)
		self.assertIn("tabAgent Run", query)
		for word in ("INSERT", "UPDATE", "DELETE"):
			self.assertNotIn(word, query)
		self.assertEqual((values["lo"], values["hi"]), (datetime(2026, 12, 9, 19), datetime(2026, 12, 10, 19)))
		fake.get_all.assert_not_called()  # no row loading, so no row cap
		fake.db.set_value.assert_not_called()

	def test_buckets_per_utc_day_and_model(self):
		fake = self.fake(
			{
				datetime(2026, 12, 9, 19): [
					{"provider": "OpenAI", "model": "m", "net": 1.0, "list_cost": 2.0, "runs": 2},
					{"provider": "Azure", "model": "m", "net": 0.5, "list_cost": 0.5, "runs": 1},
				],
			}
		)
		with patch.object(reconcile, "frappe", fake):
			rows, truncated = reconcile.collect_estimated(date(2026, 12, 10), date(2026, 12, 10))
		self.assertEqual(rows, [{"date": "2026-12-10", "model": "m", "net": 1.5, "list": 2.5, "runs": 3}])
		self.assertFalse(truncated)

	def test_range_beyond_cap_is_truncated_to_latest_days(self):
		fake = self.fake()
		with patch.object(reconcile, "frappe", fake):
			rows, truncated = reconcile.collect_estimated(date(2024, 1, 1), date(2026, 12, 10))
		self.assertTrue(truncated)
		self.assertEqual(len(self.calls), reconcile.MAX_DAYS)

	def test_get_reconciliation_reports_truncated(self):
		with patch.object(reconcile, "collect_estimated", return_value=([], True)), \
				patch.object(reconcile, "collect_billed", return_value=[]):
			out = reconcile.get_reconciliation("2026-12-01", "2026-12-10")
		self.assertTrue(out["truncated"])
		with patch.object(reconcile, "collect_estimated", return_value=([], False)), \
				patch.object(reconcile, "collect_billed", return_value=[]):
			self.assertFalse(reconcile.get_reconciliation("2026-12-01", "2026-12-10")["truncated"])


class TestFrozenPayload(unittest.TestCase):
	"""The keys the frontend reads (docs/plans "Frozen API for frontend"). Change only with the docs."""

	def test_payload_keys(self):
		out = reconcile.build_reconciliation([est("2026-12-10", "m", 1.0)], [bill("2026-12-10", "m", 2.0, "m")])
		self.assertEqual(set(out), {"rows", "totals", "coverage", "calibration"})
		self.assertEqual(
			set(out["rows"][0]),
			{"date", "model", "estimated_net", "estimated_list", "billed", "runs", "mapped", "variance", "variance_pct"},
		)
		self.assertEqual(set(out["totals"]), {"estimated_net", "estimated_list", "billed", "variance", "variance_pct"})
		self.assertEqual(
			set(out["coverage"]),
			{"billed_mapped_share", "estimated_in_synced_days_share", "synced_days", "unmapped_models"},
		)

	def test_get_reconciliation_adds_range_and_truncated(self):
		with patch.object(reconcile, "collect_estimated", return_value=([], False)), \
				patch.object(reconcile, "collect_billed", return_value=[]):
			out = reconcile.get_reconciliation("2026-12-01", "2026-12-10")
		self.assertEqual(
			set(out), {"rows", "totals", "coverage", "calibration", "from_date", "to_date", "group_by", "truncated"}
		)

	def test_list_discrepancies_fields(self):
		from huf.ai.price_sync import price_check

		self.assertEqual(
			price_check._LIST_FIELDS,
			["name", "ai_model", "field", "active_source", "active_rate", "other_source", "other_rate",
				"diff_pct", "first_seen", "last_seen", "status", "resolved_on", "acknowledged_by"],
		)


class TestApi(unittest.TestCase):
	def fake(self, flag=1):
		f = MagicMock()
		f.db.get_single_value.return_value = flag
		f.get_all.return_value = [{"name": "acme", "provider": "OpenAI", "billing_api": "OpenAI Costs", "enabled": 1}]
		f.utils.today.return_value = "2026-12-12"
		f.utils.getdate.return_value = date(2026, 12, 12)
		f.utils.add_days.return_value = date(2026, 11, 12)
		return f

	def run_api(self, fn, fake, *args, **kw):
		with patch.object(api, "frappe", fake), patch.object(api.sync, "frappe", fake):
			return fn(*args, **kw)

	def test_system_manager_only(self):
		fake = self.fake()
		fake.only_for.side_effect = PermissionError("denied")
		for fn, args in ((api.get_billing_reconciliation, ()), (api.sync_billing_now, ()), (api.test_billing_account, ("acme",))):
			with self.assertRaises(PermissionError):
				self.run_api(fn, fake, *args)
		fake.get_all.assert_not_called()

	def test_flag_off_returns_disabled_without_data(self):
		out = self.run_api(api.get_billing_reconciliation, self.fake(flag=0))
		self.assertEqual(out["enabled"], False)
		self.assertNotIn("rows", out)

	def test_admin_key_never_requested_or_returned(self):
		fake = self.fake()
		with patch.object(api.reconcile, "get_reconciliation", return_value={"rows": []}):
			out = self.run_api(api.get_billing_reconciliation, fake)
		self.assertTrue(out["enabled"])
		requested = fake.get_all.call_args.kwargs["fields"]
		self.assertNotIn("admin_api_key", requested)
		self.assertNotIn("admin_api_key", repr(out))

	def test_mutating_endpoints_are_post_only(self):
		src = open(api.__file__).read()
		self.assertIn('@frappe.whitelist(methods=["POST"])\ndef sync_billing_now', src)
		self.assertIn('@frappe.whitelist(methods=["POST"])\ndef test_billing_account', src)


if __name__ == "__main__":
	unittest.main()
