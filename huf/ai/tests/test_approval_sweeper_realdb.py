"""T1: ``tool_confirmation.sweep_expired`` against the real database with a frozen clock (INTEGRATION).

The fake-table twin is test_approval_sweeper_frozen.py (T0); this one proves the real filter operators
(``<=``, ``is set`` / ``is not set``, or_filters) select what the fakes assume. No LLM, no network.
Run: bench --site <site> run-tests --app huf --module huf.ai.tests.test_approval_sweeper_realdb
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from huf.ai import tool_confirmation as tc

TOOL = "sweeper_realdb_tool"


class TestApprovalSweeperRealDB(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.names = []
		self.now = now_datetime().replace(microsecond=0)
		self.patches = [
			patch.object(tc, "now_datetime", lambda: self.now),
			patch.object(tc, "_publish", lambda *a, **k: None),
			patch.object(tc, "_append_followup", lambda *a, **k: None),
		]
		for p in self.patches:
			p.start()

	def tearDown(self):
		for p in self.patches:
			p.stop()
		frappe.db.rollback()
		frappe.db.delete(tc.DOCTYPE, {"name": ("in", self.names or [""])})
		frappe.db.commit()

	def _row(self, state="pending", expires_in_min=10, modified_ago_min=0, result=None):
		with patch.object(tc, "now_datetime", now_datetime):  # park() stamps real time; we move it right after
			req = tc.park(TOOL, {"action": "send", "n": len(self.names)})
		name = req["id"]
		self.names.append(name)
		frappe.db.set_value(
			tc.DOCTYPE, name,
			{
				"state": state,
				"expires_at": add_to_date(self.now, minutes=expires_in_min),
				"modified": add_to_date(self.now, minutes=-modified_ago_min),
				"result": result or "",
			},
			update_modified=False,
		)
		return name

	def _get(self, name):
		frappe.db.rollback()
		return frappe.db.get_value(tc.DOCTYPE, name, ["state", "raw_args", "error"], as_dict=True)

	def test_expiry_boundary(self):
		past, exact, future = self._row(expires_in_min=-1), self._row(expires_in_min=0), self._row(expires_in_min=1)
		frappe.db.commit()
		tc.sweep_expired()
		self.assertEqual(self._get(past).state, "expired")
		self.assertEqual(self._get(exact).state, "expired")
		self.assertEqual(self._get(future).state, "pending")
		self.assertTrue(self._get(future).raw_args)
		self.assertEqual(self._get(past).raw_args or "", "")

	def test_approved_stale_boundary_and_result_states(self):
		limit = tc.APPROVED_STALE_MINUTES
		old = self._row("approved", modified_ago_min=limit + 1)
		fresh = self._row("approved", modified_ago_min=limit - 1)
		inflight = self._row("approved", modified_ago_min=limit + 1, result=tc._EXECUTING)
		done = self._row("approved", modified_ago_min=limit + 1, result='{"ok": true}')
		frappe.db.commit()
		tc.sweep_expired()
		self.assertEqual(self._get(old).state, "failed")
		self.assertEqual(self._get(old).error, "execution_timeout_unknown")
		self.assertEqual(self._get(inflight).state, "failed")
		self.assertEqual(self._get(fresh).state, "approved")
		self.assertEqual(self._get(done).state, "approved")

	def test_raw_args_cleared_on_terminal_rows_and_idempotent(self):
		denied = self._row("denied", expires_in_min=-100)
		pending = self._row("pending", expires_in_min=30)
		frappe.db.commit()
		tc.sweep_expired()
		self.assertEqual(self._get(denied).raw_args or "", "")
		self.assertTrue(self._get(pending).raw_args)
		again = tc.sweep_expired()
		self.assertEqual(again["expired"], 0)
		self.assertEqual(again["stale_approved"], 0)
