"""T07-PR5: v1 approvals listing and decisions.

`TestApprovalsUnit` is bench-less. `TestApprovalsLive` needs a bench site
(real Agent Execution Approval / Agent Tool Confirmation rows).
"""

import contextlib
import unittest
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.endpoints import approvals
from huf.api.v1.errors import AuthorizationError, ConflictError, NotFoundError, ValidationError
from huf.api.v1.scopes import ALLOWED_SCOPES


@contextlib.contextmanager
def _local():
	"""Yield the real frappe.local with form_dict restored afterwards (no mocking of frappe itself)."""
	saved = getattr(frappe.local, "form_dict", None)
	try:
		yield frappe.local
	finally:
		frappe.local.form_dict = saved


def _ctx(user="approver@example.com", scopes=None, agents=None):
	ctx = RequestContext(user=user, auth_mode=AuthMode.API_KEY, started_at="2026-01-01 00:00:00")
	ctx.credential_scopes = scopes
	ctx.credential_agent_restriction = agents
	return ctx


class TestApprovalsUnit(unittest.TestCase):
	def test_parse_decision_accepts_synonyms(self):
		for word in ("approve", "approved", "yes", "true", " APPROVE "):
			self.assertTrue(approvals._parse_decision({"decision": word}))
		for word in ("deny", "denied", "reject", "no", "false"):
			self.assertFalse(approvals._parse_decision({"decision": word}))

	def test_parse_decision_rejects_missing_and_unknown(self):
		for payload in ({}, {"decision": ""}, {"decision": "maybe"}):
			with self.assertRaises(ValidationError):
				approvals._parse_decision(payload)

	def test_limit_is_clamped(self):
		self.assertEqual(approvals._parse_limit(None), approvals.DEFAULT_PAGE_LENGTH)
		self.assertEqual(approvals._parse_limit("0"), 1)
		self.assertEqual(approvals._parse_limit("10000"), approvals.MAX_PAGE_LENGTH)
		with self.assertRaises(ValidationError):
			approvals._parse_limit("abc")

	def test_agent_permitted_respects_restriction(self):
		self.assertTrue(approvals._agent_permitted(_ctx(agents=None), "A1"))
		restricted = _ctx(agents={"mode": "selected", "agents": ["A1"]})
		self.assertTrue(approvals._agent_permitted(restricted, "A1"))
		self.assertFalse(approvals._agent_permitted(restricted, "A2"))

	def test_scopes_and_routes_declared(self):
		self.assertIn("approvals:read", ALLOWED_SCOPES)
		self.assertIn("approvals:decide", ALLOWED_SCOPES)

	def test_list_rejects_unknown_source_before_querying(self):
		with _local() as local:
			local.form_dict = frappe._dict({"source": "external_action"})
			with self.assertRaises(ValidationError):
				approvals.handle_list_approvals(_ctx(scopes=["approvals:read"]))

	def test_list_denied_without_read_scope(self):
		with self.assertRaises(AuthorizationError):
			approvals.handle_list_approvals(_ctx(scopes=["agents:run"]))

	def test_decide_denied_without_decide_scope(self):
		with _local() as local:
			local.form_dict = frappe._dict({"decision": "approve"})
			with self.assertRaises(AuthorizationError):
				approvals.handle_decide_approval(_ctx(scopes=["approvals:read"]), "X")

	def test_decide_validates_body_before_lookup(self):
		with _local() as local:
			local.form_dict = frappe._dict({})
			with self.assertRaises(ValidationError):
				approvals.handle_decide_approval(_ctx(scopes=["approvals:decide"]), "X")


