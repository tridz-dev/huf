"""Trace read API (T03-PR4): contract shape, permission matrix, legacy fallback, truncation."""

import json
from datetime import datetime, timedelta
from unittest import TestCase

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.observability import api, assemble
from huf.ai.observability.ids import new_span_id, new_trace_id

T0 = datetime(2026, 1, 1, 10, 0, 0)
USERS = {
	"owner": "tr4-owner@example.com",
	"other": "tr4-other@example.com",
	"portal": "tr4-portal@example.com",
}


class TestAssembleUnit(TestCase):
	"""Pure contract tests: no database."""

	def _gate(self, allowed):
		gate = assemble.Gate()
		gate.can_read = lambda dt, row: row["name"] in allowed
		return gate

	def test_schema_snapshot_and_redaction(self):
		items = [
			(
				assemble.AGENT_RUN,
				{
					"name": "R1",
					"span_id": "a" * 16,
					"parent_span_id": None,
					"trace_id": "t",
					"status": "Success",
					"agent": "A",
					"start_time": T0,
					"end_time": T0 + timedelta(seconds=2),
					"cost": 1.5,
				},
			),
			(
				assemble.TOOL_CALL,
				{
					"name": "TC1",
					"span_id": "b" * 16,
					"parent_span_id": "a" * 16,
					"trace_id": "t",
					"status": "Completed",
					"tool": "x",
					"agent_run": "R1",
					"started_at": T0,
					"ended_at": T0 + timedelta(seconds=1),
				},
			),
			(
				assemble.AGENT_RUN,
				{
					"name": "R2",
					"span_id": "c" * 16,
					"parent_span_id": "a" * 16,
					"trace_id": "t",
					"agent": "SECRET",
					"start_time": T0 + timedelta(seconds=1),
				},
			),
		]
		out = assemble.build_contract(
			items,
			legacy=False,
			trace_id="t",
			gate=self._gate({"R1", "TC1"}),
			focus=(assemble.AGENT_RUN, "R1"),
		)
		self.assertEqual(
			set(out),
			{"schema_version", "trace_id", "legacy", "truncated", "total", "root_id", "focus_id", "spans"},
		)
		self.assertEqual(out["schema_version"], 1)
		self.assertEqual(out["root_id"], "a" * 16)
		self.assertEqual(out["focus_id"], "a" * 16)
		run = out["spans"][0]
		self.assertEqual(
			set(run),
			{
				"id",
				"kind",
				"parent_span_id",
				"name",
				"status",
				"started_at",
				"ended_at",
				"duration_ms",
				"ref",
				"attrs",
				"redacted",
			},
		)
		self.assertEqual(run["duration_ms"], 2000)
		redacted = next(s for s in out["spans"] if s["redacted"])
		self.assertEqual(
			redacted, {"id": "c" * 16, "kind": "agent_run", "parent_span_id": "a" * 16, "redacted": True}
		)
		self.assertNotIn("SECRET", json.dumps(out))

	def test_truncation_and_pagination(self):
		items = [
			(
				assemble.TOOL_CALL,
				{
					"name": f"T{i:03}",
					"span_id": f"{i:016x}",
					"started_at": T0 + timedelta(seconds=i),
					"tool": "t",
				},
			)
			for i in range(1, 8)
		]
		out = assemble.build_contract(
			items,
			legacy=False,
			trace_id="t",
			gate=self._gate({r["name"] for _, r in items}),
			cap=5,
			offset=1,
			limit=2,
		)
		self.assertTrue(out["truncated"])
		self.assertEqual(out["total"], 5)
		self.assertEqual([s["id"] for s in out["spans"]], [f"{2:016x}", f"{3:016x}"])

	def test_legacy_ids_are_opaque_and_linked(self):
		items = [
			(assemble.FLOW_RUN, {"name": "FR-1", "flow_id": "f", "started_at": T0}),
			(
				assemble.AGENT_RUN,
				{"name": "AR-1", "flow_run": "FR-1", "agent": "a", "start_time": T0 + timedelta(seconds=1)},
			),
			(
				assemble.TOOL_CALL,
				{"name": "TC-1", "agent_run": "AR-1", "tool": "x", "started_at": T0 + timedelta(seconds=2)},
			),
		]
		out = assemble.build_contract(
			items, legacy=True, trace_id=None, gate=self._gate({"FR-1", "AR-1", "TC-1"})
		)
		ids = [s["id"] for s in out["spans"]]
		self.assertTrue(all(i.startswith("legacy-") for i in ids))
		self.assertEqual([s["parent_span_id"] for s in out["spans"]], [None, ids[0], ids[1]])
		self.assertEqual(out["root_id"], ids[0])


