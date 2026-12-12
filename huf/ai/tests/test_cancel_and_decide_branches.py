"""T0: branch coverage of ``cancel_agent_run``, orchestration cancel and ``tool_confirmation.decide`` guards.

Fakes only (MagicMock db / cache, frozen clock). The row-lock races themselves live in
test_cancel_approve_realdb.py (T1).
"""

import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai import run_control as rc
from huf.ai import tool_confirmation as tc
from huf.ai.orchestration import cancel as oc

NOW = datetime(2026, 3, 1, 10, 0, 0)


def run_row(status="Started", mode="stream", age_s=600, owner="u@x.com", conversation=None):
	return SimpleNamespace(owner=owner, conversation=conversation, status=status,
		creation=NOW - timedelta(seconds=age_s), execution_mode=mode)


class CancelBase(unittest.TestCase):
	def setUp(self):
		self.cache = MagicMock()
		self.db = MagicMock()
		self.row = run_row()
		self.finalized = []
		ps = [
			patch.object(rc, "_cache", lambda: self.cache),
			patch.object(rc.frappe, "db", self.db, create=True),
			patch.object(rc.frappe, "session", SimpleNamespace(user="u@x.com"), create=True),
			patch.object(rc.frappe, "get_roles", lambda: [], create=True),
			patch.object(rc, "_", lambda s: s),
			patch.object(rc, "_assert_can_cancel", lambda rid: self.row),
			patch.object(rc, "_relabel_fresh_disconnect", lambda rid: False),
			patch.object(rc, "is_run_alive", lambda rid: False),
			patch.object(rc, "mark_cancelled_tool_calls", lambda rid, **k: self.finalized.append(("calls", rid))),
			patch.object(rc, "_expire_pending_confirmations", lambda rid: self.finalized.append(("conf", rid))),
			patch("huf.ai.orchestration.cancel.cancel_orchestration_for_run", lambda rid: False),
			patch("frappe.utils.now_datetime", lambda: NOW),
		]
		for p in ps:
			p.start()
			self.addCleanup(p.stop)


