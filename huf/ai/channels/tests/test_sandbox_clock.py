"""Fast-forward a sandbox gateway: timer waits, the 24h window and saved-data expiry move; nothing else does."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import get_datetime

from huf.ai.channels import conversation as conv
from huf.ai.channels.reset import clock
from huf.ai.channels.tests.test_session_reset import _gateway
from huf.ai.flow import state as flow_state
from huf.api.v1.channel_session import handlers
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.errors import AuthorizationError, ValidationError

SANDBOX = "huf.ai.gateway_adapters.whatsapp.WhatsAppGatewayAdapter.is_sandbox"


def _now():
	return datetime.now(timezone.utc).replace(tzinfo=None)


class TestSandboxClock(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		self.gw = _gateway()
		defn = {"entry": "t", "nodes": [{"id": "t", "type": "trigger.whatsapp", "config": {"gateway": self.gw.name}}]}
		flow = frappe.get_doc({"doctype": "Flow Definition", "flow_id": f"_test-clock-{frappe.generate_hash(length=8)}", "flow_name": "Clock flow",
			"status": "Draft", "definition_json": json.dumps(defn)})
		flow.flags.ignore_validate = True
		flow.insert(ignore_permissions=True)
		self.fid = flow.name
		event = frappe.get_doc({"doctype": "Gateway Event", "gateway": self.gw.name, "idempotency_key": frappe.generate_hash(length=12),
			"hash": frappe.generate_hash(length=12)}).insert(ignore_permissions=True)
		self.due_in = _now() + timedelta(days=3)
		self.run = frappe.get_doc({"doctype": "Agent Flow Run", "flow_definition": self.fid, "flow_id": self.fid, "status": "Waiting Timer",
			"trigger_type": "Gateway", "gateway_event": event.name, "resume_at": self.due_in,
			"waiting": json.dumps({"type": "timer", "node_id": "t", "resume_at": self.due_in.isoformat()})}).insert(ignore_permissions=True)
		other = frappe.get_doc({"doctype": "Gateway Event", "gateway": _gateway().name, "idempotency_key": frappe.generate_hash(length=12),
			"hash": frappe.generate_hash(length=12)}).insert(ignore_permissions=True)
		self.other_run = frappe.get_doc({"doctype": "Agent Flow Run", "flow_definition": self.fid, "flow_id": self.fid, "status": "Waiting Timer",
			"trigger_type": "Gateway", "gateway_event": other.name, "resume_at": self.due_in}).insert(ignore_permissions=True)
		self.conversation = conv.get_or_create_conversation(self.gw.name, "971500000555")
		conv.touch_inbound(self.conversation)
		flow_state.set_state(self.fid, "session:971500000555", {"step": 1}, ttl_seconds=3600)

	def _advance(self, seconds, **extra):
		frappe.local.form_dict = frappe._dict({"seconds": seconds, **extra})
		ctx = RequestContext(user=frappe.session.user, auth_mode=AuthMode.SESSION)
		with patch(SANDBOX, return_value=True):
			return handlers.handle_advance_clock(ctx, self.gw.name)

	def test_a_three_day_wait_is_due_after_advancing_three_days(self):
		with patch("huf.ai.flow.runs.park.wake_chunk", return_value=[]) as wake:
			out = self._advance(3 * 24 * 3600 + 5, wake=False)
		self.assertEqual(out["waiting_runs"], 1)
		resume_at = get_datetime(frappe.db.get_value("Agent Flow Run", self.run.name, "resume_at"))
		self.assertLess(resume_at, _now())
		self.assertEqual(get_datetime(json.loads(frappe.db.get_value("Agent Flow Run", self.run.name, "waiting"))["resume_at"]), resume_at)
		wake.assert_not_called()
		# another gateway's run did not move
		self.assertGreater(get_datetime(frappe.db.get_value("Agent Flow Run", self.other_run.name, "resume_at")), _now() + timedelta(days=2))

	def test_due_runs_are_woken_at_once(self):
		with patch("huf.ai.flow.runs.park.wake_chunk", return_value=[self.run.name]) as wake:
			out = self._advance(3 * 24 * 3600 + 5)
		self.assertEqual(out["woken"], [self.run.name])
		self.assertEqual(wake.call_args.args[0], [self.run.name])

	def test_a_shorter_advance_leaves_the_wait_pending(self):
		with patch("huf.ai.flow.runs.park.wake_chunk", return_value=[]) as wake:
			self._advance(3600)
		self.assertEqual(wake.call_args.args[0], [])

	def test_the_24h_window_and_saved_data_move(self):
		self._advance(25 * 3600, wake=False)
		self.assertFalse(conv.is_within_24h(frappe.get_doc("Channel Conversation", self.conversation.name)))
		self.assertFalse(flow_state.get_state(self.fid, "session:971500000555")[0])  # its hour of life is over

	def test_a_live_gateway_and_bad_seconds_are_refused(self):
		frappe.local.form_dict = frappe._dict({"seconds": 60})
		ctx = RequestContext(user=frappe.session.user, auth_mode=AuthMode.SESSION)
		with self.assertRaises(AuthorizationError):
			handlers.handle_advance_clock(ctx, self.gw.name)  # no sandbox host on the gateway
		for bad in (0, -5, "x", clock.MAX_ADVANCE_SECONDS + 1):
			with self.assertRaises(ValidationError):
				self._advance(bad)

	def test_the_scope_is_required(self):
		frappe.local.form_dict = frappe._dict({"seconds": 60})
		with self.assertRaises(AuthorizationError):
			handlers.handle_advance_clock(
				RequestContext(user="Administrator", auth_mode=AuthMode.API_KEY, credential_scopes=frozenset({"channels:reset"})), self.gw.name)
