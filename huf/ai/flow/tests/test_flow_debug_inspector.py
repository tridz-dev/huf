"""Test-run debugger (T05-PR10): snapshots, redaction, breakpoints, rewind, permissions. Needs a live site."""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow import engine
from huf.ai.flow.debug import breakpoints, inspector, runtime
from huf.ai.flow.debug import api as debug_api
from huf.testing.factories import make_user


def _make_flow():
	flow = frappe.get_doc(
		{
			"doctype": "Flow Definition",
			"flow_id": f"_test-debug-{frappe.generate_hash(length=8)}",
			"flow_name": "Debug Flow",
			"status": "Draft",
			"definition_json": json.dumps({"nodes": [{"id": "n1", "type": "output", "config": {}}]}),
		}
	)
	flow.flags.ignore_validate = True
	flow.insert(ignore_permissions=True)
	return flow


def _make_run(flow, run_mode="Test", status="Success", owner=None):
	run = frappe.get_doc(
		{
			"doctype": "Agent Flow Run",
			"flow_definition": flow.name,
			"flow_id": flow.name,
			"status": status,
			"run_mode": run_mode,
			"current_node_id": "n1",
			"context_json": "{}",
		}
	)
	run.insert(ignore_permissions=True)
	if owner:
		run.db_set("owner", owner)
	return run


