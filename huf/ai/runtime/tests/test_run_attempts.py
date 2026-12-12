"""Run attempts, leases and idempotent tool-call replay (T01-PR4).

``TestLeasePolicy`` / ``TestIdempotencyUnit`` are pure unit tests; ``TestRunLeasesIntegration``
needs a bench (real ``tabAgent Run`` / ``tabAgent Tool Call``)."""

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from huf.ai.runtime import idempotency as idem
from huf.ai.runtime import leases
from huf.ai.runtime.ledger import call_sig, ledger_entry
from huf.ai.runtime.pools import Pool


class _Tool:
	def __init__(self, name, result="did-it"):
		self.name = name
		self.calls = 0
		self.result = result

		async def on_invoke_tool(ctx=None, args_json=None):
			self.calls += 1
			return self.result

		self.on_invoke_tool = on_invoke_tool


class TestLeasePolicy(unittest.TestCase):
	def test_max_attempts_from_pool_policy(self):
		self.assertEqual(leases.max_attempts_for(Pool("p", "q", failure_policy="Fail", retry_count=5)), 1)
		self.assertEqual(leases.max_attempts_for(Pool("p", "q", failure_policy="Retry N", retry_count=2)), 3)
		self.assertEqual(leases.max_attempts_for(Pool("p", "q", failure_policy="Requeue elsewhere")), 2)

	def test_no_pool_defaults_to_one_attempt(self):
		with patch.object(frappe, "conf", frappe._dict()):
			self.assertEqual(leases.max_attempts_for(None), 1)
		with patch.object(frappe, "conf", frappe._dict(huf_run_max_attempts=3)):
			self.assertEqual(leases.max_attempts_for(None), 3)

	def test_retry_decision(self):
		self.assertEqual(leases.retry_decision({"attempt": 1, "max_attempts": 2}, False), ("requeue", None))
		self.assertEqual(leases.retry_decision({"attempt": 2, "max_attempts": 2}, False)[0], "fail")
		self.assertEqual(leases.retry_decision({"attempt": 1, "max_attempts": None}, False)[0], "fail")
		self.assertEqual(
			leases.retry_decision({"attempt": 1, "max_attempts": 5}, True), ("fail", leases.NEEDS_HUMAN)
		)

	def test_flag_default_off(self):
		with patch.object(frappe, "conf", frappe._dict()):
			self.assertFalse(leases.enabled())
		with patch.object(frappe, "conf", frappe._dict(huf_run_leases=1)):
			self.assertTrue(leases.enabled())

	def test_lease_live(self):
		now = now_datetime()
		self.assertTrue(leases.lease_live({"lease_expires_at": add_to_date(now, seconds=5)}, now))
		self.assertFalse(leases.lease_live({"lease_expires_at": add_to_date(now, seconds=-5)}, now))
		self.assertFalse(leases.lease_live({"lease_expires_at": None}, now))


