"""T0: ``tool_confirmation.sweep_expired`` with a frozen clock over an in-memory Agent Tool Confirmation table.

No DB, network or LLM. Covers the expiry boundary, the approved-but-never-finished timeout, raw_args
clearing, per-row isolation and idempotence.
"""

import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai import tool_confirmation as tc

NOW = datetime(2026, 1, 15, 12, 0, 0)
EXEC = tc._EXECUTING


class FakeConfirmations:
	"""frappe.db stand-in: get_all with the filter shapes sweep_expired uses, set_value, commit."""

	def __init__(self, rows):
		self.rows = {r["name"]: dict(r) for r in rows}
		self.commits = 0
		self.fail_on = set()
		self.followups = []
		self.published = []

	@staticmethod
	def _ok(val, op, want):
		if op == "=":
			return val == want
		if op == "!=":
			return val != want
		if op == "<=":
			return val is not None and val <= want
		if op == "is":
			return bool(val) if want == "set" else not val
		if op == "is not set":
			return not val
		raise AssertionError(op)

	def _match(self, row, filters):
		for key, cond in (filters or {}).items():
			op, want = ("=", cond) if not isinstance(cond, (tuple, list)) else cond
			if not self._ok(row.get(key), op, want):
				return False
		return True

	def get_all(self, doctype, filters=None, or_filters=None, pluck=None, **kw):
		out = []
		for r in self.rows.values():
			if not self._match(r, filters):
				continue
			if or_filters and not any(self._ok(r.get(f), op, v) for f, op, v in or_filters):
				continue
			out.append(r["name"])
		return out

	def get_value(self, doctype, name, field, for_update=False):
		return self.rows[name].get(field)

	def set_value(self, doctype, name, values, value=None, update_modified=True):
		if name in self.fail_on:
			raise RuntimeError("boom")
		if not isinstance(values, dict):
			values = {values: value}
		self.rows[name].update(values)
		if update_modified:
			self.rows[name]["modified"] = NOW

	def commit(self):
		self.commits += 1

	def rollback(self, *a, **k):
		pass


def row(name, state, expires_in_min=None, modified_ago_min=0, raw_args="{}", result=None):
	return {
		"name": name,
		"state": state,
		"expires_at": NOW + timedelta(minutes=expires_in_min) if expires_in_min is not None else None,
		"modified": NOW - timedelta(minutes=modified_ago_min),
		"raw_args": raw_args,
		"result": result,
		"error": None,
	}


class TestSweepExpiredFrozen(unittest.TestCase):
	def run_sweep(self, rows, fail_on=()):
		self.db = FakeConfirmations(rows)
		self.db.fail_on = set(fail_on)
		db = self.db
		patches = [
			patch.object(tc, "now_datetime", lambda: NOW),
			patch.object(tc.frappe, "db", db, create=True),
			patch.object(tc.frappe, "get_doc", lambda dt, n: SimpleNamespace(**db.rows[n])),
			patch.object(tc.frappe, "log_error", lambda *a, **k: None),
			patch.object(tc, "_append_followup", lambda doc, state, res: db.followups.append((doc.name, state))),
			patch.object(tc, "_publish", lambda ev, doc, agent_run=None, after_commit=False: db.published.append((ev, doc.name))),
		]
		for p in patches:
			p.start()
			self.addCleanup(p.stop)
		return tc.sweep_expired()

	def test_expiry_boundary_is_inclusive(self):
		out = self.run_sweep([row("past", "pending", -1), row("exact", "pending", 0), row("future", "pending", 1)])
		self.assertEqual(self.db.rows["past"]["state"], "expired")
		self.assertEqual(self.db.rows["exact"]["state"], "expired")
		self.assertEqual(self.db.rows["future"]["state"], "pending")
		self.assertEqual(self.db.rows["future"]["raw_args"], "{}")
		self.assertEqual(out["expired"], 2)

	def test_expired_row_loses_raw_args_and_notifies_model_and_user(self):
		self.run_sweep([row("a", "pending", -5)])
		self.assertEqual(self.db.rows["a"]["raw_args"], "")
		self.assertEqual(self.db.followups, [("a", "expired")])
		self.assertEqual(self.db.published, [("approval-resolved", "a")])

	def test_non_pending_states_are_never_expired(self):
		rows = [row(s, s, -60) for s in ("approved", "executed", "denied", "failed", "expired")]
		for r in rows:
			r["modified"] = NOW  # fresh, so the approved-stale rule does not apply either
			r["result"] = "ok"
		self.run_sweep(rows)
		self.assertEqual({n: r["state"] for n, r in self.db.rows.items()}, {s: s for s in ("approved", "executed", "denied", "failed", "expired")})

	def test_approved_stale_boundary_45_minutes(self):
		limit = tc.APPROVED_STALE_MINUTES
		out = self.run_sweep([
			row("old", "approved", modified_ago_min=limit + 1),
			row("edge", "approved", modified_ago_min=limit),
			row("fresh", "approved", modified_ago_min=limit - 1),
		])
		self.assertEqual(self.db.rows["old"]["state"], "failed")
		self.assertEqual(self.db.rows["old"]["error"], "execution_timeout_unknown")
		self.assertEqual(self.db.rows["edge"]["state"], "failed")
		self.assertEqual(self.db.rows["fresh"]["state"], "approved")
		self.assertEqual(out["stale_approved"], 2)

	def test_approved_with_result_or_executing_marker(self):
		limit = tc.APPROVED_STALE_MINUTES + 5
		self.run_sweep([
			row("done", "approved", modified_ago_min=limit, result='{"ok": true}'),
			row("inflight", "approved", modified_ago_min=limit, result=EXEC),
			row("blank", "approved", modified_ago_min=limit, result=""),
		])
		self.assertEqual(self.db.rows["done"]["state"], "approved")
		self.assertEqual(self.db.rows["inflight"]["state"], "failed")
		self.assertEqual(self.db.rows["blank"]["state"], "failed")

	def test_raw_args_cleared_from_non_pending_but_kept_on_pending(self):
		out = self.run_sweep([
			row("p", "pending", 10, raw_args='{"x": 1}'),
			row("d", "denied", raw_args='{"x": 1}'),
			row("e", "executed", raw_args='{"x": 1}'),
		])
		self.assertEqual(self.db.rows["p"]["raw_args"], '{"x": 1}')
		self.assertEqual(self.db.rows["d"]["raw_args"], "")
		self.assertEqual(self.db.rows["e"]["raw_args"], "")
		self.assertEqual(out["cleared"], 2)

	def test_one_failing_row_does_not_stop_the_rest(self):
		out = self.run_sweep([row("bad", "pending", -1), row("good", "pending", -1)], fail_on={"bad"})
		self.assertEqual(self.db.rows["good"]["state"], "expired")
		self.assertEqual(self.db.rows["bad"]["state"], "pending")
		self.assertEqual(self.db.followups, [("good", "expired")])
		self.assertEqual(out["expired"], 2)  # candidates counted, as the job reports what it selected

	def test_idempotent_second_run_finds_nothing(self):
		self.run_sweep([row("a", "pending", -1), row("b", "approved", modified_ago_min=100)])
		again = tc.sweep_expired()
		self.assertEqual(again, {"expired": 0, "cleared": 0, "stale_approved": 0})

	def test_empty_table_commits_and_reports_zero(self):
		out = self.run_sweep([])
		self.assertEqual(out, {"expired": 0, "cleared": 0, "stale_approved": 0})
		self.assertGreaterEqual(self.db.commits, 1)


if __name__ == "__main__":
	unittest.main()