class TestFlowDebugInspector(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.flow = _make_flow()
		self.run = _make_run(self.flow)
		self.ctx = json.dumps(
			{"input": {"name": "a", "api_key": "sk-123", "nested": {"password": "pw"}}, "__node_outputs__": {"n0": {"x": 1}}}
		)

	def tearDown(self):
		frappe.set_user("Administrator")
		inspector.clear(self.run.name)
		frappe.delete_doc("Agent Flow Run", self.run.name, ignore_permissions=True, force=True)
		frappe.delete_doc("Flow Definition", self.flow.name, ignore_permissions=True, force=True)
		frappe.db.commit()

	def test_record_and_view_redacts_secrets(self):
		self.assertEqual(inspector.record_step(self.run, "n1", self.ctx), 1)
		shown = inspector.view(self.run.name, "n1")["variables"]
		dumped = json.dumps(shown)
		self.assertNotIn("sk-123", dumped)
		self.assertNotIn('"pw"', dumped)
		self.assertEqual(shown["steps"]["n0"]["x"], 1)

	def test_real_run_is_never_recorded(self):
		real = _make_run(self.flow, run_mode="Real")
		try:
			self.assertIsNone(inspector.record_step(real, "n1", self.ctx))
			self.assertEqual(inspector.list_steps(real.name), [])
		finally:
			frappe.delete_doc("Agent Flow Run", real.name, ignore_permissions=True, force=True)

	def test_oversized_snapshot_is_marker_only(self):
		big = json.dumps({"input": "x" * (inspector.MAX_RAW_BYTES + 1)})
		inspector.record_step(self.run, "n1", big)
		self.assertTrue(inspector.list_steps(self.run.name)[0]["truncated"])
		self.assertIsNone(inspector.raw_context(self.run.name, "n1"))

	def test_view_is_size_bounded(self):
		inspector.record_step(self.run, "n1", json.dumps({"input": "y" * 100_000, "small": 1}))
		view = inspector.view(self.run.name, "n1")
		self.assertTrue(view["cut"])
		self.assertEqual(view["variables"]["small"], 1)

	def test_step_count_is_bounded(self):
		for i in range(inspector.MAX_STEPS + 5):
			inspector.record_step(self.run, f"s{i}", "{}")
		self.assertEqual(len(inspector.list_steps(self.run.name)), inspector.MAX_STEPS)

	def test_missing_snapshot_raises(self):
		with self.assertRaises(frappe.DoesNotExistError):
			inspector.view(self.run.name, "nope")

	def test_feature_flag_off(self):
		frappe.conf.huf_flow_debug_enabled = 0
		try:
			self.assertIsNone(inspector.record_step(self.run, "n1", self.ctx))
			with self.assertRaises(frappe.PermissionError):
				debug_api.get_debug_steps(self.run.name)
		finally:
			del frappe.conf["huf_flow_debug_enabled"]

	def test_breakpoints_per_user_and_toggle(self):
		self.assertEqual(breakpoints.set_one(self.flow.name, "n1", True, user="a@x.com"), ["n1"])
		self.assertEqual(breakpoints.get(self.flow.name, "b@x.com"), [])
		self.assertEqual(breakpoints.set_one(self.flow.name, "n1", False, user="a@x.com"), [])

	def test_breakpoint_parks_and_continue_runs_step(self):
		breakpoints.set_one(self.flow.name, "n1", True, user=self.run.owner)
		run = _make_run(self.flow, status="Running")
		try:
			from huf.ai.flow.runs import park

			outcome = runtime.before_step(run, {"id": "n1"}, self.ctx, lambda: None)
			self.assertTrue(outcome.is_paused)
			self.assertEqual(run.status, park.WAIT_STATUS)
			self.assertTrue(debug_api._stopped_at_breakpoint(run.name))
			self.assertTrue(runtime.continue_run(run.name) is not None)
		finally:
			breakpoints.set_one(self.flow.name, "n1", False, user=self.run.owner)
			frappe.delete_doc("Agent Flow Run", run.name, ignore_permissions=True, force=True)

	def test_rewind_resets_cursor_and_context(self):
		inspector.record_step(self.run, "n1", self.ctx)
		with patch("frappe.enqueue") as enqueue:  # no worker in a test
			runtime.rewind(self.run.name, "n1")
		enqueue.assert_called_once()
		row = frappe.db.get_value("Agent Flow Run", self.run.name, ["status", "current_node_id", "context_json"], as_dict=True)
		self.assertEqual(row.status, "Running")
		self.assertEqual(json.loads(row.context_json)["input"]["name"], "a")

	def test_rewind_refuses_running_run_and_missing_snapshot(self):
		with self.assertRaises(frappe.ValidationError):
			runtime.rewind(self.run.name, "n1")
		inspector.record_step(self.run, "n1", self.ctx)
		self.run.db_set("status", "Running")
		with self.assertRaises(frappe.ValidationError):
			runtime.rewind(self.run.name, "n1")

	def test_api_requires_ownership_and_test_mode(self):
		inspector.record_step(self.run, "n1", self.ctx)
		self.assertEqual(len(debug_api.get_debug_steps(self.run.name)), 1)
		other = make_user(roles=["Huf Manager"]) if "roles" in make_user.__code__.co_varnames else make_user()
		frappe.set_user(other if isinstance(other, str) else other.name)
		with self.assertRaises(frappe.PermissionError):
			debug_api.get_debug_snapshot(self.run.name, "n1")
		frappe.set_user("Administrator")
		real = _make_run(self.flow, run_mode="Real")
		try:
			with self.assertRaises(frappe.PermissionError):
				debug_api.get_debug_steps(real.name)
		finally:
			frappe.delete_doc("Agent Flow Run", real.name, ignore_permissions=True, force=True)

	def test_engine_hook_noop_for_real_run(self):
		real = _make_run(self.flow, run_mode="Real", status="Running")
		try:
			self.assertIsNone(engine._debug_before_step(real, {"id": "n1"}, None))
			self.assertEqual(inspector.list_steps(real.name), [])
		finally:
			frappe.delete_doc("Agent Flow Run", real.name, ignore_permissions=True, force=True)


class TestDebugOverrides(IntegrationTestCase):
	GRAPH = {"nodes": [{"id": "n1", "type": "output"}, {"id": "n2", "type": "output"}]}

	def test_valid_overrides_are_cleaned(self):
		from huf.ai.flow.debug import overrides

		clean = overrides.validate(
			json.dumps({"input": {"a": 1, "_huf_x": 2}, "vars": {"v": 1}, "steps": {"n1": {"out": 1}}}), self.GRAPH
		)
		self.assertEqual(clean["input"], {"a": 1})
		self.assertEqual(clean["steps"], {"n1": {"out": 1}})

	def test_rejections(self):
		from huf.ai.flow.debug import overrides

		for bad in (
			{"input": {"a": "[redacted]"}},
			{"vars": {"__node_outputs__": {}}},
			{"steps": {"nope": {}}},
			{"bogus": {}},
			{"input": {"blob": "x" * (65 * 1024)}},
			"{not json",
			[],
		):
			with self.assertRaises(frappe.ValidationError, msg=str(bad)[:40]):
				overrides.validate(bad, self.GRAPH)

	def test_apply_pins_steps_and_does_not_mutate(self):
		from huf.ai.flow.debug import overrides

		ctx = {"input": {"a": 0}, "vars": {"k": 1}, "__node_outputs__": {"n1": {"x": 1}}, "_huf_steps": {"open": {}}}
		out = overrides.apply(ctx, {"vars": {"k": 2}, "steps": {"n1": {"x": 9}}})
		self.assertEqual(out["vars"], {"k": 2})
		self.assertEqual(out["__node_outputs__"]["n1"], {"x": 9})
		self.assertNotIn("_huf_steps", out)
		self.assertEqual(ctx["vars"], {"k": 1})

	def test_fork_refuses_live_and_real_runs(self):
		from huf.ai.flow.debug import overrides

		flow = _make_flow()
		try:
			live = _make_run(flow, status="Running")
			real = _make_run(flow, run_mode="Real")
			for run in (live, real):
				with self.assertRaises(frappe.ValidationError):
					overrides.fork(run.name, "n1", {"vars": {"a": 1}})
			self.assertEqual(frappe.db.get_value("Agent Flow Run", live.name, "status"), "Running")
		finally:
			frappe.db.rollback()

	def test_type_validation(self):
		from huf.ai.flow.debug import overrides

		for bad in ({"vars": []}, {"input": "x"}, {"steps": 3}, {"vars": {"_huf_steps": 1}}, {"vars": {"error": 1}}):
			with self.assertRaises(frappe.ValidationError, msg=str(bad)):
				overrides.validate(bad, self.GRAPH)
		self.assertEqual(overrides.validate(None, self.GRAPH), {})

	def test_api_refuses_outside_a_debug_run(self):
		flow = _make_flow()
		try:
			real = _make_run(flow, run_mode="Real")
			with self.assertRaises(frappe.PermissionError):
				debug_api.fork_run_with_overrides(real.name, "n1", {"vars": {"a": 1}})
			test_run = _make_run(flow)
			with patch.object(debug_api, "enabled", return_value=False):
				with self.assertRaises(frappe.PermissionError):
					debug_api.fork_run_with_overrides(test_run.name, "n1", {"vars": {"a": 1}})
			other = make_user()
			frappe.set_user(other if isinstance(other, str) else other.name)
			with self.assertRaises(frappe.PermissionError):
				debug_api.fork_run_with_overrides(test_run.name, "n1", {"vars": {"a": 1}})
		finally:
			frappe.set_user("Administrator")
			frappe.db.rollback()

	def test_apply_and_fork_leave_source_unchanged(self):
		from huf.ai.flow.debug import overrides

		flow = _make_flow()
		# Forking starts a real test run, so the flow must be published and complete enough to run.
		runnable = {
			"schema_version": "1.0.0",
			"profile": "flow",
			"fingerprint": "0" * 64,
			"entry": "start",
			"nodes": [
				{
					"id": "start",
					"type": "trigger.webhook",
					"config": {"method": "POST", "secret": "test-webhook-secret-0123456789abcdef"},
					"next": "n1",
				},
				{"id": "n1", "type": "output", "config": {"value": {"$from": "start"}}},
			],
			"contract": {
				"input_schema": {"type": "object"},
				"output_schema": {"type": "object"},
				"applies_when": [],
				"permission_envelope": {"read": [], "write": [], "http": "none", "code": "none"},
				"limits": {
					"max_nodes": 20,
					"max_rows": 1000,
					"max_output_bytes": 100_000,
					"max_parallel_calls": 1,
					"max_foreach_iterations": 1,
					"max_external_calls": 5,
					"max_writes": 0,
					"max_wall_time_ms": 5000,
					"fail_closed": True,
				},
			},
		}
		flow.db_set({"status": "Active", "definition_json": json.dumps(runnable)})
		try:
			src = _make_run(flow)
			inspector.record_step(src, "n1", json.dumps({"vars": {"k": 1}}))
			before = frappe.db.get_value("Agent Flow Run", src.name, ["context_json", "status", "current_node_id"])
			with patch("frappe.enqueue"):
				out = overrides.fork(src.name, "n1", {"vars": {"k": 2}})
			self.assertNotEqual(out["flow_run_id"], src.name)
			self.assertEqual(frappe.db.get_value("Agent Flow Run", src.name, ["context_json", "status", "current_node_id"]), before)
			forked = frappe.db.get_value("Agent Flow Run", out["flow_run_id"], ["run_mode", "context_json"], as_dict=True)
			self.assertEqual(forked.run_mode, "Test")
			self.assertEqual(json.loads(forked.context_json)["vars"], {"k": 2})
		finally:
			frappe.db.rollback()