class TestIdempotencyUnit(unittest.TestCase):
	def test_ledger_sig_is_the_desktop_sig(self):
		from huf.ai.desktop import executor

		self.assertEqual(
			executor._call_sig("fs.write", {"b": 1, "a": 2}), call_sig("fs.write", {"a": 2, "b": 1})
		)
		self.assertEqual(ledger_entry("s", "op", 1, None), {"sig": "s", "op": "op", "at": 1, "final": None})

	def test_key_is_attempt_independent_and_ordinal_sensitive(self):
		k1 = idem.make_key("R1", "t", {"x": 1}, 1)
		self.assertEqual(k1, idem.make_key("R1", "t", {"x": 1}, 1))
		self.assertNotEqual(k1, idem.make_key("R1", "t", {"x": 1}, 2))
		self.assertNotEqual(k1, idem.make_key("R2", "t", {"x": 1}, 1))
		self.assertNotIn("x", k1)  # only a hash is stored

	def test_ordinals_count_identical_calls_and_reset(self):
		idem.reset_attempt("R9")
		self.assertEqual(idem.next_ordinal("R9", 1, "s"), 1)
		self.assertEqual(idem.next_ordinal("R9", 1, "s"), 2)
		self.assertEqual(idem.next_ordinal("R9", 1, "other"), 1)
		idem.reset_attempt("R9")
		self.assertEqual(idem.next_ordinal("R9", 1, "s"), 1)

	def test_classify(self):
		with patch.object(frappe, "conf", frappe._dict()):
			self.assertEqual(idem.classify("x", "Get List"), idem.READ)
			self.assertEqual(idem.classify("x", "Create Document"), idem.WRITE)
			self.assertEqual(idem.classify("x", "POST"), idem.EXTERNAL)
			self.assertEqual(idem.classify("get_weather"), idem.READ)
			self.assertEqual(idem.classify("send_whatsapp"), idem.EXTERNAL)
		with patch.object(frappe, "conf", frappe._dict(huf_tool_effect_classes={"send_whatsapp": "write"})):
			self.assertEqual(idem.classify("send_whatsapp"), idem.WRITE)

	def test_result_text(self):
		self.assertEqual(idem._result_text({"output": "hi"}), "hi")
		self.assertEqual(json.loads(idem._result_text({"a": 1})), {"a": 1})
		self.assertEqual(idem._result_text('{"output": "x"}'), "x")

	def test_wrap_is_noop_when_flag_off(self):
		t = _Tool("t")
		inner = t.on_invoke_tool
		with patch.object(frappe, "conf", frappe._dict()):
			idem.wrap_tools([t])
		self.assertIs(t.on_invoke_tool, inner)

	def test_wrapper_passthrough_without_run(self):
		t = _Tool("t")
		with patch.object(frappe, "conf", frappe._dict(huf_run_leases=1)):
			idem.wrap_tools([t])
			idem.wrap_tools([t])  # idempotent wrap
			with patch.object(frappe, "flags", frappe._dict()):
				self.assertEqual(asyncio.run(t.on_invoke_tool(None, "{}")), "did-it")
		self.assertEqual(t.calls, 1)


def _make_run(status="Queued", **extra):
	agent = frappe.get_all("Agent", pluck="name", limit=1)
	conv = frappe.get_doc(
		{"doctype": "Agent Conversation", "title": "t01pr4", "agent": agent[0] if agent else None}
	)
	conv.flags.ignore_mandatory = True
	conv.flags.ignore_links = True
	conv.insert(ignore_permissions=True)
	run = frappe.get_doc(
		{
			"doctype": "Agent Run",
			"conversation": conv.name,
			"agent": agent[0] if agent else None,
			"prompt": "p",
			"status": "Queued",
			**extra,
		}
	)
	run.flags.ignore_mandatory = True
	run.flags.ignore_links = True
	run.insert(ignore_permissions=True)
	if status != "Queued":
		frappe.db.set_value("Agent Run", run.name, "status", status)
	frappe.db.commit()
	return run.name


