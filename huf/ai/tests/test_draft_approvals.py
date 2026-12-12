"""ST-4 regression: Try-panel approve-once grants and the Awaiting Approval status for parked calls.
Run: bench --site <site> run-tests --module huf.ai.tests.test_draft_approvals"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai import draft_approvals as da
from huf.ai import tool_confirmation as tc
from huf.ai.agent.integration import process_tool_call
from huf.ai.gateways import tool_policy

ARGS = {"recipients": ["+911", "+912"], "template": "promo", "message": "Hi", "channel": "whatsapp"}


class TestDraftApprovals(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		da.clear_grants()

	def tearDown(self):
		da.clear_grants()
		frappe.set_user("Administrator")

	def _park(self, run_id="RUN-1"):
		return json.loads(tool_policy.check_tool_call("send_campaign", dict(ARGS), run_id, True))

	def test_parked_payload_carries_grant_key_without_run_ids(self):
		req = self._park(None)
		self.assertEqual(req["grant_key"], da.grant_key("send_campaign", ARGS))

	def test_grant_key_ignores_run_scoped_args(self):
		a = da.grant_key("send_campaign", {**ARGS, "agent_run_id": "R1", "conversation_id": "C1", "call_id": "x"})
		b = da.grant_key("send_campaign", {**ARGS, "agent_run_id": "R2", "conversation_id": "C2", "call_id": "y"})
		self.assertEqual(a, b)
		self.assertNotEqual(a, da.grant_key("send_campaign", {**ARGS, "message": "other"}))
		self.assertNotEqual(a, da.grant_key("send_other", ARGS))

	def test_grant_lets_matching_call_run_once_only(self):
		grant = {"tool": "send_campaign", "grant_key": self._park(None)["grant_key"]}
		da.set_grants("RUN-1", [grant])
		self.assertIsNone(tool_policy.check_tool_call("send_campaign", dict(ARGS), "RUN-1", True))
		again = json.loads(tool_policy.check_tool_call("send_campaign", dict(ARGS), "RUN-1", True))
		self.assertEqual(again["type"], "confirmation_request")

	def test_grant_is_bound_to_tool_args_and_run(self):
		grant = {"tool": "send_campaign", "grant_key": self._park(None)["grant_key"]}
		da.set_grants("RUN-1", [grant])
		other_run = json.loads(tool_policy.check_tool_call("send_campaign", dict(ARGS), "RUN-2", True))
		self.assertEqual(other_run["state"], "pending")
		changed = json.loads(tool_policy.check_tool_call("send_campaign", {**ARGS, "message": "Changed"}, "RUN-1", True))
		self.assertEqual(changed["state"], "pending")
		other_tool = json.loads(tool_policy.check_tool_call("send_other", dict(ARGS), "RUN-1", True))
		self.assertEqual(other_tool["state"], "pending")

	def test_remote_write_grant_uses_parked_tool_name_and_is_consumed_once(self):
		from types import SimpleNamespace

		args = {"doctype": "ToDo", "values": {"description": "x"}}
		doc = SimpleNamespace(
			state="pending", raw_args=json.dumps(args), tool="remote_site:create_document", name="C1",
			summary="{}", expires_at=None, conversation=None, error=None, reason=None,
			get=lambda k, d=None: None,
		)
		payload = tc._grant_field(doc)
		self.assertEqual(payload["grant_tool"], "remote_site:create_document")
		da.set_grants("RUN-1", [{"tool": payload["grant_tool"], "grant_key": payload["grant_key"]}])
		self.assertTrue(da.consume("remote_site:create_document", args, "RUN-1"))
		self.assertFalse(da.consume("remote_site:create_document", args, "RUN-1"))
		# the model-facing name never matches: matching stays exact
		da.set_grants("RUN-1", [{"tool": "create_document", "grant_key": payload["grant_key"]}])
		self.assertFalse(da.consume("remote_site:create_document", args, "RUN-1"))

	def test_cleared_grant_no_longer_applies(self):
		da.set_grants("RUN-1", [{"tool": "send_campaign", "grant_key": self._park(None)["grant_key"]}])
		da.clear_grants()
		self.assertEqual(self._park("RUN-1")["state"], "pending")

	def test_clean_grants_validates(self):
		self.assertEqual(da.clean_grants(None), [])
		self.assertEqual(da.clean_grants('[{"tool":"t","grant_key":"h"}]'), [{"tool": "t", "grant_key": "h"}])
		for bad in ({"a": 1}, [{"tool": "t"}], [{"tool": 1, "grant_key": "h"}], [{"tool": "t", "grant_key": "h"}] * 11):
			with self.assertRaises(frappe.ValidationError):
				da.clean_grants(bad)

	def test_parked_tool_call_is_stored_awaiting_approval_not_completed(self):
		agent = frappe.get_all("Agent", pluck="name", limit=1)
		if not agent:
			self.skipTest("no Agent on site")
		run = frappe.get_doc({"doctype": "Agent Run", "agent": agent[0], "status": "Started", "prompt": "x", "run_kind": "draft_test"}).insert()
		try:
			name = process_tool_call(run.name, None, name="send_campaign", args="{}", tool_call_id="c1")
			parked = tc._serialize(frappe._dict(name="ATC-X", tool="send_campaign", state="pending", summary="{}", expires_at=frappe.utils.now_datetime(), conversation=None, error=None, grant_key="h"))
			process_tool_call(run.name, None, result=parked, is_output=True, tool_call_id="c1")
			self.assertEqual(frappe.db.get_value("Agent Tool Call", name, "status"), "Awaiting Approval")
			name2 = process_tool_call(run.name, None, name="ok_tool", args="{}", tool_call_id="c2")
			process_tool_call(run.name, None, result={"success": True}, is_output=True, tool_call_id="c2")
			self.assertEqual(frappe.db.get_value("Agent Tool Call", name2, "status"), "Completed")
		finally:
			frappe.db.delete("Agent Tool Call", {"agent_run": run.name})
			frappe.db.delete("Agent Run", {"name": run.name})
			frappe.db.commit()
