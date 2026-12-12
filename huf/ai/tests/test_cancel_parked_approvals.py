"""Round 11: cancelling a run that already ended with a parked approval, and the realtime event on resolve.

Pure unit tests over an in-memory fake of the two tables involved (Agent Tool Call, Agent Tool Confirmation).
A live bound-site run is NOT covered here.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai import run_control as rc
from huf.ai import tool_confirmation as tc
from huf.ai.graph.procedure_runtime import close_dangling_steps

PENDING_RESULT = {"type": "confirmation_request", "id": "ATC-1", "state": "pending"}


class FakeStore:
	"""Just enough of frappe.get_all / frappe.db for run_control and tool_confirmation's cancel path."""

	def __init__(self):
		self.calls = {"TC-1": {"name": "TC-1", "agent_run": "R1", "tool": "t", "call_id": "c-1", "status": "Awaiting Approval", "tool_result": PENDING_RESULT, "error_message": None}}
		self.confs = {"ATC-1": {"name": "ATC-1", "agent_run": "R1", "tool_call_id": "c-1", "state": "pending", "raw_args": "{}", "error": None}}
		self.published = []

	def _table(self, doctype):
		return self.calls if doctype == "Agent Tool Call" else self.confs

	@staticmethod
	def _match(row, filters):
		for key, want in (filters or {}).items():
			if isinstance(want, list) and want and want[0] == "in":
				if row.get(key) not in want[1]:
					return False
			elif row.get(key) != want:
				return False
		return True

	def get_all(self, doctype, filters=None, fields=None, pluck=None, **kw):
		rows = [r for r in self._table(doctype).values() if self._match(r, filters)]
		if pluck:
			return [r[pluck] for r in rows]
		return [SimpleNamespace(**r, get=lambda k, d=None, _r=r: _r.get(k, d)) for r in rows]

	def set_value(self, doctype, name, a, b=None, **kw):
		self._table(doctype)[name].update(a if isinstance(a, dict) else {a: b})

	def get_value(self, doctype, name, field=None, *a, **kw):
		if doctype == "Agent Tool Confirmation":
			return self.confs[name].get(field)
		return "CONV-1" if doctype == "Agent Run" else None

	def commit(self):
		pass

	def savepoint(self, name):
		self.savepoints = getattr(self, "savepoints", []) + [(name, {k: dict(v) for k, v in self.confs.items()})]

	def release_savepoint(self, name):
		pass

	def rollback(self, save_point=None):
		if save_point:
			snap = dict(self.savepoints)[save_point]
			self.confs = {k: dict(v) for k, v in snap.items()}
			self.sp_rollbacks = getattr(self, "sp_rollbacks", 0) + 1
			return
		self.rollbacks = getattr(self, "rollbacks", 0) + 1