class TestRunLeasesIntegration(unittest.TestCase):
	"""Bench: guarded SQL state machine, expiry recovery, and crash-retry replay."""

	def setUp(self):
		frappe.set_user("Administrator")
		self.conf = patch.object(frappe, "conf", frappe._dict({**frappe.conf, "huf_run_leases": 1}))
		self.conf.start()
		self.addCleanup(self.conf.stop)

	def _v(self, run, *f):
		return frappe.db.get_value("Agent Run", run, list(f), as_dict=True)

	def test_attempt_lease_lifecycle(self):
		run = _make_run()
		pool = Pool("pool-x", "huf-x", failure_policy="Retry N", retry_count=2, default_deadline_s=60)
		self.assertEqual(leases.begin_attempt(run, pool, owner="h:1"), 1)
		v = self._v(
			run, "attempt", "max_attempts", "lease_owner", "lease_expires_at", "queue_name", "deadline_at"
		)
		self.assertEqual((v.attempt, v.max_attempts, v.lease_owner, v.queue_name), (1, 3, "h:1", "huf-x"))
		self.assertIsNotNone(v.deadline_at)
		self.assertFalse(leases.renew(run, owner="other:2"), "non-owner cannot renew")
		self.assertTrue(leases.renew(run, owner="h:1"))
		self.assertFalse(leases.release(run, owner="other:2"))
		self.assertTrue(leases.release(run, owner="h:1"))
		self.assertIsNone(self._v(run, "lease_owner").lease_owner)

	def test_begin_attempt_refuses_non_queued(self):
		run = _make_run(status="Failed")
		self.assertEqual(leases.begin_attempt(run, None, owner="h:1"), 0)
		self.assertFalse(self._v(run, "attempt").attempt)

	def test_policy_snapshot_survives_policy_change(self):
		run = _make_run()
		leases.begin_attempt(run, Pool("p", "q", failure_policy="Retry N", retry_count=1), owner="h:1")
		frappe.db.set_value("Agent Run", run, "status", "Queued")
		self.assertEqual(leases.begin_attempt(run, Pool("p", "q", failure_policy="Fail"), owner="h:2"), 2)
		self.assertEqual(self._v(run, "max_attempts").max_attempts, 2)

	def _crash(self, run, owner="dead:1"):
		"""Simulate kill -9 mid-run: Started, lease taken, never renewed, now expired."""
		leases.begin_attempt(run, None, owner=owner)
		frappe.db.sql(
			"update `tabAgent Run` set status='Started', lease_expires_at=%s where name=%s",
			(add_to_date(now_datetime(), seconds=-1), run),
		)
		frappe.db.commit()

	def test_expired_lease_requeues_within_policy_then_exhausts(self):
		run = _make_run(max_attempts=2)
		woken = []
		self._crash(run)
		out = leases.recover_expired(on_requeue=woken.append)
		self.assertIn(run, out["requeued"])
		self.assertEqual(self._v(run, "status").status, "Queued")
		self.assertTrue(woken)
		self._crash(run)  # attempt 2 also dies
		out = leases.recover_expired()
		self.assertIn(run, out["failed"])
		v = self._v(run, "status", "error_message")
		self.assertEqual((v.status, v.error_message), ("Failed", leases.LEASE_EXHAUSTED))

	def test_live_lease_is_not_recovered(self):
		run = _make_run(max_attempts=3)
		leases.begin_attempt(run, None, owner="h:1")
		frappe.db.set_value("Agent Run", run, "status", "Started")
		frappe.db.commit()
		out = leases.recover_expired()
		self.assertNotIn(run, out["requeued"] + out["failed"])

	def test_cancel_during_retry_never_reruns(self):
		run = _make_run(max_attempts=3)
		self._crash(run)
		with patch("huf.ai.run_control.is_run_cancelled", return_value=True):
			out = leases.recover_expired()
		self.assertIn(run, out["failed"])
		self.assertEqual(self._v(run, "status").status, "Failed")

	def test_inflight_external_call_needs_human(self):
		run = _make_run(max_attempts=3)
		self._crash(run)
		self._tool_row(run, "send_sms", "Started", idem.EXTERNAL, "k-ext", 1)
		out = leases.recover_expired()
		self.assertIn(run, out["failed"])
		self.assertEqual(self._v(run, "error_message").error_message, leases.NEEDS_HUMAN)

	def _tool_row(self, run, tool, status, effect, key, attempt, result=None, call_id=None):
		doc = frappe.get_doc(
			{
				"doctype": "Agent Tool Call",
				"agent_run": run,
				"tool": tool,
				"status": status,
				"effect_class": effect,
				"idempotency_key": key,
				"attempt": attempt,
				"tool_result": result,
				"call_id": call_id,
			}
		)
		doc.flags.ignore_links = True
		doc.insert(ignore_permissions=True)
		frappe.db.commit()
		return doc.name

	def _invoke(self, tool, run, args, call_id):
		frappe.flags.huf_current_agent_run_id = run
		try:
			return asyncio.run(tool.on_invoke_tool(SimpleNamespace(tool_call_id=call_id), json.dumps(args)))
		finally:
			frappe.flags.huf_current_agent_run_id = None

	def test_kill_worker_mid_tool_call_one_effect_20_loops(self):
		"""Chaos (deterministic): attempt 1 completes a write tool then the worker dies; the retry
		re-issues the same call under a new provider id and must NOT execute it again."""
		for i in range(20):
			run = _make_run(max_attempts=2)
			tool = _Tool("create_note", result="created NOTE-1")
			idem.wrap_tools([tool])
			with patch.object(idem, "_tool_type", return_value="Create Document"):
				idem.reset_attempt(run)
				leases.begin_attempt(run, None, owner="w:1")
				self._tool_row(run, "create_note", "Queued", None, None, None, call_id=f"a1-{i}")
				self.assertEqual(self._invoke(tool, run, {"title": "x"}, f"a1-{i}"), "created NOTE-1")
				row = frappe.db.get_value(
					"Agent Tool Call",
					{"call_id": f"a1-{i}"},
					["name", "idempotency_key", "attempt"],
					as_dict=True,
				)
				self.assertEqual(row.attempt, 1)
				frappe.db.set_value(
					"Agent Tool Call",
					row.name,
					{"status": "Completed", "tool_result": json.dumps({"output": "created NOTE-1"})},
				)
				frappe.db.sql(
					"update `tabAgent Run` set status='Started', lease_expires_at=%s where name=%s",
					(add_to_date(now_datetime(), seconds=-1), run),
				)
				frappe.db.commit()
				self.assertIn(run, leases.recover_expired()["requeued"])
				idem.reset_attempt(run)
				self.assertEqual(leases.begin_attempt(run, None, owner="w:2"), 2)
				out = self._invoke(tool, run, {"title": "x"}, f"a2-{i}")  # new provider id
			self.assertEqual(out, "created NOTE-1")
			self.assertEqual(tool.calls, 1, f"loop {i}: write tool executed twice")
			pend = idem.take_pending(run, f"a2-{i}")
			self.assertEqual((pend.get("replayed"), pend.get("idempotency_key")), (1, row.idempotency_key))

	def test_read_tool_reexecutes_on_retry(self):
		run = _make_run(max_attempts=2)
		tool = _Tool("get_stock")
		idem.wrap_tools([tool])
		with patch.object(idem, "_tool_type", return_value="Get Value"):
			leases.begin_attempt(run, None, owner="w:1")
			key = idem.make_key(run, "get_stock", {"i": 1}, 1)
			self._tool_row(run, "get_stock", "Completed", idem.READ, key, 1, result={"output": "old"})
			frappe.db.set_value("Agent Run", run, "status", "Queued")
			leases.begin_attempt(run, None, owner="w:2")
			idem.reset_attempt(run)
			self.assertEqual(self._invoke(tool, run, {"i": 1}, "c2"), "did-it")
		self.assertEqual(tool.calls, 1)

	def test_process_tool_call_applies_pending_stamp(self):
		from huf.ai.agent.integration import process_tool_call

		run = _make_run()
		idem.stamp(run, "pc-1", {"idempotency_key": "kk", "effect_class": idem.WRITE, "attempt": 1})
		name = process_tool_call(run, None, name="create_note", args="{}", tool_call_id="pc-1")
		v = frappe.db.get_value(
			"Agent Tool Call", name, ["idempotency_key", "effect_class", "attempt"], as_dict=True
		)
		self.assertEqual((v.idempotency_key, v.effect_class, v.attempt), ("kk", "write", 1))

	def test_sweep_stale_runs_skips_leased_runs(self):
		from huf.ai import run_control

		r = {"name": "X", "lease_owner": "h:1", "lease_expires_at": add_to_date(now_datetime(), seconds=60)}
		self.assertEqual(run_control._skip_reason(r, None, None, lambda n: False), "lease live")
		with patch.object(frappe, "conf", frappe._dict()):  # flag off: old heuristics apply
			self.assertNotIn(
				"lease",
				run_control._skip_reason(
					{**r, "execution_mode": "stream", "modified": None},
					now_datetime(),
					now_datetime(),
					lambda n: True,
				)
				or "",
			)
