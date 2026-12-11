# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""Bench tests for the capability-gateway security review fixes (F1 to F5).

bench --site <site> run-tests --app huf --module huf.ai.external.tests.test_gateway_review_fixes
"""

import json
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai import tool_confirmation as tc
from huf.ai.external import dispatch, limits, targets
from huf.ai.external import invoke as inv
from huf.ai.external.capabilities import CapabilityError
from huf.ai.external.tests.test_capability_gateway import (
	KEY_ID,
	OTHER,
	USER,
	FakeRunner,
	_ctx,
	_user,
)
from huf.api.v1.endpoints import approvals as v1_approvals
from huf.huf.doctype.mcp_published_capability.test_mcp_published_capability import _flow

DT = "MCP Published Capability"
PREFIX = "t07fix-"
KEY2 = "t07fix-key2"


class NestedRunner(FakeRunner):
	def __call__(self, doc, args, context):
		self.calls.append(dict(args))
		return {
			"run_id": "FR-N",
			"status": "Completed",
			"detail": {"kept": 1, "dropped": "internal"},
			"rows": [{"id": 1, "secret_col": "x"}],
		}


class TestGatewayReviewFixes(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.flow = _flow()
		_user(USER, ["Huf User"])
		_user(OTHER, ["Huf User"])

	def setUp(self):
		frappe.set_user("Administrator")
		self.flag = patch.dict(frappe.conf, {"huf_mcp_published_capabilities": 1})
		self.flag.start()
		self.runner = FakeRunner()
		self.exec_patch = patch.dict(targets.EXECUTORS, {"Flow": self.runner})
		self.exec_patch.start()
		frappe.cache.delete_keys("huf:mcp-cap:")

	def tearDown(self):
		self.flag.stop()
		self.exec_patch.stop()
		frappe.set_user("Administrator")
		frappe.db.delete(DT, {"capability_key": ("like", f"{PREFIX}%")})
		frappe.db.delete(tc.DOCTYPE, {"tool": ("like", f"{inv.APPROVAL_TOOL_PREFIX}{PREFIX}%")})
		frappe.db.commit()

	def _cap(self, key="cap", **kw):
		d = {
			"doctype": DT,
			"capability_key": PREFIX + key,
			"title": "Refund " + key,
			"target_type": "Flow",
			"target_name": self.flow,
			"enabled": 1,
			"visibility": "Site",
			"clients": [
				{"client_type": "Huf API Key", "client_ref": KEY_ID},
				{"client_type": "Huf API Key", "client_ref": KEY2},
			],
			"input_schema": json.dumps({"type": "object"}),
		}
		d.update(kw)
		return frappe.get_doc(d).insert()

	def _as(self, user, fn, *a, **kw):
		frappe.set_user(user)
		try:
			return fn(*a, **kw)
		finally:
			frappe.set_user("Administrator")

	def _invoke(self, key, args, ctx=None, **kw):
		return self._as(USER, inv.invoke, ctx or _ctx(USER), PREFIX + key, args, **kw)

	def _err(self, key, args, ctx=None, **kw) -> CapabilityError:
		with self.assertRaises(CapabilityError) as cm:
			self._invoke(key, args, ctx, **kw)
		return cm.exception

	def _park(self, args, key="appr", ctx=None):
		self._cap(key, requires_approval="Always")
		out = self._invoke(key, args, ctx)
		self.assertEqual(out["status"], "approval_required")
		return out["approval_id"]

	# ------------------------------------------------------------ F1
	def test_f1_card_shows_redacted_arguments_to_the_approver(self):
		args = {"order": "SO-1", "amount": 999999, "api_token": "sk-very-secret-value", "note": "x" * 500}
		with patch.object(frappe, "publish_realtime") as rt:
			approval = self._park(args)
		row = frappe.get_doc(tc.DOCTYPE, approval)
		summary = json.loads(row.summary)
		self.assertIn("order: SO-1", summary["arguments"])
		self.assertIn("amount: 999999", summary["arguments"])
		self.assertIn("api_token: [redacted]", summary["arguments"])
		self.assertTrue(summary["arguments_truncated"])
		self.assertIn("Refund appr", summary["action"])
		self.assertNotIn("sk-very-secret-value", row.summary)
		self.assertIn("amount: 999999", summary["sample"])
		# the requesting user sees it in get_pending and in the v1 list
		pending = self._as(USER, tc.get_pending)["confirmations"]
		card = next(c for c in pending if c["id"] == approval)
		self.assertIn("amount: 999999", card["summary"]["arguments"])
		items = self._as(USER, v1_approvals._list_confirmation_items, _ctx(USER), 50)
		item = next(i for i in items if i["id"] == approval)
		self.assertIn("amount: 999999", item["summary"]["arguments"])
		self.assertIn("amount: 999999", item["summary"]["details"])
		# another user lists nothing of it
		other = self._as(OTHER, v1_approvals._list_confirmation_items, _ctx(OTHER), 50)
		self.assertFalse([i for i in other if i["id"] == approval])
		other_pending = self._as(OTHER, tc.get_pending)["confirmations"]
		self.assertFalse([c for c in other_pending if c["id"] == approval])
		# realtime ping to the owner's room even without a conversation
		calls = [c for c in rt.call_args_list if c.kwargs.get("event") == "huf:approval-requested"]
		self.assertEqual(len(calls), 1)
		self.assertEqual(calls[0].kwargs["user"], USER)

	def test_f1_nested_arguments_depth_limited(self):
		approval = self._park({"a": {"b": {"c": {"d": {"e": 1}}}}})
		lines = json.loads(frappe.db.get_value(tc.DOCTYPE, approval, "summary"))["arguments"]
		self.assertTrue(any(line.startswith("a.b.c.d: [nested object") for line in lines), lines)

	# ------------------------------------------------------------ F2
	def test_f2_approval_bound_to_requesting_credential(self):
		approval = self._park({"order": "SO-1"})
		self._as(USER, tc.decide, approval, True)
		err = self._err("appr", {"order": "SO-1"}, ctx=_ctx(USER, key=KEY2), approval_id=approval)
		self.assertEqual(err.code, "approval_args_mismatch")
		self.assertEqual(self.runner.calls, [])
		out = self._invoke("appr", {"order": "SO-1"}, approval_id=approval)
		self.assertEqual(out["status"], "completed")

	def test_f2_bound_args_include_target_and_client(self):
		doc = self._cap()
		bound = inv._bound_args(doc, {"x": 1}, _ctx(USER))
		self.assertEqual(bound["target"], ["Flow", self.flow])
		self.assertEqual(bound["client"], ["Huf API Key", KEY_ID])
		self.assertEqual(bound["credential"], KEY_ID)
		self.assertNotEqual(
			tc.args_hash(bound), tc.args_hash(inv._bound_args(doc, {"x": 1}, _ctx(USER, key=KEY2)))
		)

	def test_f2_repointed_capability_invalidates_pending_approval(self):
		approval = self._park({"order": "SO-1"})
		row = frappe.get_doc(tc.DOCTYPE, approval)
		bound = json.loads(row.raw_args)
		bound["target"] = ["Flow", "some-earlier-target"]
		frappe.db.set_value(
			tc.DOCTYPE, approval, {"raw_args": json.dumps(bound), "args_hash": tc.args_hash(bound)}
		)
		with self.assertRaises(tc.RoleDenied):
			self._as(USER, tc.decide, approval, True)

	# ------------------------------------------------------------ F3
	def test_f3_nested_output_filtered_by_schema(self):
		self.exec_patch.stop()
		self.exec_patch = patch.dict(targets.EXECUTORS, {"Flow": NestedRunner()})
		self.exec_patch.start()
		schema = {
			"type": "object",
			"properties": {
				"run_id": {"type": "string"},
				"detail": {"type": "object", "properties": {"kept": {"type": "integer"}}},
				"rows": {
					"type": "array",
					"items": {"type": "object", "properties": {"id": {"type": "integer"}}},
				},
			},
		}
		self._cap(output_schema=json.dumps(schema))
		out = self._invoke("cap", {})["result"]
		self.assertEqual(out, {"run_id": "FR-N", "detail": {"kept": 1}, "rows": [{"id": 1}]})

	def test_f3_procedure_error_text_never_reaches_client(self):
		doc = frappe._dict(target_name="P-1", target_type="Procedure")
		outcome = frappe._dict(
			status="Failed", output=None, error="tool.call 'x' raised: secret table tabFoo"
		)
		run = MagicMock()
		run.name = "APR-T1"
		with (
			patch.object(targets.frappe.db, "get_value", return_value="Active"),
			patch.object(targets.frappe, "get_doc", return_value=MagicMock(insert=lambda: run)),
			patch("huf.ai.graph.procedure_runtime.run_agent_procedure_run", return_value=outcome),
		):
			result = targets._run_procedure(doc, {}, _ctx(USER))
		self.assertEqual(result["error"]["code"], "procedure_failed")
		self.assertNotIn("tabFoo", json.dumps(result))
		self.assertIn("APR-T1", result["error"]["message"])

	# ------------------------------------------------------------ F4
	def test_f4_refused_calls_and_discover_are_counted_before_load(self):
		msg = {"name": "huf_invoke", "arguments": {"capability": PREFIX + "missing"}}
		with patch.object(limits, "CALLS_PER_MINUTE", 3), patch.object(inv, "load_for_caller") as load:
			load.side_effect = CapabilityError("not_found", "nope")
			for _ in range(3):
				res = self._as(USER, dispatch.call_tool, _ctx(USER), msg)
				self.assertEqual(res["structuredContent"]["error"]["code"], "not_found")
			res = self._as(USER, dispatch.call_tool, _ctx(USER), msg)
			self.assertEqual(res["structuredContent"]["error"]["code"], "rate_limited")
			self.assertEqual(load.call_count, 3)
			disc = self._as(USER, dispatch.call_tool, _ctx(USER), {"name": "huf_discover", "arguments": {}})
			self.assertEqual(disc["structuredContent"]["error"]["code"], "rate_limited")

	def test_f4_per_credential_limit(self):
		with patch.object(limits, "CREDENTIAL_CALLS_PER_MINUTE", 2):
			limits.count_call(_ctx(USER))
			limits.count_call(_ctx(OTHER))  # same key id, different user
			with self.assertRaises(CapabilityError) as cm:
				limits.count_call(_ctx(USER))
		self.assertEqual(cm.exception.code, "rate_limited")

	def test_f4_active_agent_run_limit(self):
		with (
			patch.dict(frappe.conf, {"huf_mcp_max_active_agent_runs_per_user": 2}),
			patch.object(limits.frappe, "get_all", side_effect=lambda *a, **k: ["R1", "R2"]),
		):
			limits.track_agent_run(USER, "R1")
			limits.track_agent_run(USER, "R2")
			with self.assertRaises(CapabilityError) as cm:
				limits.reserve_agent_run(USER)
			self.assertEqual(cm.exception.code, "too_many_active_runs")
		with patch.object(limits.frappe, "get_all", side_effect=lambda *a, **k: ["R2"]):
			limits.reserve_agent_run(USER)  # R1 finished: a slot is free

	def test_f4_discover_only_loads_rows_listing_the_client(self):
		self._cap("mine")
		self._cap("theirs", clients=[{"client_type": "Huf API Key", "client_ref": "t07fix-elsewhere"}])
		with patch.object(frappe, "get_doc", wraps=frappe.get_doc) as get_doc:
			items = self._as(USER, dispatch._tool_discover, _ctx(USER), {})["capabilities"]
		names = {i["name"] for i in items}
		self.assertIn(PREFIX + "mine", names)
		self.assertNotIn(PREFIX + "theirs", names)
		loaded = [c.args[1] for c in get_doc.call_args_list if c.args and c.args[0] == DT]
		self.assertNotIn(PREFIX + "theirs", [frappe.db.get_value(DT, n, "capability_key") for n in loaded])

	# ------------------------------------------------------------ F5
	def test_f5_deep_arguments_rejected_before_validation(self):
		self._cap()
		deep = {}
		node = deep
		for _ in range(40):
			node["n"] = {}
			node = node["n"]
		self.assertEqual(self._err("cap", deep).code, "invalid_arguments")