class TestCancelAgentRun(CancelBase):
	def test_in_flight_run_gets_marker_only_when_alive(self):
		with patch.object(rc, "is_run_alive", lambda rid: True):
			out = rc.cancel_agent_run("R1")
		self.assertEqual(out, {"run_id": "R1", "status": "Started", "cancel_requested": True})
		self.cache.set_value.assert_called_once_with("huf:run_cancel:R1", 1, expires_in_sec=3600)
		self.assertEqual(self.finalized, [])

	def test_orphaned_old_stream_run_is_finalized_now(self):
		self.db.get_value.return_value = "Failed"
		with patch("huf.ai.agent.integration._guarded_fail_started_run", return_value=True) as g:
			out = rc.cancel_agent_run("R1")
		g.assert_called_once_with("R1", rc.CANCELLED_BY_USER)
		self.assertEqual(out["status"], "Failed")
		self.assertEqual(self.finalized, [("calls", "R1"), ("conf", "R1")])

	def test_young_stream_run_is_marker_only(self):
		self.row = run_row(age_s=5)
		with patch("huf.ai.agent.integration._guarded_fail_started_run") as g:
			out = rc.cancel_agent_run("R1")
		g.assert_not_called()
		self.assertTrue(out["cancel_requested"])
		self.assertEqual(out["status"], "Started")

	def test_grace_boundary_exactly_15s_counts_as_old(self):
		self.row = run_row(age_s=rc._NEW_RUN_GRACE_S)
		self.assertFalse(rc._is_young_run(self.row))
		self.row = run_row(age_s=rc._NEW_RUN_GRACE_S - 1)
		self.assertTrue(rc._is_young_run(self.row))

	def test_missing_creation_is_old(self):
		self.assertFalse(rc._is_young_run(SimpleNamespace(creation=None)))

	def test_non_stream_run_is_marker_only(self):
		self.row = run_row(mode="sync")
		with patch("huf.ai.agent.integration._guarded_fail_started_run") as g:
			rc.cancel_agent_run("R1")
		g.assert_not_called()

	def test_guard_lost_race_does_not_touch_children(self):
		with patch("huf.ai.agent.integration._guarded_fail_started_run", return_value=False):
			out = rc.cancel_agent_run("R1")
		self.assertEqual(self.finalized, [])
		self.assertTrue(out["cancel_requested"])  # marker still written

	def test_redis_down_does_not_raise_and_finalize_still_reports(self):
		self.cache.set_value.side_effect = ConnectionError("down")
		self.db.get_value.return_value = "Failed"
		with patch("huf.ai.agent.integration._guarded_fail_started_run", return_value=True):
			out = rc.cancel_agent_run("R1")
		self.assertTrue(out["cancel_requested"])
		self.assertEqual(out["status"], "Failed")

	def test_redis_down_and_nothing_finalized_reports_not_requested(self):
		self.cache.set_value.side_effect = ConnectionError("down")
		self.row = run_row(age_s=1)
		self.assertFalse(rc.cancel_agent_run("R1")["cancel_requested"])

	def test_queued_run_is_failed_at_once_and_marked(self):
		self.row = run_row(status="Queued")
		with patch("huf.ai.agent.integration._guarded_fail_queued_run", return_value=True):
			out = rc.cancel_agent_run("R1")
		self.assertEqual(out, {"run_id": "R1", "status": "Failed", "cancel_requested": True})
		self.cache.set_value.assert_called_once()

	def test_queued_run_started_by_drainer_falls_back_to_marker(self):
		self.row = run_row(status="Queued", age_s=1)
		with patch("huf.ai.agent.integration._guarded_fail_queued_run", return_value=False):
			out = rc.cancel_agent_run("R1")
		self.assertEqual(out["status"], "Queued")
		self.assertTrue(out["cancel_requested"])

	def test_ended_run_with_nothing_parked_reports_false(self):
		self.row = run_row(status="Success")
		with patch.object(rc, "cancel_parked_approvals", lambda rid: 0):
			self.assertEqual(rc.cancel_agent_run("R1"), {"run_id": "R1", "status": "Success", "cancel_requested": False})
		self.cache.set_value.assert_not_called()

	def test_ended_run_with_parked_call_reports_true(self):
		self.row = run_row(status="Failed")
		with patch.object(rc, "cancel_parked_approvals", lambda rid: 2):
			self.assertTrue(rc.cancel_agent_run("R1")["cancel_requested"])

	def test_fresh_disconnect_is_relabelled_not_reprocessed(self):
		self.row = run_row(status="Failed")
		with patch.object(rc, "_relabel_fresh_disconnect", lambda rid: True), \
			patch.object(rc, "cancel_parked_approvals") as c:
			out = rc.cancel_agent_run("R1")
		c.assert_not_called()
		self.assertTrue(out["cancel_requested"])

	def test_orchestration_parent_is_cancelled_and_returns_failed(self):
		with patch("huf.ai.orchestration.cancel.cancel_orchestration_for_run", lambda rid: True):
			out = rc.cancel_agent_run("R1")
		self.assertEqual(out, {"run_id": "R1", "status": "Failed", "cancel_requested": True})
		self.cache.set_value.assert_not_called()


class TestAssertCanCancel(unittest.TestCase):
	def check(self, row, session_user="u@x.com", roles=(), conv_owner=None):
		db = MagicMock()
		db.get_value.side_effect = lambda dt, n, f=None, **k: row if dt == "Agent Run" else conv_owner
		with patch.object(rc.frappe, "db", db, create=True), \
			patch.object(rc.frappe, "session", SimpleNamespace(user=session_user), create=True), \
			patch.object(rc.frappe, "get_roles", lambda: list(roles), create=True), \
			patch.object(rc, "_", lambda s: s):
			return rc._assert_can_cancel("R1")

	def test_missing_run_and_foreign_run_raise_the_same_error(self):
		with self.assertRaises(frappe.PermissionError) as a:
			self.check(None)
		with self.assertRaises(frappe.PermissionError) as b:
			self.check(SimpleNamespace(owner="other", conversation=None))
		self.assertEqual(str(a.exception), str(b.exception))

	def test_owner_conversation_owner_and_system_manager_allowed(self):
		self.assertTrue(self.check(SimpleNamespace(owner="u@x.com", conversation=None)))
		self.assertTrue(self.check(SimpleNamespace(owner="bot", conversation="C"), conv_owner="u@x.com"))
		self.assertTrue(self.check(SimpleNamespace(owner="bot", conversation=None), roles=["System Manager"]))