class TestCancelEndedRunWithParkedApproval(unittest.TestCase):
	def setUp(self):
		self.store = FakeStore()
		store = self.store
		self.patches = [
			patch.object(rc, "_assert_can_cancel", lambda run_id: SimpleNamespace(status="Success", creation=None, execution_mode="stream")),
			patch.object(rc, "_relabel_fresh_disconnect", lambda run_id: False),
			patch.object(rc.frappe, "get_all", store.get_all),
			patch.object(rc.frappe, "db", store, create=True),
			patch.object(tc, "_append_followup", lambda doc, state, result: None),
			patch.object(tc, "_publish", lambda event, doc, agent_run=None, after_commit=False: store.published.append((event, doc.state, after_commit))),
			patch.object(tc.frappe, "get_doc", lambda dt, name: SimpleNamespace(**store.confs[name])),
			patch("huf.ai.providers.litellm._publish_stream_tool_outcome", lambda ctx, call, tool, result, *a, **kw: store.published.append(("tool", call["id"], result))),
		]
		for p in self.patches:
			p.start()
			self.addCleanup(p.stop)

	def test_cancel_fails_the_parked_row_and_expires_the_confirmation(self):
		out = rc.cancel_agent_run("R1")
		self.assertTrue(out["cancel_requested"])
		self.assertEqual(self.store.calls["TC-1"]["status"], "Failed")
		self.assertEqual(self.store.calls["TC-1"]["error_message"], rc.CANCELLED_BY_USER)
		conf = self.store.confs["ATC-1"]
		self.assertEqual((conf["state"], conf["error"], conf["raw_args"]), ("expired", rc.CANCELLED_BY_USER, ""))
		self.assertEqual(conf["reason"], "cancelled")  # the UI reads this field, not the error text

	def test_chat_is_told_the_call_failed_and_the_card_resolved(self):
		rc.cancel_agent_run("R1")
		kinds = [e[0] for e in self.store.published]
		self.assertIn("tool", kinds)
		self.assertIn("approval-resolved", kinds)

	def test_a_cancelled_confirmation_can_never_be_approved(self):
		rc.cancel_agent_run("R1")
		conf = SimpleNamespace(**self.store.confs["ATC-1"], user="u@x", expires_at="2999-01-01 00:00:00")
		with patch.object(tc.frappe, "session", SimpleNamespace(user="u@x"), create=True), \
				patch.object(tc.frappe.db, "exists", lambda *a, **k: True, create=True), \
				patch.object(tc.frappe, "get_doc", lambda *a, **k: conf):
			with self.assertRaises(tc.Expired):
				tc.decide("ATC-1", True)

	def test_cancel_never_overwrites_a_confirmation_decided_meanwhile(self):
		# decide() committed "executed" between the pending listing and the sweep: the listing is stale.
		self.store.confs["ATC-1"]["state"] = "executed"
		with patch.object(self.store, "get_all", lambda dt, filters=None, **kw: ["ATC-1"] if dt == "Agent Tool Confirmation" else FakeStore.get_all(self.store, dt, filters, **kw)):
			out = rc.cancel_agent_run("R1")
		self.assertFalse(out["cancel_requested"])
		self.assertEqual(self.store.confs["ATC-1"]["state"], "executed")
		self.assertIsNone(self.store.confs["ATC-1"]["error"])
		self.assertEqual(self.store.calls["TC-1"]["status"], "Awaiting Approval")

	def test_skipped_row_does_not_roll_back_the_callers_transaction(self):
		self.store.confs["ATC-1"]["state"] = "executed"
		self.assertFalse(tc._sweep_row("ATC-1", {"state": "expired"}, "expired", only_if_pending=True))
		self.assertEqual(getattr(self.store, "rollbacks", 0), 0)

	def test_legacy_confirmation_without_call_id_still_fails_its_parked_row(self):
		self.store.confs["ATC-1"]["tool_call_id"] = ""
		self.store.confs["ATC-1"]["tool"] = "t"
		self.store.calls["TC-1"]["call_id"] = None
		rc.cancel_agent_run("R1")
		self.assertEqual(self.store.calls["TC-1"]["status"], "Failed")

	def test_two_legacy_confirmations_for_one_tool_settle_two_distinct_rows(self):
		st = self.store
		st.calls["TC-2"] = dict(st.calls["TC-1"], name="TC-2", call_id="c-2")
		st.calls["TC-1"]["call_id"] = "c-1"
		st.confs["ATC-2"] = dict(st.confs["ATC-1"], name="ATC-2")
		for k in ("ATC-1", "ATC-2"):
			st.confs[k].update(tool_call_id="", tool="t")
		rc.cancel_agent_run("R1")
		self.assertEqual((st.calls["TC-1"]["status"], st.calls["TC-2"]["status"]), ("Failed", "Failed"))

	def test_legacy_confirmation_with_no_parked_row_expires_without_failing_other_rows(self):
		st = self.store
		st.confs["ATC-1"].update(tool_call_id="", tool="other-tool")
		n = rc.cancel_parked_approvals("R1")
		self.assertEqual(st.confs["ATC-1"]["state"], "expired")
		self.assertEqual(st.calls["TC-1"]["status"], "Awaiting Approval")
		self.assertEqual(n, 1)

	def test_successful_sweep_releases_its_savepoint(self):
		released = []
		self.store.release_savepoint = lambda name: released.append(name)
		tc._sweep_row("ATC-1", {"state": "expired"}, "expired", only_if_pending=True, own_transaction=False)
		self.assertEqual(len(released), 1)

	def test_successful_sweep_does_not_commit_the_callers_transaction(self):
		commits = []
		self.store.commit = lambda: commits.append(1)
		rc.cancel_agent_run("R1")
		self.assertEqual(commits, [])

	def test_failure_after_set_value_rolls_back_to_the_savepoint(self):
		# set_value succeeded, then the follow-up raised: the row must not stay expired in the caller's transaction.
		with patch.object(tc, "_append_followup", side_effect=RuntimeError("boom")), \
				patch.object(tc.frappe, "log_error", lambda *a, **k: None, create=True):
			ok = tc._sweep_row("ATC-1", {"state": "expired"}, "expired", only_if_pending=True, own_transaction=False)
		self.assertFalse(ok)
		self.assertEqual(self.store.confs["ATC-1"]["state"], "pending")
		self.assertEqual(self.store.sp_rollbacks, 1)
		self.assertEqual(getattr(self.store, "rollbacks", 0), 0)

	def test_cancel_path_publishes_after_commit(self):
		rc.cancel_agent_run("R1")
		resolved = [e for e in self.store.published if e[0] == "approval-resolved"]
		self.assertEqual([e[2] for e in resolved], [True])

	def test_own_transaction_sweep_publishes_immediately(self):
		tc._sweep_row("ATC-1", {"state": "expired"}, "expired")
		resolved = [e for e in self.store.published if e[0] == "approval-resolved"]
		self.assertEqual([e[2] for e in resolved], [False])

	def test_cancel_is_a_noop_when_nothing_is_parked(self):
		self.store.calls.clear()
		self.store.confs.clear()
		out = rc.cancel_agent_run("R1")
		self.assertFalse(out["cancel_requested"])
		self.assertEqual(out["status"], "Success")

	def test_cancel_is_idempotent(self):
		rc.cancel_agent_run("R1")
		self.assertFalse(rc.cancel_agent_run("R1")["cancel_requested"])


