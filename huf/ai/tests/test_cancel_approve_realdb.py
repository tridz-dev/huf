"""Round 13: cancel vs Approve, the MCP approve path and the expiry sweep against a REAL database (INTEGRATION).

Needs a bound site (two DB connections, committed rows, row locks). Not runnable on the in-memory fakes.
Run: bench --site <site> run-tests --app huf --module huf.ai.tests.test_cancel_approve_realdb

Permission re-checks of decide() (tool still registered, agent scope) are stubbed: they are unrelated to the
locking under test. Everything else (row lock, pending re-check, state writes, follow-up rows) is real.
"""

import json
import threading
import time
from collections import Counter
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from huf.ai import run_control as rc
from huf.ai import tool_confirmation as tc
from huf.ai.external import targets
from huf.ai.external import invoke as inv
from huf.ai.external.capabilities import CapabilityError
from huf.ai.external.tests.test_capability_gateway import DT, FakeRunner, _ctx, _user
from huf.huf.doctype.mcp_published_capability.test_mcp_published_capability import _flow
from huf.testing.factories import make_agent_conversation, make_agent_run

TOOL = "r13_cl_tool"
MCP_PREFIX = "r13cl-"
MCP_USER = "r13cl-user@example.com"
KEY_ID = "t07pr11-key"
ARGS = {"action": "send", "to": "+911"}


def _in_second_connection(site, fn, out):
	"""Run ``fn`` as Administrator on its own DB connection (a second session), storing the result or error."""
	frappe.init(site)
	frappe.connect()
	try:
		frappe.set_user("Administrator")
		try:
			out["value"] = fn()
		except Exception as exc:  # noqa: BLE001 - the test inspects the type
			out["error"] = exc
			frappe.db.rollback()
	finally:
		frappe.destroy()