class TestOrchestrationCancel(unittest.TestCase):
	def setUp(self):
		self.db = MagicMock()
		self.failed = []
		ps = [
			patch.object(oc.frappe, "db", self.db, create=True),
			patch.object(oc.frappe, "logger", lambda *a: MagicMock()),
			patch.object(oc, "_fail_started", lambda rid: self.failed.append(rid)),
			patch.object(oc, "safe_commit", lambda: None),
		]
		for p in ps:
			p.start()
			self.addCleanup(p.stop)

	def orch(self, name="O1", parent="P1"):
		return SimpleNamespace(name=name, parent_run=parent)

	def test_parent_run_cancel_stops_plan_and_finalizes_parent(self):
		with patch.object(oc.frappe, "get_all", lambda dt, **k: [self.orch()]):
			self.assertTrue(oc.cancel_orchestration_for_run("P1"))
		self.db.set_value.assert_called_once_with("Agent Orchestration", "O1", "status", "Cancelled")
		self.assertEqual(self.failed, ["P1"])

	def test_step_run_cancel_stops_plan_but_keeps_cooperative_path(self):
		def get_all(dt, filters=None, fields=None):
			if dt == "Agent Orchestration" and "parent_run" in filters:
				return []
			if dt == "Agent Run":
				return [SimpleNamespace(agent_orchestration="O1")]
			return [self.orch()]
		with patch.object(oc.frappe, "get_all", get_all):
			self.assertFalse(oc.cancel_orchestration_for_run("STEP"))
		self.assertEqual(self.failed, ["P1"])

	def test_no_active_plan_is_a_noop(self):
		with patch.object(oc.frappe, "get_all", lambda dt, **k: []):
			self.assertFalse(oc.cancel_orchestration_for_run("R"))
		self.db.set_value.assert_not_called()

	def test_lookup_error_never_raises(self):
		with patch.object(oc.frappe, "get_all", side_effect=RuntimeError("db")):
			self.assertFalse(oc.cancel_orchestration_for_run("R"))

	def test_active_statuses_exclude_terminal(self):
		self.assertEqual(set(oc.ACTIVE_STATUSES), {"Planned", "Running", "Paused"})

	def test_honour_cancel_paths(self):
		o = self.orch()
		self.db.get_value.return_value = "Cancelled"
		self.assertTrue(oc.honour_cancel(o))
		self.assertEqual(self.failed, [])
		self.db.get_value.return_value = "Running"
		with patch.object(oc, "is_run_cancelled", lambda r: False):
			self.assertFalse(oc.honour_cancel(o))
		with patch.object(oc, "is_run_cancelled", lambda r: True):
			self.assertTrue(oc.honour_cancel(o))
		self.assertEqual(self.failed, ["P1"])

	def test_finish_if_cancelled_returns_none_when_not_stopped(self):
		with patch.object(oc, "is_run_cancelled", lambda r: False):
			self.assertIsNone(oc.finish_if_cancelled(SimpleNamespace(name="R"), SimpleNamespace(name="C")))


