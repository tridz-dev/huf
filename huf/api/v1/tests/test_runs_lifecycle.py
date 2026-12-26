"""T07-PR2: v1 run lifecycle (list, events replay, cancel, resume).

`TestRunEventsUnit` and `TestRegistryAndSpec` are bench-less; `TestRunLifecycleLive`
needs a bench site (real Agent Run / Conversation / Tool Confirmation rows).
"""

import json
import unittest
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.decision.tests._helpers import unthrottled_users
from huf.api.v1 import registry
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.endpoints import runs, runs_events
from huf.api.v1.errors import AuthorizationError, ConflictError, NotFoundError, ValidationError
from huf.api.v1.openapi import get_openapi_spec
from huf.api.v1.scopes import ALLOWED_SCOPES


def _d(base, extra):
	return frappe._dict({**base, **extra})


def _run(**kw):
	base = {"agent": "A1", "conversation": "C1", "status": "Success", "response": "done",
		"start_time": "2026-01-01 10:00:00", "end_time": "2026-01-01 10:00:09", "creation": "2026-01-01 10:00:00"}
	base.update(kw)
	return base


class TestRunEventsUnit(unittest.TestCase):
	def test_ordering_ids_and_types(self):
		events = runs_events.build_events(
			_run(),
			[{"name": "m1", "role": "agent", "content": "hi", "creation": "2026-01-01 10:00:05"},
			 {"name": "m0", "role": "user", "content": "q", "creation": "2026-01-01 10:00:01"}],
			[{"name": "t1", "call_id": "c1", "tool": "search", "tool_args": '{"q": 1}', "tool_result": '{"ok": true}',
			  "status": "Completed", "creation": "2026-01-01 10:00:02", "modified": "2026-01-01 10:00:03"}],
			[],
		)
		self.assertEqual([e["type"] for e in events],
			["run.started", "tool.call", "tool.result", "message.delta", "run.completed"])
		self.assertEqual([e["id"] for e in events], ["1", "2", "3", "4", "5"])
		self.assertEqual(events[1]["data"]["arguments"], {"q": 1})
		self.assertEqual(events[2]["data"]["result"], {"ok": True})
		self.assertEqual(events[-1]["data"]["output"], "done")

	def test_user_messages_excluded_and_deterministic(self):
		msgs = [{"name": "m", "role": "user", "content": "q", "creation": "2026-01-01 10:00:01"}]
		a = runs_events.build_events(_run(), msgs, [], [])
		b = runs_events.build_events(_run(), msgs, [], [])
		self.assertEqual(a, b)
		self.assertNotIn("message.delta", [e["type"] for e in a])

	def test_failed_run_emits_run_failed(self):
		ev = runs_events.build_events(_run(status="Failed", error_message="boom", error_code="E1"), [], [], [])
		self.assertEqual(ev[-1]["type"], "run.failed")
		self.assertEqual(ev[-1]["data"]["error"], "boom")

	def test_running_run_has_no_terminal_event(self):
		ev = runs_events.build_events(_run(status="Started", end_time=None), [], [], [])
		self.assertEqual([e["type"] for e in ev], ["run.started"])

	def test_pending_confirmation_is_approval_required_only_when_pending(self):
		conf = [{"name": "ATC-1", "tool": "send_email", "state": "pending", "expires_at": "2026-01-01 11:00:00", "creation": "2026-01-01 10:00:04"},
			{"name": "ATC-2", "tool": "x", "state": "denied", "creation": "2026-01-01 10:00:04"}]
		ev = runs_events.build_events(_run(status="Started", end_time=None), [], [], conf)
		approvals = [e for e in ev if e["type"] == "approval.required"]
		self.assertEqual(len(approvals), 1)
		self.assertEqual(approvals[0]["data"]["approval_id"], "ATC-1")

	def test_running_tool_call_has_no_result(self):
		ev = runs_events.build_events(_run(status="Started"), [], [{"name": "t", "call_id": "c", "tool": "x", "status": "Started", "creation": "2026-01-01 10:00:02"}], [])
		self.assertNotIn("tool.result", [e["type"] for e in ev])

	def test_only_documented_event_types(self):
		ev = runs_events.build_events(_run(), [{"name": "m", "role": "agent", "content": "x", "creation": "2026-01-01 10:00:05"}], [], [])
		self.assertTrue({e["type"] for e in ev} <= set(runs_events.EVENT_TYPES))

	def test_parse_after(self):
		self.assertEqual(runs_events.parse_after(None), 0)
		self.assertEqual(runs_events.parse_after(""), 0)
		self.assertEqual(runs_events.parse_after("7"), 7)
		for bad in ("abc", "-1", "1.5"):
			with self.assertRaises(ValidationError):
				runs_events.parse_after(bad)

	def test_format_sse(self):
		out = runs_events.format_sse({"id": "3", "type": "tool.call", "created_at": "t", "data": {"tool": "x"}})
		self.assertTrue(out.startswith("id: 3\nevent: tool.call\ndata: "))
		self.assertTrue(out.endswith("\n\n"))
		self.assertEqual(json.loads(out.split("data: ", 1)[1])["tool"], "x")

	def test_cursor_roundtrip_and_invalid(self):
		c = runs._encode_cursor("2026-01-01 10:00:00", "RUN-1")
		self.assertEqual(runs._decode_cursor(c), ("2026-01-01 10:00:00", "RUN-1"))
		with self.assertRaises(ValidationError):
			runs._decode_cursor("!!notacursor")

	def test_parse_limit(self):
		self.assertEqual(runs._parse_limit(None), runs.DEFAULT_PAGE_LENGTH)
		self.assertEqual(runs._parse_limit("5000"), runs.MAX_PAGE_LENGTH)
		self.assertEqual(runs._parse_limit("-5"), 1)
		with self.assertRaises(ValidationError):
			runs._parse_limit("x")

	def test_parse_decision(self):
		self.assertTrue(runs._parse_decision({"decision": "Approve"}))
		self.assertFalse(runs._parse_decision({"decision": "deny"}))
		self.assertIsNone(runs._parse_decision({}))
		with self.assertRaises(ValidationError):
			runs._parse_decision({"decision": "maybe"})

	def test_public_shape_maps_cancelled_and_keeps_existing_states(self):
		d = frappe._dict(name="R", agent="A", conversation="C", response=None, creation="t")
		self.assertEqual(runs._to_public_shape(_d(d, {"status": "Failed", "error_message": "Cancelled by user"}))["status"], "cancelled")
		self.assertEqual(runs._to_public_shape(_d(d, {"status": "Failed", "error_message": "boom"}))["status"], "failed")
		self.assertEqual(runs._to_public_shape(_d(d, {"status": "Failed"}))["status"], "failed")
		self.assertEqual(runs._to_public_shape(_d(d, {"status": "Success"}))["status"], "completed")
		self.assertEqual(runs._to_public_shape(_d(d, {"status": "Started"}))["status"], "running")
		self.assertEqual(runs._to_public_shape(_d(d, {"status": "Queued"}))["status"], "queued")

	def test_public_shape_is_json_serializable(self):
		import datetime

		d = frappe._dict(name="R", agent="A", conversation="C", response=None, status="Success", creation=datetime.datetime(2026, 1, 2, 3, 4, 5))
		self.assertEqual(json.loads(json.dumps(runs._to_public_shape(d)))["created_at"], "2026-01-02 03:04:05")

	def test_scope_denied_for_key_without_scope(self):
		ctx = RequestContext(user="u@example.com", auth_mode=AuthMode.API_KEY, credential_scopes=["agents:read"])
		for fn, args in ((runs.handle_list_runs, ()), (runs.handle_cancel_run, ("R",)),
				(runs.handle_resume_run, ("R",)), (runs_events.handle_run_events, ("R",))):
			with self.assertRaises(AuthorizationError):
				fn(ctx, *args)

	def test_resume_error_mapping(self):
		class E(Exception):
			http_status_code = 409
		with self.assertRaises(ConflictError):
			runs._raise_confirmation_error(E("x"))
		E.http_status_code = 404
		with self.assertRaises(NotFoundError):
			runs._raise_confirmation_error(E("x"))
		E.http_status_code = 403
		with self.assertRaises(AuthorizationError):
			runs._raise_confirmation_error(E("x"))