class TestCancelApproveRealDB(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.site = frappe.local.site
		self.created = {"runs": [], "confs": []}
		self.stubs = [
			patch.object(tc, "assert_user_may_run", lambda *a, **k: None),
			patch.object(tc, "assert_agent_scope", lambda *a, **k: None),
			patch.object(tc, "_publish", lambda *a, **k: None),
			patch.object(rc, "_assert_can_cancel", lambda run_id: None),
		]
		for p in self.stubs:
			p.start()
		self.enqueue = patch.object(frappe, "enqueue")
		self.enq = self.enqueue.start()

	def tearDown(self):
		self.enqueue.stop()
		for p in self.stubs:
			p.stop()
		frappe.db.rollback()
		for run in self.created["runs"]:
			frappe.db.delete("Agent Tool Call", {"agent_run": run})
			frappe.db.delete(tc.DOCTYPE, {"agent_run": run})
			frappe.db.delete("Agent Run", {"name": run})
		frappe.db.delete(tc.DOCTYPE, {"name": ("in", self.created["confs"] or [""])})
		frappe.db.commit()
		frappe.set_user("Administrator")

	# fixtures are committed so a second connection can see them
	def _parked(self, call_id="call-r13-1"):
		conv = make_agent_conversation()
		run = make_agent_run(conversation=conv.name, agent=conv.agent, status="Success")
		self.created["runs"].append(run.name)
		frappe.get_doc(
			{
				"doctype": "Agent Tool Call", "agent_run": run.name, "tool": TOOL, "call_id": call_id,
				"status": "Awaiting Approval", "conversation": conv.name,
			}
		).insert(ignore_permissions=True, ignore_links=True)
		req = tc.park(TOOL, dict(ARGS), agent_run_id=run.name, conversation_id=conv.name, tool_call_id=call_id)
		frappe.db.commit()
		return run.name, req["id"], call_id

	def _call_status(self, run, call_id):
		return frappe.db.get_value("Agent Tool Call", {"agent_run": run, "call_id": call_id}, "status")

	def _conf(self, name):
		frappe.db.rollback()  # fresh snapshot
		return frappe.db.get_value(tc.DOCTYPE, name, ["state", "reason", "raw_args"], as_dict=True)

	# ------------------------------------------------------------ cancel vs Approve
	def test_cancel_holding_the_row_lock_blocks_a_concurrent_approve_then_it_is_refused(self):
		run, conf, call_id = self._parked()
		self.assertGreaterEqual(rc.cancel_parked_approvals(run), 1)  # session A: expires the row and fails the call, NOT committed yet
		out = {}
		t = threading.Thread(target=_in_second_connection, args=(self.site, lambda: tc.decide(conf, True), out))
		t.start()
		time.sleep(2)
		self.assertTrue(t.is_alive(), "Approve must wait on the row lock held by the cancelling session")
		frappe.db.commit()  # A commits: lock released
		t.join(30)
		self.assertFalse(t.is_alive())
		self.assertIsInstance(out.get("error"), tc.Expired, out)
		self.assertEqual(self.enq.call_count, 0, "nothing may be queued for execution")
		c = self._conf(conf)
		self.assertEqual((c.state, c.reason, c.raw_args), ("expired", "cancelled", ""))
		self.assertEqual(self._call_status(run, call_id), "Failed")

	def test_approve_committed_first_wins_and_cancel_leaves_the_call_alone(self):
		run, conf, call_id = self._parked()
		out = {}
		t = threading.Thread(target=_in_second_connection, args=(self.site, lambda: tc.decide(conf, True), out))
		t.start()
		t.join(30)
		self.assertNotIn("error", out, out)
		self.assertEqual(self.enq.call_count, 1)
		self.assertEqual(rc.cancel_parked_approvals(run), 0)  # confirmation no longer pending: skipped
		frappe.db.commit()
		self.assertEqual(self._conf(conf).state, "approved")
		self.assertEqual(self._call_status(run, call_id), "Awaiting Approval")  # run_approved settles it later

	def test_random_race_never_executes_and_expires_inconsistently(self):
		outcomes = Counter()
		for i in range(20):
			run, conf, call_id = self._parked(f"call-r13-race-{i}")
			self.enq.reset_mock()
			barrier = threading.Barrier(2)
			out = {}

			def approve():
				barrier.wait()
				return tc.decide(conf, True)

			t = threading.Thread(target=_in_second_connection, args=(self.site, approve, out))
			t.start()
			barrier.wait()
			cancelled = rc.cancel_parked_approvals(run)
			frappe.db.commit()
			t.join(60)
			self.assertFalse(t.is_alive())
			c, status = self._conf(conf), self._call_status(run, call_id)
			if "error" in out:
				self.assertIsInstance(out["error"], tc.Expired, out)
				self.assertEqual((c.state, c.reason, self.enq.call_count, status), ("expired", "cancelled", 0, "Failed"))
				outcomes["cancel_won"] += 1
			else:
				self.assertEqual((c.state, cancelled, self.enq.call_count), ("approved", 0, 1))
				self.assertNotEqual(status, "Failed")
				outcomes["approve_won"] += 1
		print(f"\nr13 race outcomes over 20 rounds: {dict(outcomes)}")
		self.assertEqual(sum(outcomes.values()), 20)

	# ------------------------------------------------------------ expiry sweep
	def test_sweep_settles_parked_rows_of_expired_confirmations(self):
		run, conf, call_id = self._parked()
		frappe.db.set_value(tc.DOCTYPE, conf, "expires_at", add_to_date(now_datetime(), minutes=-1))
		fresh_run, fresh_conf, fresh_call = self._parked("call-r13-fresh")
		frappe.db.commit()
		tc.sweep_expired()
		c = self._conf(conf)
		self.assertEqual((c.state, c.raw_args), ("expired", ""))
		self.assertEqual(self._call_status(run, call_id), "Failed")
		self.assertEqual(
			frappe.db.get_value("Agent Tool Call", {"agent_run": run, "call_id": call_id}, "error_message"),
			"Approval expired",
		)
		self.assertEqual(self._conf(fresh_conf).state, "pending")  # not yet due: untouched
		self.assertEqual(self._call_status(fresh_run, fresh_call), "Awaiting Approval")
		with self.assertRaises(tc.Expired):
			tc.decide(conf, True)

	def test_sweep_does_not_overwrite_an_approved_row(self):
		run, conf, call_id = self._parked()
		frappe.db.set_value(tc.DOCTYPE, conf, "expires_at", add_to_date(now_datetime(), minutes=-1))
		out = {}  # the second session runs in its own thread: destroy() would unbind this thread's frappe.local
		# decide() refuses an overdue row, so approve first, then age it
		frappe.db.set_value(tc.DOCTYPE, conf, "expires_at", add_to_date(now_datetime(), minutes=5))
		frappe.db.commit()
		t = threading.Thread(target=_in_second_connection, args=(self.site, lambda: tc.decide(conf, True), out))
		t.start()
		t.join(30)
		self.assertNotIn("error", out, out)
		frappe.db.set_value(tc.DOCTYPE, conf, "expires_at", add_to_date(now_datetime(), minutes=-1))
		frappe.db.commit()
		tc.sweep_expired()
		self.assertEqual(self._conf(conf).state, "approved")
		self.assertEqual(self._call_status(run, call_id), "Awaiting Approval")


class TestMcpApproveRealDB(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.flow = _flow()
		_user(MCP_USER, ["Huf User"])

	def setUp(self):
		frappe.set_user("Administrator")
		self.flag = patch.dict(frappe.conf, {"huf_mcp_published_capabilities": 1})
		self.flag.start()
		self.runner = FakeRunner()
		self.exec_patch = patch.dict(targets.EXECUTORS, {"Flow": self.runner})
		self.exec_patch.start()
		frappe.cache.delete_keys("huf:mcp-cap:")
		self.pub = patch.object(tc, "_publish", lambda *a, **k: None)
		self.pub.start()
		cap = {
			"doctype": DT, "capability_key": MCP_PREFIX + "cap", "title": "r13", "target_type": "Flow",
			"target_name": self.flow, "enabled": 1, "visibility": "Site", "requires_approval": "Always",
			"clients": [{"client_type": "Huf API Key", "client_ref": KEY_ID}],
			"output_schema": json.dumps({"type": "object", "properties": {"run_id": {"type": "string"}}}),
		}
		frappe.get_doc(cap).insert()
		frappe.db.commit()

	def tearDown(self):
		self.pub.stop()
		self.flag.stop()
		self.exec_patch.stop()
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.db.delete(DT, {"capability_key": ("like", f"{MCP_PREFIX}%")})
		frappe.db.delete(tc.DOCTYPE, {"tool": ("like", f"{inv.APPROVAL_TOOL_PREFIX}{MCP_PREFIX}%")})
		frappe.db.commit()

	def _as(self, fn, *a, **kw):
		frappe.set_user(MCP_USER)
		try:
			return fn(*a, **kw)
		finally:
			frappe.set_user("Administrator")

	def _invoke(self, **kw):
		return self._as(inv.invoke, _ctx(MCP_USER), MCP_PREFIX + "cap", {"email": "a@b.c"}, **kw)

	def test_mcp_park_approve_execute_once_on_a_committed_row(self):
		approval = self._invoke()["approval_id"]
		frappe.db.commit()
		with self.assertRaises(CapabilityError):
			self._invoke(approval_id=approval)  # still pending
		self._as(tc.decide, approval, True)  # real decide(), real mcp_capability recheck, real row lock
		frappe.db.rollback()
		self.assertEqual(frappe.db.get_value(tc.DOCTYPE, approval, "state"), "approved")
		self.assertEqual(self.runner.calls, [])  # approving runs nothing
		self.assertEqual(self._invoke(approval_id=approval)["status"], "completed")
		self.assertEqual(len(self.runner.calls), 1)
		self.assertEqual(frappe.db.get_value(tc.DOCTYPE, approval, "state"), "executed")
		with self.assertRaises(CapabilityError):
			self._invoke(approval_id=approval)  # single use
		self.assertEqual(len(self.runner.calls), 1)

	def test_mcp_approve_blocked_while_a_cancel_holds_the_lock_then_cannot_run(self):
		approval = self._invoke()["approval_id"]
		run = make_agent_run(status="Success")
		frappe.db.set_value(tc.DOCTYPE, approval, "agent_run", run.name)
		frappe.db.commit()
		try:
			self.assertEqual(len(tc.cancel_pending_ids_for_run(run.name, rc.CANCELLED_BY_USER)), 1)
			site, out = frappe.local.site, {}
			t = threading.Thread(
				target=_in_second_connection,
				args=(site, lambda: (frappe.set_user(MCP_USER), tc.decide(approval, True)), out),
			)
			t.start()
			time.sleep(2)
			self.assertTrue(t.is_alive())
			frappe.db.commit()
			t.join(30)
			self.assertIsInstance(out.get("error"), tc.Expired, out)
			frappe.db.rollback()
			self.assertEqual(frappe.db.get_value(tc.DOCTYPE, approval, "state"), "expired")
			with self.assertRaises(CapabilityError):
				self._invoke(approval_id=approval)
			self.assertEqual(self.runner.calls, [])
		finally:
			frappe.db.delete(tc.DOCTYPE, {"agent_run": run.name})
			frappe.db.delete("Agent Run", {"name": run.name})
			frappe.db.commit()
