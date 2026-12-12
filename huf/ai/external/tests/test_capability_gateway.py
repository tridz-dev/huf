# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""Bench tests for discover/invoke of published capabilities over MCP (T07-PR11).

bench --site <site> run-tests --app huf --module huf.ai.external.tests.test_capability_gateway
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from huf.ai import tool_confirmation as tc
from huf.ai.external import audit, dispatch, targets
from huf.ai.external import invoke as inv
from huf.ai.external.capabilities import CapabilityError
from huf.ai.tool_confirmation import mcp_capability
from huf.api.v1.context import AuthMode, RequestContext
from huf.huf.doctype.mcp_published_capability.test_mcp_published_capability import _flow

DT = "MCP Published Capability"
PREFIX = "t07pr11-"
KEY_ID = "t07pr11-key"
USER = "t07pr11-user@example.com"
OUTSIDER = "t07pr11-outsider@example.com"
OTHER = "t07pr11-other@example.com"


def _user(email, roles):
	if not frappe.db.exists("User", email):
		doc = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "t07", "send_welcome_email": 0}
		)
		for role in roles:
			doc.append("roles", {"role": role})
		doc.insert(ignore_permissions=True)
	return email


def _ctx(user=USER, key=KEY_ID, scopes=None, mode=AuthMode.API_KEY):
	return RequestContext(user=user, auth_mode=mode, credential_id=key, credential_scopes=scopes)


class FakeRunner:
	def __init__(self):
		self.calls = []

	def __call__(self, doc, args, context):
		self.calls.append(dict(args))
		return {"run_id": "FR-T", "status": "Completed", "internal_secret": "do-not-leak"}