class TestRegistryAndSpec(unittest.TestCase):
	def test_routes_registered_with_scopes(self):
		expect = {("GET", "/runs"): "runs:read", ("GET", "/runs/{run_id}/events"): "runs:read",
			("POST", "/runs/{run_id}/cancel"): "runs:cancel", ("POST", "/runs/{run_id}/resume"): "agents:run"}
		got = {(r.method, r.path): r.scope for r in registry.ROUTES}
		for key, scope in expect.items():
			self.assertEqual(got.get(key), scope)
			self.assertIn(scope, ALLOWED_SCOPES)

	def test_get_run_route_unchanged(self):
		r = registry.match("runs/abc", "GET")[0]
		self.assertEqual((r.operation_id, r.scope), ("getRun", "conversations:read"))

	def test_method_dispatch_on_shared_prefix(self):
		self.assertEqual(registry.match("runs/x/cancel", "POST")[0].operation_id, "cancelRun")
		self.assertEqual(registry.match("runs/x/events", "GET")[0].operation_id, "listRunEvents")

	def test_openapi_documents_event_types(self):
		spec = get_openapi_spec()
		self.assertEqual(set(spec["components"]["schemas"]["RunEvent"]["properties"]["type"]["enum"]), set(runs_events.EVENT_TYPES))
		for p in ("/huf/api/v1/runs", "/huf/api/v1/runs/{run_id}/events", "/huf/api/v1/runs/{run_id}/cancel", "/huf/api/v1/runs/{run_id}/resume"):
			self.assertIn(p, spec["paths"])