class TestApprovalsLive(IntegrationTestCase):
	"""Needs a bench: uses real approval rows owned by a test approver."""

	def setUp(self):
		self.approver = "approver-t07pr5@example.com"
		if not frappe.db.exists("User", "someone-else@example.com"):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": "someone-else@example.com",
					"first_name": "Other",
					"send_welcome_email": 0,
				}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("User", self.approver):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": self.approver,
					"first_name": "T07",
					"send_welcome_email": 0,
					"roles": [{"role": "System Manager"}],
				}
			).insert(ignore_permissions=True)

	def _confirmation(self, state="pending", user=None, agent="A-T07PR5"):
		doc = frappe.get_doc(
			{
				"doctype": "Agent Tool Confirmation",
				"user": user or self.approver,
				"tool": "demo_tool",
				"state": state,
				"agent": agent,
				"expires_at": frappe.utils.add_to_date(frappe.utils.now_datetime(), hours=1),
				"args_hash": "x",
				"raw_args": "{}",
				"conversation": "C-T07PR5",
				"agent_run": "R-T07PR5",
				"tool_call_id": frappe.generate_hash(length=8),
			}
		)
		doc.insert(ignore_permissions=True)
		return doc.name

	def test_list_shows_only_callers_pending_confirmations(self):
		mine = self._confirmation()
		other = self._confirmation(user="someone-else@example.com")
		expired = self._confirmation(state="expired")
		with _local() as local:
			local.form_dict = frappe._dict({"source": "agent_tool_confirmation"})
			out = approvals.handle_list_approvals(_ctx(user=self.approver, scopes=["approvals:read"]))
		ids = [i["id"] for i in out["items"]]
		self.assertIn(mine, ids)
		self.assertNotIn(other, ids)
		self.assertNotIn(expired, ids)

	def test_agent_restriction_hides_items(self):
		mine = self._confirmation()
		ctx = _ctx(
			user=self.approver, scopes=["approvals:read"], agents={"mode": "selected", "agents": ["OTHER"]}
		)
		with _local() as local:
			local.form_dict = frappe._dict({"source": "agent_tool_confirmation"})
			out = approvals.handle_list_approvals(ctx)
		self.assertNotIn(mine, [i["id"] for i in out["items"]])

	def test_decide_unknown_id_is_not_found(self):
		with _local() as local:
			local.form_dict = frappe._dict({"decision": "approve"})
			with self.assertRaises(NotFoundError):
				approvals.handle_decide_approval(
					_ctx(user=self.approver, scopes=["approvals:decide"]), "missing-id"
				)

	def test_decide_other_users_confirmation_is_not_found(self):
		other = self._confirmation(user="someone-else@example.com")
		with _local() as local:
			local.form_dict = frappe._dict({"decision": "deny"})
			with self.assertRaises(NotFoundError):
				approvals.handle_decide_approval(_ctx(user=self.approver, scopes=["approvals:decide"]), other)

	def test_deny_is_idempotent_and_opposite_conflicts(self):
		name = self._confirmation()
		ctx = _ctx(user=self.approver, scopes=["approvals:decide"])
		with _local() as local, patch("huf.ai.tool_confirmation.decide") as decide:
			decide.return_value = {"confirmation": {"state": "denied"}, "result": None}
			local.form_dict = frappe._dict({"decision": "deny"})
			first = approvals.handle_decide_approval(ctx, name)
			self.assertEqual(first["status"], "denied")
			frappe.db.set_value(
				"Agent Tool Confirmation",
				name,
				{"state": "denied", "decision": "Denied", "decided_by": self.approver},
				update_modified=False,
			)
			replay = approvals.handle_decide_approval(ctx, name)
			self.assertTrue(replay["idempotent_replay"])
			local.form_dict = frappe._dict({"decision": "approve"})
			with self.assertRaises(ConflictError):
				approvals.handle_decide_approval(ctx, name)

	def _execution_approval(self, status="Pending"):
		doc = frappe.get_doc(
			{
				"doctype": "Agent Execution Approval",
				"agent_tool_call": "TC-T07PR5",
				"requested_by": "someone-else@example.com",
				"status": status,
				"execution_kind": "code_execution",
			}
		)
		doc.flags.ignore_links = True
		doc.flags.ignore_mandatory = True
		doc.insert(ignore_permissions=True)
		return doc.name

	def test_execution_decision_uses_real_doctype_functions(self):
		"""The decide path must import and call the doctype's approve/reject functions."""
		name = self._execution_approval()
		ctx = _ctx(user=self.approver, scopes=["approvals:decide"])
		module = "huf.huf.doctype.agent_execution_approval.agent_execution_approval"

		def fake_reject(approval_name, comment=None):
			frappe.db.set_value(
				"Agent Execution Approval",
				approval_name,
				{"status": "Rejected", "decided_by": frappe.session.user},
				update_modified=False,
			)

		frappe.set_user(self.approver)
		try:
			with _local() as local, patch(f"{module}.reject_execution", side_effect=fake_reject) as rej:
				local.form_dict = frappe._dict({"decision": "deny", "comment": "no"})
				out = approvals.handle_decide_approval(ctx, name)
				rej.assert_called_once_with(name, "no")
				self.assertEqual(out["status"], "rejected")
				self.assertFalse(out["idempotent_replay"])
				replay = approvals.handle_decide_approval(ctx, name)
				self.assertTrue(replay["idempotent_replay"])
				self.assertEqual(rej.call_count, 1)
				local.form_dict = frappe._dict({"decision": "approve"})
				with self.assertRaises(ConflictError):
					approvals.handle_decide_approval(ctx, name)
		finally:
			frappe.set_user("Administrator")

	def test_execution_listing_and_non_approver_not_found(self):
		name = self._execution_approval()
		frappe.set_user(self.approver)
		try:
			with _local() as local:
				local.form_dict = frappe._dict({"source": "agent_execution"})
				out = approvals.handle_list_approvals(_ctx(user=self.approver, scopes=["approvals:read"]))
			self.assertIn(name, [i["id"] for i in out["items"]])
		finally:
			frappe.set_user("Administrator")
		# A user with no approver rights must get 404, not a leak.
		frappe.set_user("someone-else@example.com")
		try:
			with _local() as local:
				local.form_dict = frappe._dict({"decision": "deny"})
				with self.assertRaises(NotFoundError):
					approvals.handle_decide_approval(
						_ctx(user="someone-else@example.com", scopes=["approvals:decide"]), name
					)
		finally:
			frappe.set_user("Administrator")