def _make_user(email, roles):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": email.split("@")[0],
				"send_welcome_email": 0,
				"user_type": "Website User" if not roles else "System User",
			}
		).insert(ignore_permissions=True)
	user = frappe.get_doc("User", email)
	user.roles = []
	for role in roles:
		user.append("roles", {"role": role})
	user.save(ignore_permissions=True)


def _run(owner, trace_id=None, span_id=None, parent_span_id=None, **kw):
	doc = frappe.get_doc(
		{
			"doctype": "Agent Run",
			"status": "Success",
			"trace_id": trace_id,
			"span_id": span_id,
			"parent_span_id": parent_span_id,
			"start_time": T0,
			"end_time": T0 + timedelta(seconds=3),
			**kw,
		}
	)
	doc.flags.ignore_links = doc.flags.ignore_mandatory = doc.flags.ignore_validate = True
	doc.insert(ignore_permissions=True)
	frappe.db.set_value("Agent Run", doc.name, "owner", owner, update_modified=False)
	return doc.name


def _tool_call(run, trace_id=None, span_id=None, parent_span_id=None):
	doc = frappe.get_doc(
		{
			"doctype": "Agent Tool Call",
			"tool": "lookup",
			"agent_run": run,
			"trace_id": trace_id,
			"span_id": span_id,
			"parent_span_id": parent_span_id,
			"started_at": T0,
			"ended_at": T0 + timedelta(seconds=1),
			"tool_args": '{"secret": "ARGS-LEAK"}',
			"tool_result": '{"r": "RESULT-LEAK"}',
		}
	)
	doc.flags.ignore_links = doc.flags.ignore_mandatory = doc.flags.ignore_validate = True
	return doc.insert(ignore_permissions=True).name


def _span(run, trace_id, parent, attrs=None):
	frappe.get_doc(
		{
			"doctype": "Agent Trace Span",
			"trace_id": trace_id,
			"span_id": new_span_id(),
			"parent_span_id": parent,
			"kind": "llm_call",
			"span_name": "m",
			"status": "ok",
			"agent_run": run,
			"started_at": T0,
			"ended_at": T0,
			"attrs": json.dumps(attrs or {"model": "m"}),
		}
	).insert(ignore_permissions=True)


