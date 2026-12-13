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

class _FakeCache:
	"""Minimal redis-like stand-in: set/getdel/make_key with explicit expiry."""

	def __init__(self):
		self.data = {}

	def make_key(self, key, shared=False):
		return key

	def set(self, key, value, ex=None):
		self.data[key] = value

	def getdel(self, key):
		return self.data.pop(key, None)


ARGS = {"recipients": ["+911", "+912"], "template": "promo", "message": "Hi", "channel": "whatsapp"}


class TestDraftApprovals(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		# Other test modules fake frappe.get_doc globally and a fake (SimpleNamespace) can end up
		# cached as System Settings, which breaks now_datetime() while parking. Pin the timezone
		# lookup with a scoped patch so this file does not depend on, or leak into, that cache.
		tz = patch.object(frappe, "get_system_settings", side_effect=lambda key: "UTC" if key == "time_zone" else None)
		tz.start()
		self.addCleanup(tz.stop)
		da.clear_grants()
		self.cache = _FakeCache()
		p = patch("huf.ai.draft_approvals._cache", return_value=self.cache)
		p.start()
		self.addCleanup(p.stop)

	def tearDown(self):
		da.clear_grants()
		frappe.set_user("Administrator")

	def _park(self, run_id="RUN-1"):
		return json.loads(tool_policy.check_tool_call("send_campaign", dict(ARGS), run_id, True))

	def _draft_park(self):
		"""A Try-panel draft test: only these cards carry a grant (a real pending row never does)."""
		real = frappe.db.get_value

		def get_value(*a, **k):
			return "draft_test" if (a[:1] or (k.get("doctype"),))[0] == "Agent Run" else real(*a, **k)

		with patch.object(frappe.db, "get_value", side_effect=get_value):
			return json.loads(tool_policy.check_tool_call("send_campaign", dict(ARGS), "DRAFT-RUN", True))

	def test_real_pending_row_carries_no_grant(self):
		card = self._park(None)
		self.assertNotIn("grant_nonce", card)
		self.assertNotIn("grant_key", card)

	def _grant(self, card, tool="send_campaign"):
		return {"tool": tool, "grant_key": card["grant_key"], "nonce": card["grant_nonce"]}

	def test_replayed_grant_in_a_new_request_is_refused(self):
		grant = self._grant(self._draft_park())
		da.set_grants("RUN-1", [grant])
		self.assertIsNone(tool_policy.check_tool_call("send_campaign", dict(ARGS), "RUN-1", True))
		da.clear_grants()
		da.set_grants("RUN-2", [grant])  # same payload resent on the next draft test
		self.assertEqual(json.loads(tool_policy.check_tool_call("send_campaign", dict(ARGS), "RUN-2", True))["state"], "pending")

	def test_grant_without_or_with_forged_nonce_is_refused(self):
		card = self._draft_park()
		for nonce in (None, "", "forged"):
			da.set_grants("RUN-1", [{"tool": "send_campaign", "grant_key": card["grant_key"], "nonce": nonce}])
			self.assertFalse(da.consume("send_campaign", ARGS, "RUN-1"))
		da.set_grants("RUN-1", [self._grant(card)])  # the real nonce was not burnt by the failures
		self.assertTrue(da.consume("send_campaign", ARGS, "RUN-1"))

	def test_nonce_of_another_user_is_refused(self):
		grant = self._grant(self._draft_park())
		with patch("huf.ai.draft_approvals.frappe.session", frappe._dict(user="other@example.com")):
			da.set_grants("RUN-1", [grant])
			self.assertFalse(da.consume("send_campaign", ARGS, "RUN-1"))

	def test_expired_nonce_is_refused(self):
		grant = self._grant(self._draft_park())
		self.cache.data.clear()  # TTL elapsed
		da.set_grants("RUN-1", [grant])
		self.assertFalse(da.consume("send_campaign", ARGS, "RUN-1"))

	def test_nonce_bound_to_agent(self):
		key = da.grant_key("send_campaign", ARGS)
		nonce = da.issue_nonce(key, "Agent A")
		da.set_grants("RUN-1", [{"tool": "send_campaign", "grant_key": key, "nonce": nonce}], "Agent B")
		self.assertFalse(da.consume("send_campaign", ARGS, "RUN-1"))

	def test_parked_payload_carries_grant_key_without_run_ids(self):
		req = self._draft_park()
		self.assertEqual(req["grant_key"], da.grant_key("send_campaign", ARGS))

	def test_grant_key_ignores_run_scoped_args(self):
		a = da.grant_key("send_campaign", {**ARGS, "agent_run_id": "R1", "conversation_id": "C1", "call_id": "x"})
		b = da.grant_key("send_campaign", {**ARGS, "agent_run_id": "R2", "conversation_id": "C2", "call_id": "y"})
		self.assertEqual(a, b)
		self.assertNotEqual(a, da.grant_key("send_campaign", {**ARGS, "message": "other"}))
		self.assertNotEqual(a, da.grant_key("send_other", ARGS))

	def test_grant_lets_matching_call_run_once_only(self):
		grant = self._grant(self._draft_park())
		da.set_grants("RUN-1", [grant])
		self.assertIsNone(tool_policy.check_tool_call("send_campaign", dict(ARGS), "RUN-1", True))
		again = json.loads(tool_policy.check_tool_call("send_campaign", dict(ARGS), "RUN-1", True))
		self.assertEqual(again["type"], "confirmation_request")

	def test_grant_is_bound_to_tool_args_and_run(self):
		grant = self._grant(self._draft_park())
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
			state="pending", raw_args=json.dumps(args), tool="remote_site:create_document", name="draft-C1",
			summary="{}", expires_at=None, conversation=None, error=None, reason=None,
			get=lambda k, d=None: None,
		)
		payload = tc._grant_field(doc)
		self.assertEqual(payload["grant_tool"], "remote_site:create_document")
		da.set_grants("RUN-1", [{"tool": payload["grant_tool"], "grant_key": payload["grant_key"], "nonce": payload["grant_nonce"]}])
		self.assertTrue(da.consume("remote_site:create_document", args, "RUN-1"))
		self.assertFalse(da.consume("remote_site:create_document", args, "RUN-1"))
		# the model-facing name never matches: matching stays exact
		da.set_grants("RUN-1", [{"tool": "create_document", "grant_key": payload["grant_key"], "nonce": payload["grant_nonce"]}])
		self.assertFalse(da.consume("remote_site:create_document", args, "RUN-1"))

	def test_cleared_grant_no_longer_applies(self):
		da.set_grants("RUN-1", [self._grant(self._draft_park())])
		da.clear_grants()
		self.assertEqual(self._park("RUN-1")["state"], "pending")

	def test_clean_grants_validates(self):
		self.assertEqual(da.clean_grants(None), [])
		self.assertEqual(da.clean_grants('[{"tool":"t","grant_key":"h","nonce":"n"}]'), [{"tool": "t", "grant_key": "h", "nonce": "n"}])
		for bad in ({"a": 1}, [{"tool": "t"}], [{"tool": 1, "grant_key": "h"}], [{"tool": "t", "grant_key": "h"}], [{"tool": "t", "grant_key": "h", "nonce": "n"}] * 11):
			with self.assertRaises(frappe.ValidationError):
				da.clean_grants(bad)

	def test_parked_tool_call_is_stored_awaiting_approval_not_completed(self):
		agent = frappe.get_all("Agent", pluck="name", limit=1)
		if not agent:
			self.skipTest("no Agent on site")
		run = frappe.get_doc({"doctype": "Agent Run", "agent": agent[0], "status": "Started", "prompt": "x", "run_kind": "draft_test"}).insert()
		try:
			name = process_tool_call(run.name, None, name="send_campaign", args="{}", tool_call_id="c1")
			parked = tc._serialize(frappe._dict(name="draft-X", tool="send_campaign", state="pending", summary="{}", expires_at=frappe.utils.now_datetime(), conversation=None, error=None, grant_key="h"))
			process_tool_call(run.name, None, result=parked, is_output=True, tool_call_id="c1")
			self.assertEqual(frappe.db.get_value("Agent Tool Call", name, "status"), "Awaiting Approval")
			name2 = process_tool_call(run.name, None, name="ok_tool", args="{}", tool_call_id="c2")
			process_tool_call(run.name, None, result={"success": True}, is_output=True, tool_call_id="c2")
			self.assertEqual(frappe.db.get_value("Agent Tool Call", name2, "status"), "Completed")
		finally:
			frappe.db.delete("Agent Tool Call", {"agent_run": run.name})
			frappe.db.delete("Agent Run", {"name": run.name})
			frappe.db.commit()