class TestResolvePublishesRealtime(unittest.TestCase):
	def _resolve(self, state):
		store = FakeStore()
		seen = []
		conf = SimpleNamespace(agent_run="R1", tool_call_id="c-1", conversation="CONV-1", user="u@x", tool="t")
		with patch.object(rc.frappe, "get_all", store.get_all), patch.object(rc.frappe, "db", store, create=True), \
				patch("huf.ai.providers.litellm._publish_stream_tool_outcome", lambda ctx, call, tool, result, *a, **kw: seen.append((ctx, call, result, kw))):
			rc.resolve_parked_tool_call(conf, state)
		return store, seen

	def test_denied_publishes_a_failed_tool_call_keyed_by_the_model_call_id(self):
		store, seen = self._resolve("denied")
		self.assertEqual(store.calls["TC-1"]["status"], "Failed")
		ctx, call, result, kw = seen[0]
		self.assertEqual((ctx["conversation_id"], ctx["agent_run_id"], call["id"]), ("CONV-1", "R1", "c-1"))
		self.assertFalse(result["ok"])
		self.assertEqual(kw["user"], "u@x")

	def test_executed_publishes_a_completed_tool_call(self):
		_, seen = self._resolve("executed")
		self.assertTrue(seen[0][2]["ok"])

	def test_no_row_no_event(self):
		store = FakeStore()
		store.calls["TC-1"]["status"] = "Completed"
		seen = []
		with patch.object(rc.frappe, "get_all", store.get_all), patch.object(rc.frappe, "db", store, create=True), \
				patch("huf.ai.providers.litellm._publish_stream_tool_outcome", lambda *a, **k: seen.append(1)):
			rc.resolve_parked_tool_call(SimpleNamespace(agent_run="R1", tool_call_id="c-1"), "denied")
		self.assertEqual(seen, [])


class TestDanglingProcedureSteps(unittest.TestCase):
	def test_running_steps_of_a_failed_run_are_closed_as_failed(self):
		steps = [
			SimpleNamespace(node_id="a", status="Completed", error=None, completed_at="T0"),
			SimpleNamespace(node_id="each", status="Running", error=None, completed_at=None),
		]
		run = SimpleNamespace(steps=steps)
		self.assertEqual(close_dangling_steps(run, "foreach 'each' exceeds max_iterations (3)", "T1"), 1)
		self.assertEqual((steps[0].status, steps[0].completed_at), ("Completed", "T0"))
		self.assertEqual((steps[1].status, steps[1].completed_at), ("Failed", "T1"))
		self.assertIn("max_iterations", steps[1].error)


if __name__ == "__main__":
	unittest.main()


class TestIsolateFrappeLocalDeepCopy(unittest.TestCase):
	def test_nested_session_and_flags_are_not_shared_with_the_parent(self):
		from frappe.utils.local import _contextvar

		from huf.ai.agent import integration

		parent = {"session": {"user": "u", "data": {"k": [1]}}, "flags": {"nested": {"a": 1}}}
		token = _contextvar.set(parent)
		try:
			integration._isolate_frappe_local()
			child = _contextvar.get()
			child["session"]["data"]["k"].append(2)
			child["flags"]["nested"]["a"] = 99
		finally:
			_contextvar.reset(token)
		self.assertEqual(parent["session"]["data"]["k"], [1])
		self.assertEqual(parent["flags"]["nested"]["a"], 1)


class TestIsolateFrappeLocalFallback(unittest.TestCase):
	def test_uncopyable_leaf_does_not_re_share_the_surrounding_containers(self):
		import threading

		from frappe.utils.local import _contextvar

		from huf.ai.agent import integration

		lock = threading.Lock()  # deepcopy raises TypeError on a lock
		parent = {"session": {"user": "u", "data": {"k": [1]}}, "flags": {"nested": {"a": 1}, "lock": lock}}
		token = _contextvar.set(parent)
		try:
			integration._isolate_frappe_local()
			child = _contextvar.get()
			child["session"]["data"]["k"].append(2)
			child["flags"]["nested"]["a"] = 99
			child["flags"]["extra"] = True
		finally:
			_contextvar.reset(token)
		self.assertIsNot(child["flags"], parent["flags"])
		self.assertEqual(parent["session"]["data"]["k"], [1])
		self.assertEqual(parent["flags"]["nested"]["a"], 1)
		self.assertNotIn("extra", parent["flags"])
		self.assertIs(child["flags"]["lock"], lock)