class TestDecideGuards(unittest.TestCase):
	def setUp(self):
		self.db = MagicMock()
		self.db.exists.return_value = True
		self.doc = SimpleNamespace(name="ATC-1", user="u@x.com", state="pending",
			expires_at=NOW + timedelta(minutes=5), raw_args="{}", args_hash="h")
		self.closed = []
		ps = [
			patch.object(tc.frappe, "db", self.db, create=True),
			patch.object(tc.frappe, "session", SimpleNamespace(user="u@x.com"), create=True),
			patch.object(tc.frappe, "get_doc", lambda dt, n, for_update=False: self.doc),
			patch.object(tc, "now_datetime", lambda: NOW),
			patch.object(tc, "_close", lambda doc, state=None, clear_args=False: self.closed.append((state, clear_args))),
			patch.object(tc, "_append_followup", lambda *a: None),
			patch.object(tc, "_publish", lambda *a, **k: None),
			patch.object(tc, "_serialize", lambda d: {"state": d.state}),
			patch.object(tc.mcp_capability, "guard_decision", lambda d: None),
		]
		for p in ps:
			p.start()
			self.addCleanup(p.stop)

	def test_unknown_id_is_not_found(self):
		self.db.exists.return_value = False
		with self.assertRaises(tc.NotFound):
			tc.decide("nope", True)

	def test_other_user_is_forbidden_before_state_is_revealed(self):
		self.doc.user, self.doc.state = "other@x.com", "expired"
		with self.assertRaises(tc.Forbidden):
			tc.decide("ATC-1", True)

	def test_cancelled_row_is_expired_410_and_stays_untouched(self):
		self.doc.state = "expired"
		with self.assertRaises(tc.Expired):
			tc.decide("ATC-1", True)
		self.assertEqual(self.closed, [])

	def test_already_decided_states_are_409(self):
		for state in ("approved", "executed", "denied", "failed"):
			self.doc.state = state
			with self.assertRaises(tc.AlreadyDecided, msg=state):
				tc.decide("ATC-1", True)

	def test_time_expiry_boundary_inclusive_and_row_is_closed_expired(self):
		self.doc.expires_at = NOW
		with self.assertRaises(tc.Expired):
			tc.decide("ATC-1", True)
		self.assertEqual(self.closed, [("expired", False)])
		self.db.commit.assert_called()

	def test_one_second_before_expiry_is_still_decidable(self):
		self.doc.expires_at = NOW + timedelta(seconds=1)
		out = tc.decide("ATC-1", False)
		self.assertEqual(out["result"], None)
		self.assertEqual(self.doc.state, "denied")

	def test_deny_clears_args_and_records_who_and_when(self):
		tc.decide("ATC-1", "no")
		self.assertEqual(self.doc.decision, "Denied")
		self.assertEqual((self.doc.decided_by, self.doc.decided_at), ("u@x.com", NOW))
		self.assertEqual(self.closed, [(None, True)])

	def test_string_approve_flag_parsing(self):
		for raw, want in (("true", "Approved"), (" YES ", "Approved"), ("1", "Approved"), ("false", "Denied"), ("0", "Denied"), ("", "Denied")):
			self.doc.state, self.doc.expires_at = "pending", NOW + timedelta(minutes=5)
			with patch.object(tc, "verify_args_hash", lambda a, h: True), \
				patch.object(tc.mcp_capability, "assert_decision_allowed", lambda *a: None), \
				patch.object(tc.frappe, "enqueue", lambda *a, **k: None):
				tc.decide("ATC-1", raw)
			self.assertEqual(self.doc.decision, want, raw)

	def test_tampered_args_fail_the_row_and_raise(self):
		with patch.object(tc, "verify_args_hash", lambda a, h: False):
			with self.assertRaises(tc.ArgsChanged):
				tc.decide("ATC-1", True)
		self.assertEqual((self.doc.state, self.doc.error), ("failed", "args hash mismatch"))
		self.assertEqual(self.closed, [(None, True)])

	def test_approve_marks_approved_then_enqueues_after_commit(self):
		with patch.object(tc, "verify_args_hash", lambda a, h: True), \
			patch.object(tc.mcp_capability, "assert_decision_allowed", lambda *a: None), \
			patch.object(tc.frappe, "enqueue") as enq:
			tc.decide("ATC-1", True)
		self.assertEqual(self.doc.state, "approved")
		kw = enq.call_args.kwargs
		self.assertTrue(kw["enqueue_after_commit"])
		self.assertEqual((kw["id"], kw["user"]), ("ATC-1", "u@x.com"))

	def test_role_denied_fails_row_and_reraises(self):
		def deny(*a):
			raise tc.RoleDenied("x")
		with patch.object(tc, "verify_args_hash", lambda a, h: True), \
			patch.object(tc.mcp_capability, "assert_decision_allowed", deny):
			with self.assertRaises(tc.RoleDenied):
				tc.decide("ATC-1", True)
		self.assertEqual((self.doc.state, self.doc.error), ("failed", "permission re-check failed"))


if __name__ == "__main__":
	unittest.main()
