"""T1: the agent's WhatsApp ``send_template`` is parked for approval; Graph is hit only on Approve.

Real Agent Tool Confirmation rows and the real park/decide/run_approved path; the Graph call is a
counting fake (``requests.post`` is patched), so there is no network and no LLM.
Run: bench --site <site> run-tests --module huf.ai.whatsapp.tests.test_confirmed_template_send_parking
"""

import json
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai import tool_confirmation as tc
from huf.ai.gateways import tool_policy
from huf.ai.tools import whatsapp

ARGS = {"action": "send_template", "to": "15551234567", "template_name": "order_update", "language_code": "en_US"}
WAMID = "wamid.PARKTEST0001"


class FakeGraphResponse:
	status_code = 200

	def __init__(self):
		self._body = {"messages": [{"id": WAMID}]}
		self.text = json.dumps(self._body)

	def json(self):
		return self._body


class TestConfirmedTemplateSendParking(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._ensure_whatsapp_tool_row()
		self.post = MagicMock(return_value=FakeGraphResponse())
		patches = [
			patch.object(whatsapp.requests, "post", self.post),
			patch.object(whatsapp, "_get_whatsapp_credentials", return_value=("PN1", "token")),
			patch.object(whatsapp.bridge, "is_available", return_value=False),
			patch.object(whatsapp, "_run_gateway", return_value="GW-1"),
			patch.object(whatsapp, "_authorize", return_value=None),
			patch.object(whatsapp, "_scope_refusal", return_value=None),
			patch.object(whatsapp, "_allowlist_refusal", return_value=None),
			patch.object(whatsapp, "_is_opted_out", return_value=False),
			patch.object(tc, "_execute", side_effect=self._execute),
			patch.object(frappe, "enqueue"),
			patch.object(frappe, "publish_realtime"),
		]
		for p in patches:
			p.start()
			self.addCleanup(p.stop)

	@staticmethod
	def _ensure_whatsapp_tool_row():
		"""Approve re-checks the registry row; another module may have removed it, so sync it back."""
		if not frappe.db.exists("Agent Tool Function", {"tool_name": "whatsapp"}):
			from huf.ai.tools import registry

			registry.sync_discovered_tools(use_cache=False)

	@staticmethod
	def _execute(doc, args):
		args = dict(args)
		return json.loads(whatsapp.handle_action(args.pop("action"), **args))

	def _park(self, args=None, call_id="call_wa_1"):
		out = json.loads(tool_policy.check_tool_call("whatsapp", dict(args or ARGS), None, False, tool_call_id=call_id))
		self.assertEqual(out["type"], "confirmation_request")
		return out

	def _state(self, req):
		return frappe.db.get_value(tc.DOCTYPE, req["id"], "state")

	def test_send_template_needs_confirmation_without_any_tool_flag(self):
		self._park()
		self.post.assert_not_called()

	def test_parked_means_zero_graph_calls_and_pending_row(self):
		req = self._park()
		self.assertEqual(self._state(req), "pending")
		self.post.assert_not_called()

	def test_approve_sends_exactly_once_with_one_wamid(self):
		req = self._park()
		tc.decide(req["id"], True)
		self.post.assert_not_called()  # decide only enqueues the job
		tc.run_approved(req["id"], "Administrator")
		self.assertEqual(self.post.call_count, 1)
		self.assertEqual(self._state(req), "executed")
		self.assertIn(WAMID, frappe.db.get_value(tc.DOCTYPE, req["id"], "result"))
		self.assertEqual(self.post.call_args.kwargs["json"]["template"]["name"], "order_update")

	def test_duplicate_job_and_double_approve_never_send_twice(self):
		req = self._park()
		tc.decide(req["id"], True)
		with self.assertRaises(tc.AlreadyDecided):
			tc.decide(req["id"], True)
		tc.run_approved(req["id"], "Administrator")
		tc.run_approved(req["id"], "Administrator")
		self.assertEqual(self.post.call_count, 1)

	def test_reject_sends_nothing_and_cannot_be_approved_later(self):
		req = self._park()
		tc.decide(req["id"], False)
		self.assertEqual(self._state(req), "denied")
		with self.assertRaises(tc.AlreadyDecided):
			tc.decide(req["id"], True)
		tc.run_approved(req["id"], "Administrator")  # a stray job on a denied row is a no-op
		self.post.assert_not_called()

	def test_cancel_while_parked_expires_with_reason_and_sends_nothing(self):
		req = self._park()
		frappe.db.set_value(tc.DOCTYPE, req["id"], "agent_run", "RUN-WA-CANCEL")
		self.assertEqual(tc.cancel_pending_for_run("RUN-WA-CANCEL", "cancelled by user"), 1)
		self.assertEqual(self._state(req), "expired")
		self.assertEqual(frappe.db.get_value(tc.DOCTYPE, req["id"], "reason"), tc.CANCELLED_REASON)
		with self.assertRaises(tc.Expired):
			tc.decide(req["id"], True)
		self.assertEqual(self.post.call_count, 0)

	def test_cancel_after_approve_leaves_the_approved_row_alone(self):
		req = self._park()
		frappe.db.set_value(tc.DOCTYPE, req["id"], "agent_run", "RUN-WA-LATE")
		tc.decide(req["id"], True)
		self.assertEqual(tc.cancel_pending_for_run("RUN-WA-LATE", "cancelled by user"), 0)
		self.assertEqual(self._state(req), "approved")

	def test_tampered_args_after_park_are_refused_at_run_time(self):
		req = self._park()
		tc.decide(req["id"], True)
		raw = json.loads(frappe.db.get_value(tc.DOCTYPE, req["id"], "raw_args"))
		raw["to"] = "15559999999"
		frappe.db.set_value(tc.DOCTYPE, req["id"], "raw_args", json.dumps(raw))
		tc.run_approved(req["id"], "Administrator")
		self.post.assert_not_called()
		self.assertEqual(self._state(req), "failed")

	def test_other_user_cannot_approve_so_nothing_is_sent(self):
		req = self._park()
		if not frappe.db.exists("User", "wa-park-other@example.com"):
			frappe.get_doc({"doctype": "User", "email": "wa-park-other@example.com", "first_name": "Other", "send_welcome_email": 0}).insert(ignore_permissions=True)
		frappe.set_user("wa-park-other@example.com")
		try:
			with self.assertRaises(tc.Forbidden):
				tc.decide(req["id"], True)
		finally:
			frappe.set_user("Administrator")
		self.post.assert_not_called()
		self.assertEqual(self._state(req), "pending")

	def test_read_only_actions_are_not_parked(self):
		out = tool_policy.check_tool_call("whatsapp", {"action": "list_templates"}, None, False, tool_call_id="c2")
		self.assertIsNone(out)