class TestTraceApi(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_make_user(USERS["owner"], ["Huf User"])
		_make_user(USERS["other"], ["Huf User"])
		_make_user(USERS["portal"], [])
		frappe.db.commit()

	def setUp(self):
		frappe.set_user("Administrator")
		self.trace = new_trace_id()
		self.root_span, self.child_span = new_span_id(), new_span_id()
		self.root = _run(USERS["owner"], self.trace, self.root_span)
		self.child = _run(USERS["other"], self.trace, self.child_span, self.root_span, parent_run=self.root)
		self.tc = _tool_call(self.root, self.trace, new_span_id(), self.root_span)
		_span(self.root, self.trace, self.root_span)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _spans_by_ref(self, out):
		return {
			s["ref"]["name"]: s
			for s in out["spans"]
			if not s["redacted"] and s["ref"]["doctype"] != "Agent Trace Span"
		}

	def test_admin_sees_everything_no_content(self):
		out = api.get_trace(self.root, "Agent Run")
		self.assertEqual(out["total"], 4)
		self.assertFalse(out["legacy"])
		self.assertFalse(any(s["redacted"] for s in out["spans"]))
		self.assertEqual(out["focus_id"], self.root_span)
		dumped = json.dumps(out)
		self.assertNotIn("ARGS-LEAK", dumped)
		self.assertNotIn("RESULT-LEAK", dumped)
		self.assertEqual(api.get_trace_by_id(self.trace)["total"], 4)

	def test_owner_sees_own_but_child_of_other_redacted(self):
		frappe.set_user(USERS["owner"])
		out = api.get_trace(self.root, "Agent Run")
		redacted = [s for s in out["spans"] if s["redacted"]]
		self.assertEqual([s["id"] for s in redacted], [self.child_span])
		self.assertEqual(set(redacted[0]), {"id", "kind", "parent_span_id", "redacted"})
		refs = self._spans_by_ref(out)
		self.assertIn(self.root, refs)
		self.assertIn(self.tc, refs)
		self.assertEqual(sum(1 for s in out["spans"] if s["kind"] == "llm_call" and not s["redacted"]), 1)

	def test_other_user_denied_root_but_sees_own_child(self):
		frappe.set_user(USERS["other"])
		with self.assertRaises(frappe.PermissionError):
			api.get_trace(self.root, "Agent Run")
		out = api.get_trace_by_id(self.trace)
		self.assertEqual(sum(1 for s in out["spans"] if not s["redacted"]), 1)
		self.assertEqual(out["total"], 4)

	def test_no_access_trace_denied(self):
		for user in (USERS["portal"], "Guest"):
			frappe.set_user(user)
			with self.assertRaises(frappe.PermissionError):
				api.get_trace_by_id(self.trace)
			with self.assertRaises(frappe.PermissionError):
				api.get_trace(self.root, "Agent Run")
			with self.assertRaises(frappe.PermissionError):
				api.list_traces()

	def test_validation(self):
		with self.assertRaises(frappe.ValidationError):
			api.get_trace_by_id("nope")
		with self.assertRaises(frappe.ValidationError):
			api.get_trace(self.root, "User")
		with self.assertRaises(frappe.DoesNotExistError):
			api.get_trace("missing-run", "Agent Run")
		with self.assertRaises(frappe.DoesNotExistError):
			api.get_trace_by_id(new_trace_id())

	def test_legacy_fallback(self):
		root = _run("Administrator")
		child = _run("Administrator", parent_run=root)
		tc = _tool_call(child)
		out = api.get_trace(child, "Agent Run")  # starting from the child walks up and down
		self.assertTrue(out["legacy"])
		refs = {s["ref"]["name"]: s for s in out["spans"]}
		self.assertEqual(set(refs), {root, child, tc})
		self.assertEqual(refs[child]["parent_span_id"], refs[root]["id"])
		self.assertEqual(refs[tc]["parent_span_id"], refs[child]["id"])
		self.assertEqual(out["focus_id"], refs[child]["id"])

	def test_truncation_flag(self):
		original = assemble.MAX_NODES
		try:
			assemble.MAX_NODES = 2
			out = api.get_trace_by_id(self.trace)
		finally:
			assemble.MAX_NODES = original
		self.assertTrue(out["truncated"])
		self.assertEqual(len(out["spans"]), 2)

	def test_list_traces_roots_only_with_permissions(self):
		# other tests leave newer runs behind; ask for the largest page so the fixture trace is on it
		out = api.list_traces(limit=api.MAX_LIST)
		mine = [t for t in out["traces"] if t["trace_id"] == self.trace]
		self.assertEqual([t["run_name"] for t in mine], [self.root])
		self.assertEqual(mine[0]["duration_ms"], 3000)
		frappe.set_user(USERS["other"])
		self.assertFalse([t for t in api.list_traces(limit=api.MAX_LIST)["traces"] if t["trace_id"] == self.trace])

	def test_query_count_not_per_row(self):
		for _ in range(30):
			_tool_call(self.root, self.trace, new_span_id(), self.root_span)
		frappe.set_user(USERS["owner"])
		frappe.db.sql("select 1")
		before = frappe.db.sql("show session status like 'Questions'")[0][1]
		api.get_trace_by_id(self.trace)
		after = frappe.db.sql("show session status like 'Questions'")[0][1]
		self.assertLess(int(after) - int(before), 80)