class TestCapabilityGateway(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.flow = _flow()
		_user(USER, ["Huf User"])
		_user(OUTSIDER, [])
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
			"title": "Lookup " + key,
			"target_type": "Flow",
			"target_name": self.flow,
			"enabled": 1,
			"visibility": "Site",
			"clients": [{"client_type": "Huf API Key", "client_ref": KEY_ID}],
			"output_schema": json.dumps(
				{"type": "object", "properties": {"run_id": {"type": "string"}, "status": {"type": "string"}}}
			),
		}
		d.update(kw)
		return frappe.get_doc(d).insert()

	def _as(self, user, fn, *a, **kw):
		frappe.set_user(user)
		try:
			return fn(*a, **kw)
		finally:
			frappe.set_user("Administrator")

	def _invoke(self, key, args, ctx=None, user=USER, **kw):
		return self._as(user, inv.invoke, ctx or _ctx(user), PREFIX + key, args, **kw)

	def _err(self, key, args, ctx=None, user=USER, **kw) -> CapabilityError:
		with self.assertRaises(CapabilityError) as cm:
			self._invoke(key, args, ctx, user, **kw)
		return cm.exception

	# ------------------------------------------------------------ discover
	def test_discover_filters_by_client_role_and_enabled(self):
		self._cap("open")
		self._cap("roleonly", visibility="Role", allowed_roles=[{"role": "Huf Manager"}])
		self._cap("otherclient", clients=[{"client_type": "Huf API Key", "client_ref": "someone-else"}])
		self._cap("off", enabled=0)
		names = {c["name"] for c in self._as(USER, dispatch._tool_discover, _ctx(), {})["capabilities"]}
		self.assertIn(PREFIX + "open", names)
		for hidden in ("roleonly", "otherclient", "off"):
			self.assertNotIn(PREFIX + hidden, names)
		item = next(
			c
			for c in self._as(USER, dispatch._tool_discover, _ctx(), {})["capabilities"]
			if c["name"] == PREFIX + "open"
		)
		self.assertEqual(item["inputSchema"]["required"], ["email"])
		self.assertNotIn("clients", item)
		# a different key of the same user sees nothing
		other = self._as(USER, dispatch._tool_discover, _ctx(key="another-key"), {})["capabilities"]
		self.assertFalse([c for c in other if c["name"].startswith(PREFIX)])

	def test_feature_flag_off_refuses(self):
		self._cap()
		self.flag.stop()
		with patch.dict(frappe.conf, {"huf_mcp_published_capabilities": 0}):
			self.assertEqual(self._err("cap", {"email": "a@b.c"}).code, "disabled")
		self.flag.start()

	# ------------------------------------------------------------ gates
	def test_unpublished_and_disabled_capability(self):
		self.assertEqual(self._err("nope", {"email": "a@b.c"}).code, "not_found")
		self._cap("off", enabled=0)
		self.assertEqual(self._err("off", {"email": "a@b.c"}).code, "not_found")
		self.assertEqual(self.runner.calls, [])

	def test_schema_drift_fails_closed(self):
		doc = self._cap()
		frappe.db.set_value(DT, doc.name, "schema_version", "0000000000000000")
		err = self._err("cap", {"email": "a@b.c"})
		self.assertEqual((err.code, err.reason), ("not_found", "schema_drift"))

	def test_schema_validation_failure(self):
		self._cap()
		self.assertEqual(self._err("cap", {"email": 5}).code, "invalid_arguments")
		self.assertEqual(self._err("cap", {}).code, "invalid_arguments")
		self.assertEqual(self.runner.calls, [])

	def test_user_without_target_permission_is_denied(self):
		self._cap()
		with patch.object(inv.audit, "emit", wraps=audit.emit) as emit:
			err = self._err("cap", {"email": "a@b.c"}, ctx=_ctx(OUTSIDER), user=OUTSIDER)
		self.assertEqual((err.code, err.reason), ("not_found", "target_permission_denied"))
		self.assertEqual(emit.call_args.args[0], "deny")
		self.assertEqual(self.runner.calls, [])

	def test_missing_credential_scope_is_denied(self):
		self._cap()
		err = self._err("cap", {"email": "a@b.c"}, ctx=_ctx(scopes=["mcp:read"]))
		self.assertEqual(err.code, "scope_missing")
		ok = self._invoke("cap", {"email": "a@b.c"}, ctx=_ctx(scopes=["mcp:read", "flows:run"]))
		self.assertEqual(ok["status"], "completed")

	def test_injected_identity_args_are_stripped(self):
		self._cap()
		out = self._invoke(
			"cap",
			{
				"email": "a@b.c",
				"user": "Administrator",
				"ignore_permissions": True,
				"agent_run_id": "X",
				"_x": 1,
			},
		)
		self.assertEqual(self.runner.calls, [{"email": "a@b.c"}])
		self.assertEqual(out["stripped_arguments"], ["_x", "agent_run_id", "ignore_permissions", "user"])

	def test_output_is_shaped_by_output_schema(self):
		self._cap()
		out = self._invoke("cap", {"email": "a@b.c"})
		self.assertEqual(out["result"], {"run_id": "FR-T", "status": "Completed"})
		self.assertNotIn("do-not-leak", json.dumps(out))

	def test_rate_limit_per_hour(self):
		self._cap(max_calls_per_hour=2)
		self._invoke("cap", {"email": "a@b.c"})
		self._invoke("cap", {"email": "a@b.c"})
		self.assertEqual(self._err("cap", {"email": "a@b.c"}).code, "rate_limited")

	def test_oversized_arguments_rejected(self):
		self._cap()
		self.assertEqual(self._err("cap", {"email": "x" * (70 * 1024)}).code, "arguments_too_large")

	# ------------------------------------------------------------ idempotency
	def test_replay_with_same_idempotency_key(self):
		self._cap()
		first = self._invoke("cap", {"email": "a@b.c"}, idempotency_key="k1")
		second = self._invoke("cap", {"email": "a@b.c"}, idempotency_key="k1")
		self.assertEqual(len(self.runner.calls), 1)
		self.assertTrue(second["idempotent_replay"])
		self.assertEqual(first["result"], second["result"])
		self.assertEqual(
			self._err("cap", {"email": "z@b.c"}, idempotency_key="k1").code, "idempotency_conflict"
		)

	# ------------------------------------------------------------ approvals
	def _park(self, key="appr", args=None):
		self._cap(key, requires_approval="Always")
		out = self._invoke(key, args or {"email": "a@b.c"})
		self.assertEqual(out["status"], "approval_required")
		self.assertEqual(self.runner.calls, [])
		return out["approval_id"]

	def test_approval_park_approve_execute_single_use(self):
		with patch.object(inv.audit, "emit", wraps=audit.emit) as emit:
			approval = self._park()
			self.assertEqual(
				self._err("appr", {"email": "a@b.c"}, approval_id=approval).code, "approval_pending"
			)
			self._as(USER, tc.decide, approval, True)
			out = self._invoke("appr", {"email": "a@b.c"}, approval_id=approval)
		self.assertEqual(out["status"], "completed")
		self.assertEqual(self.runner.calls, [{"email": "a@b.c"}])
		self.assertEqual(frappe.db.get_value(tc.DOCTYPE, approval, "state"), "executed")
		self.assertFalse(frappe.db.get_value(tc.DOCTYPE, approval, "raw_args"))
		events = [c.args[0] for c in emit.call_args_list]
		for event in ("approval_requested", "approval_rejected", "invoke", "executed"):
			self.assertIn(event, events)
		self.assertEqual(
			self._err("appr", {"email": "a@b.c"}, approval_id=approval).code, "approval_not_usable"
		)
		self.assertEqual(len(self.runner.calls), 1)

	def test_wrong_args_rejected_for_approval(self):
		approval = self._park()
		self._as(USER, tc.decide, approval, True)
		self.assertEqual(
			self._err("appr", {"email": "other@b.c"}, approval_id=approval).code, "approval_args_mismatch"
		)
		self.assertEqual(self.runner.calls, [])

	def test_other_user_cannot_use_or_decide_approval(self):
		approval = self._park()
		with self.assertRaises(tc.Forbidden):
			self._as(OTHER, tc.decide, approval, True)
		self._as(USER, tc.decide, approval, True)
		err = self._err("appr", {"email": "a@b.c"}, ctx=_ctx(OTHER), user=OTHER, approval_id=approval)
		self.assertEqual(err.code, "approval_not_found")

	def test_expired_approval(self):
		approval = self._park()
		frappe.db.set_value(tc.DOCTYPE, approval, "expires_at", add_to_date(now_datetime(), minutes=-1))
		self.assertEqual(self._err("appr", {"email": "a@b.c"}, approval_id=approval).code, "approval_expired")
		with self.assertRaises(tc.Expired):
			self._as(USER, tc.decide, approval, True)
		# approved but not used within the window
		approval2 = self._park("appr2")
		self._as(USER, tc.decide, approval2, True)
		frappe.db.set_value(tc.DOCTYPE, approval2, "decided_at", add_to_date(now_datetime(), minutes=-31))
		self.assertEqual(
			self._err("appr2", {"email": "a@b.c"}, approval_id=approval2).code, "approval_expired"
		)
		self.assertEqual(self.runner.calls, [])

	def test_denied_approval_cannot_execute(self):
		approval = self._park()
		self._as(USER, tc.decide, approval, False)
		self.assertEqual(
			self._err("appr", {"email": "a@b.c"}, approval_id=approval).code, "approval_not_usable"
		)

	def test_idempotent_park_returns_same_approval(self):
		self._cap("appr", requires_approval="Always")
		a = self._invoke("appr", {"email": "a@b.c"}, idempotency_key="p1")
		b = self._invoke("appr", {"email": "a@b.c"}, idempotency_key="p1")
		self.assertEqual(a["approval_id"], b["approval_id"])
		self.assertEqual(frappe.db.count(tc.DOCTYPE, {"tool": inv.approval_tool_name(PREFIX + "appr")}), 1)

	def test_approval_refused_when_capability_disabled_before_decision(self):
		approval = self._park()
		frappe.db.set_value(DT, PREFIX + "appr", "enabled", 0)
		with self.assertRaises(tc.RoleDenied):
			self._as(USER, tc.decide, approval, True)

	def test_no_mcp_tool_can_approve(self):
		self.assertEqual(set(dispatch.TOOLS), {"huf_discover", "huf_invoke"})
		approval = self._park()

		headers = {"X-Huf-Api-Key": "anything"}

		class _Req:
			pass

		with (
			patch.object(frappe, "request", _Req(), create=True),
			patch.object(frappe, "get_request_header", lambda k, d=None: headers.get(k, d)),
		):
			with self.assertRaises(tc.Forbidden):
				self._as(USER, tc.decide, approval, True)
		self.assertEqual(frappe.db.get_value(tc.DOCTYPE, approval, "state"), "pending")
		# calling invoke with the pending id never executes it
		self.assertEqual(self._err("appr", {"email": "a@b.c"}, approval_id=approval).code, "approval_pending")
		self.assertTrue(mcp_capability.is_mcp_row(frappe.get_doc(tc.DOCTYPE, approval)))

	# ------------------------------------------------------------ MCP dispatch
	def test_jsonrpc_tools_list_and_call(self):
		self._cap()
		listed = dispatch.handle_message(_ctx(), {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
		self.assertEqual({t["name"] for t in listed["result"]["tools"]}, {"huf_discover", "huf_invoke"})
		msg = {
			"jsonrpc": "2.0",
			"id": 2,
			"method": "tools/call",
			"params": {
				"name": "huf_invoke",
				"arguments": {"capability": PREFIX + "cap", "arguments": {"email": 1}},
			},
		}
		reply = self._as(USER, dispatch.handle_message, _ctx(), msg)
		self.assertTrue(reply["result"]["isError"])
		self.assertEqual(reply["result"]["structuredContent"]["error"]["code"], "invalid_arguments")
		self.assertIsNone(
			dispatch.handle_message(_ctx(), {"jsonrpc": "2.0", "method": "notifications/initialized"})
		)

	def test_session_auth_refused_on_mcp_endpoint(self):
		reply = dispatch.handle_mcp_request(_ctx(mode=AuthMode.SESSION, key=None))
		self.assertEqual(reply["error"]["code"], dispatch.UNAUTHORIZED)
		reply = dispatch.handle_mcp_request(_ctx(scopes=["agents:read"]))
		self.assertEqual(reply["error"]["code"], dispatch.UNAUTHORIZED)