class TestRunLifecycleLive(IntegrationTestCase):
	"""Real rows on a bench site."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.agent = cls._agent()

	@staticmethod
	def _user(prefix):
		email = f"{prefix}-{frappe.generate_hash(length=6)}@example.com"
		u = frappe.get_doc({"doctype": "User", "email": email, "first_name": prefix, "send_welcome_email": 0,
			"enabled": 1, "roles": [{"role": "Huf User"}]})
		u.flags.ignore_permissions = True
		with unthrottled_users():
			u.insert()
		frappe.db.commit()
		return email

	@staticmethod
	def _agent():
		name = frappe.db.get_value("Agent", {}, "name")
		return name

	def _conv(self, user):
		frappe.set_user(user)
		c = frappe.get_doc({"doctype": "Agent Conversation", "agent": self.agent, "title": "t", "session_id": frappe.generate_hash(length=12)}).insert(ignore_permissions=True)
		frappe.set_user("Administrator")
		frappe.db.set_value("Agent Conversation", c.name, "owner", user)
		return c.name

	def _mkrun(self, conv, status="Started", **kw):
		doc = frappe.get_doc({"doctype": "Agent Run", "agent": self.agent, "conversation": conv, "status": status,
			"prompt": "p", **kw}).insert(ignore_permissions=True)
		return doc.name

	def _ctx(self, user, **kw):
		return RequestContext(user=user, auth_mode=AuthMode.SESSION, **kw)

	def setUp(self):
		if not self.agent:
			self.skipTest("no Agent on this site")
		frappe.set_user("Administrator")
		# Fresh users per test: the handlers under test commit, so rows must not leak between tests.
		self.owner = self._user("rl-owner")
		self.other = self._user("rl-other")
		self.conv = self._conv(self.owner)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.local.form_dict = frappe._dict()
		frappe.db.rollback()
		for user in (getattr(self, "owner", None), getattr(self, "other", None)):
			if not user:
				continue
			convs = frappe.get_all("Agent Conversation", filters={"owner": user}, pluck="name")
			for dt in ("Agent Tool Confirmation", "Agent Run"):
				for n in frappe.get_all(dt, filters={"conversation": ("in", convs)}, pluck="name") if convs else []:
					frappe.delete_doc(dt, n, force=True, ignore_permissions=True)
			for n in convs:
				frappe.delete_doc("Agent Conversation", n, force=True, ignore_permissions=True)
			frappe.delete_doc("User", user, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _as(self, user, **form):
		frappe.set_user(user)
		frappe.local.form_dict = frappe._dict(form)

	def test_list_only_own_runs_filters_and_pagination(self):
		mine = [self._mkrun(self.conv, "Success") for _ in range(3)]
		failed = self._mkrun(self.conv, "Failed", error_message="boom")
		cancelled = self._mkrun(self.conv, "Failed", error_message="Cancelled by user")
		theirs = self._mkrun(self._conv(self.other), "Success")
		self._as(self.owner)
		out = runs.handle_list_runs(self._ctx(self.owner))
		ids = {i["id"] for i in out["items"]}
		self.assertTrue(set(mine) | {failed, cancelled} <= ids)
		self.assertNotIn(theirs, ids)
		self._as(self.owner, status="cancelled")
		self.assertEqual({i["id"] for i in runs.handle_list_runs(self._ctx(self.owner))["items"]}, {cancelled})
		self._as(self.owner, status="failed")
		self.assertEqual({i["id"] for i in runs.handle_list_runs(self._ctx(self.owner))["items"]}, {failed})
		# pagination: walk all pages of 2 without duplicates
		seen, cursor = [], None
		for _ in range(10):
			self._as(self.owner, limit="2", **({"cursor": cursor} if cursor else {}))
			page = runs.handle_list_runs(self._ctx(self.owner))
			seen += [i["id"] for i in page["items"]]
			cursor = page["next_cursor"]
			if not cursor:
				break
		self.assertEqual(len(seen), len(set(seen)))
		self.assertTrue(set(mine) <= set(seen))

	def test_list_rejects_bad_status_and_cursor_and_restriction(self):
		self._as(self.owner, status="nope")
		with self.assertRaises(ValidationError):
			runs.handle_list_runs(self._ctx(self.owner))
		self._as(self.owner, cursor="@@")
		with self.assertRaises(ValidationError):
			runs.handle_list_runs(self._ctx(self.owner))
		self._mkrun(self.conv, "Success")
		self._as(self.owner)
		ctx = self._ctx(self.owner, credential_scopes=["runs:read"], credential_agent_restriction={"mode": "selected", "agents": ["__none__"]})
		self.assertEqual(runs.handle_list_runs(ctx)["items"], [])
		self._as(self.owner, agent_id=self.agent)
		with self.assertRaises(AuthorizationError):
			runs.handle_list_runs(ctx)

	def test_events_replay_after_and_ownership(self):
		run = self._mkrun(self.conv, "Success", response="ok")
		self._as(self.owner)
		out = runs_events.handle_run_events(self._ctx(self.owner), run)
		types = [e["type"] for e in out["items"]]
		self.assertEqual(types[0], "run.started")
		self.assertEqual(types[-1], "run.completed")
		self.assertTrue(out["terminal"])
		self._as(self.owner, after="1")
		tail = runs_events.handle_run_events(self._ctx(self.owner), run)
		self.assertEqual([e["id"] for e in tail["items"]], [str(i) for i in range(2, len(types) + 1)])
		self._as(self.other)
		with self.assertRaises(NotFoundError):
			runs_events.handle_run_events(self._ctx(self.other), run)
		with self.assertRaises(NotFoundError):
			runs_events.handle_run_events(self._ctx(self.owner), "does-not-exist")

	def test_cancel_idempotent_on_terminal_and_denied_for_others(self):
		run = self._mkrun(self.conv, "Success")
		self._as(self.owner)
		a = runs.handle_cancel_run(self._ctx(self.owner), run)
		b = runs.handle_cancel_run(self._ctx(self.owner), run)
		self.assertEqual(a["status"], "completed")
		self.assertFalse(a["cancel_requested"])
		self.assertEqual(a, b)
		self._as(self.other)
		with self.assertRaises(NotFoundError):
			runs.handle_cancel_run(self._ctx(self.other), run)

	def test_cancel_queued_run_becomes_cancelled(self):
		run = self._mkrun(self.conv, "Queued")
		self._as(self.owner)
		out = runs.handle_cancel_run(self._ctx(self.owner), run)
		self.assertTrue(out["cancel_requested"])
		self.assertIn(out["status"], ("cancelled", "cancel_requested", "running"))

	def test_cancel_running_run_reports_cancel_requested(self):
		run = self._mkrun(self.conv, "Started")
		self._as(self.owner)
		with patch("huf.ai.run_control.cancel_agent_run", return_value={"run_id": run, "status": "Started", "cancel_requested": True}):
			out = runs.handle_cancel_run(self._ctx(self.owner), run)
		self.assertEqual(out["status"], "cancel_requested")
		self.assertTrue(out["cancel_requested"])

	def test_cancel_scope_and_agent_restriction(self):
		run = self._mkrun(self.conv, "Started")
		self._as(self.owner)
		with self.assertRaises(AuthorizationError):
			runs.handle_cancel_run(self._ctx(self.owner, credential_scopes=["runs:read"]), run)
		with self.assertRaises(AuthorizationError):
			runs.handle_cancel_run(self._ctx(self.owner, credential_scopes=["runs:cancel"], credential_agent_restriction={"mode": "selected", "agents": ["other"]}), run)

	def _confirmation(self, run, user):
		from huf.ai import tool_confirmation as tc
		return frappe.get_doc({"doctype": tc.DOCTYPE, "user": user, "tool": "t", "state": "pending",
			"conversation": self.conv, "agent_run": run,
			"expires_at": frappe.utils.add_to_date(frappe.utils.now_datetime(), minutes=10),
			"args_hash": tc.args_hash({}), "summary": "{}", "redacted_args": "{}", "raw_args": "{}"}).insert(ignore_permissions=True).name

	def test_resume_agent_run_deny_idempotent_and_conflict(self):
		run = self._mkrun(self.conv, "Started")
		conf = self._confirmation(run, self.owner)
		self._as(self.owner, decision="deny")
		out = runs.handle_resume_run(self._ctx(self.owner), run)
		self.assertEqual(out["approval_state"], "denied")
		self.assertTrue(out["resumed"])
		# replaying the same decision is a no-op 200
		self._as(self.owner, decision="deny", approval_id=conf)
		again = runs.handle_resume_run(self._ctx(self.owner), run)
		self.assertFalse(again["resumed"])
		# the opposite decision now conflicts; nothing pending without approval_id
		self._as(self.owner, decision="approve", approval_id=conf)
		with self.assertRaises(ConflictError):
			runs.handle_resume_run(self._ctx(self.owner), run)

	def test_resume_validation_and_ownership(self):
		run = self._mkrun(self.conv, "Started")
		self._as(self.owner)
		with self.assertRaises(ValidationError):
			runs.handle_resume_run(self._ctx(self.owner), run)
		self._as(self.owner, decision="approve")
		with self.assertRaises(ConflictError):
			runs.handle_resume_run(self._ctx(self.owner), run)
		self._as(self.other, decision="approve")
		with self.assertRaises(NotFoundError):
			runs.handle_resume_run(self._ctx(self.other), run)
		with self.assertRaises(NotFoundError):
			runs.handle_resume_run(self._ctx(self.owner), "missing-run")

	def test_resume_approve_enqueues_execution(self):
		run = self._mkrun(self.conv, "Started")
		conf = self._confirmation(run, self.owner)
		self._as(self.owner, decision="approve", approval_id=conf)
		with patch("frappe.enqueue") as enq, patch("huf.ai.tool_confirmation.assert_user_may_run"), patch("huf.ai.tool_confirmation.assert_agent_scope"):
			out = runs.handle_resume_run(self._ctx(self.owner), run)
		self.assertEqual(out["approval_state"], "approved")
		enq.assert_called_once()
		self.assertEqual(enq.call_args.args[0], "huf.ai.tool_confirmation.run_approved")

	def test_resume_wrong_approval_id_conflicts(self):
		run = self._mkrun(self.conv, "Started")
		self._confirmation(run, self.owner)
		self._as(self.owner, decision="approve", approval_id="nope")
		with self.assertRaises(ConflictError):
			runs.handle_resume_run(self._ctx(self.owner), run)

	def test_sse_stream_replays_then_ends_on_terminal(self):
		run = self._mkrun(self.conv, "Success")
		chunks = list(runs_events._sse_stream(run, 0))
		self.assertTrue(chunks[0].startswith("id: 1\nevent: run.started"))
		self.assertIn("event: run.completed", chunks[-1])
		self.assertEqual(list(runs_events._sse_stream(run, 99)), [])


class _ResumeCache:
	"""In-memory ``frappe.cache`` with the lock the shared idempotency module takes."""

	def __init__(self):
		self.store = {}

	def lock(self, name, timeout=None, blocking_timeout=None):
		return MagicMock(**{"acquire.return_value": True})

	def get_value(self, key):
		return self.store.get(key)

	def set_value(self, key, value, expires_in_sec=None):
		self.store[key] = value


class TestResumeIdempotencyUnit(unittest.TestCase):
	def _ctx(self, credential_id=None):
		return frappe._dict(user="u@example.com", credential_id=credential_id)

	def _key(self, value):
		return patch("huf.api.idempotency.read_key", return_value=value)

	def test_no_header_calls_through_every_time(self):
		calls = []
		with self._key(None):
			for _ in range(2):
				runs._with_idempotency(self._ctx(), "R", {}, lambda: calls.append(1) or {"ok": 1})
		self.assertEqual(len(calls), 2)

	def test_same_key_replays_stored_result(self):
		calls = []
		with self._key("k1"), patch.object(frappe, "cache", _ResumeCache(), create=True):
			a = runs._with_idempotency(self._ctx(), "R", {}, lambda: calls.append(1) or {"resumed": True})
			b = runs._with_idempotency(self._ctx(), "R", {}, lambda: calls.append(1) or {"resumed": True})
			c = runs._with_idempotency(self._ctx(), "R2", {}, lambda: calls.append(1) or {"resumed": True})
		self.assertEqual(len(calls), 2)
		self.assertTrue(b["idempotent_replay"])
		self.assertNotIn("idempotent_replay", a)
		self.assertNotIn("idempotent_replay", c)

	def test_same_key_with_another_payload_conflicts(self):
		from huf.api.idempotency import IdempotencyConflictError

		with self._key("k1"), patch.object(frappe, "cache", _ResumeCache(), create=True):
			runs._with_idempotency(self._ctx(), "R", {"decision": "approve"}, lambda: {"resumed": True})
			with self.assertRaises(IdempotencyConflictError):
				runs._with_idempotency(self._ctx(), "R", {"decision": "deny"}, lambda: {"resumed": True})

	def test_other_credential_of_the_same_user_is_independent(self):
		calls = []
		with self._key("k1"), patch.object(frappe, "cache", _ResumeCache(), create=True):
			runs._with_idempotency(self._ctx("KEY-1"), "R", {}, lambda: calls.append(1) or {"resumed": True})
			runs._with_idempotency(self._ctx("KEY-2"), "R", {}, lambda: calls.append(1) or {"resumed": True})
		self.assertEqual(len(calls), 2)
