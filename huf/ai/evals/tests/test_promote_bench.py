"""Bench tests: promotion of conversations/feedback into cases, permissions, idempotency.
Run: bench --site <site> run-tests --module huf.ai.evals.tests.test_promote_bench
"""

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.evals import promote

STRANGER = "evals_stranger@example.com"


def _user(email):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "Eval", "send_welcome_email": 0}
		).insert(ignore_permissions=True)
	return email


class TestPromoteBench(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.owner = _user("evals_owner@example.com")
		_user(STRANGER)
		owner_doc = frappe.get_doc("User", self.owner)
		if not any(r.role == "Huf Manager" for r in owner_doc.roles):
			owner_doc.add_roles("Huf Manager")
		self.ds = frappe.get_doc(
			{"doctype": "Evaluation Dataset", "dataset_name": "t04-promote-" + frappe.generate_hash(length=6)}
		).insert()
		frappe.set_user(self.owner)
		self.conv = frappe.get_doc(
			{"doctype": "Agent Conversation", "title": "t", "status": "Active", "channel": "web"}
		).insert(ignore_mandatory=True)
		frappe.set_user("Administrator")
		self.msgs = []
		self._msg("user", "How do I reset a password for a@example.com?", 1)
		self.reply = self._msg("agent", "Use the reset link, then sign in.", 2, kind="Message")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _msg(self, role, content, idx, kind="Message"):
		doc = frappe.get_doc(
			{
				"doctype": "Agent Message",
				"conversation": self.conv.name,
				"role": role,
				"content": content,
				"conversation_index": idx,
				"kind": kind,
				"is_agent_message": 1 if role == "agent" else 0,
			}
		).insert(ignore_mandatory=True)
		self.msgs.append(doc.name)
		return doc.name

	def test_promote_message_creates_unreviewed_case_with_provenance(self):
		frappe.set_user(self.owner)
		res = promote.promote_message_to_case(self.reply, self.ds.name)
		self.assertTrue(res["created"])
		case = frappe.get_doc("Evaluation Case", res["case"])
		self.assertEqual(case.origin, "Conversation")
		self.assertEqual(case.origin_name, self.reply)
		self.assertIn("needs_review", case.tags)
		self.assertIn("[email]", case.input_prompt)
		self.assertEqual(case.expected_output, "Use the reset link, then sign in.")
		prov = frappe.parse_json(case.provenance_json)
		self.assertEqual(prov["expected_output_status"], "unreviewed")
		self.assertEqual(prov["message"], self.reply)

	def test_second_promotion_is_idempotent(self):
		frappe.set_user(self.owner)
		first = promote.promote_message_to_case(self.reply, self.ds.name)
		second = promote.promote_message_to_case(self.reply, self.ds.name)
		self.assertTrue(first["created"])
		self.assertFalse(second["created"])
		self.assertEqual(first["case"], second["case"])

	def test_stranger_cannot_read_source_conversation(self):
		frappe.set_user(STRANGER)
		with self.assertRaises(frappe.PermissionError):
			promote.promote_message_to_case(self.reply, self.ds.name)

	def test_gateway_conversation_requires_system_manager(self):
		frappe.set_user("Administrator")
		self.conv.db_set("channel", "whatsapp")
		frappe.set_user(self.owner)
		with self.assertRaises(frappe.PermissionError):
			promote.promote_message_to_case(self.reply, self.ds.name)
		frappe.set_user("Administrator")
		self.assertTrue(promote.promote_message_to_case(self.reply, self.ds.name)["created"])

	def test_user_message_cannot_be_promoted(self):
		frappe.set_user(self.owner)
		with self.assertRaises(frappe.ValidationError):
			promote.promote_message_to_case(self.msgs[0], self.ds.name)

	def test_feedback_only_thumbs_down(self):
		frappe.set_user("Administrator")
		up = frappe.get_doc(
			{"doctype": "Agent Run Feedback", "feedback": "Thumbs Up", "agent_message": self.reply}
		).insert(ignore_mandatory=True)
		frappe.set_user(self.owner)
		with self.assertRaises(frappe.ValidationError):
			promote.promote_feedback_to_case(up.name, self.ds.name)

	def test_feedback_thumbs_down_promotes_and_dedupes_with_direct(self):
		frappe.set_user("Administrator")
		down = frappe.get_doc(
			{"doctype": "Agent Run Feedback", "feedback": "Thumbs Down", "agent_message": self.reply}
		).insert(ignore_mandatory=True)
		frappe.set_user("Administrator")
		res = promote.promote_feedback_to_case(down.name, self.ds.name)
		self.assertTrue(res["created"])
		self.assertEqual(frappe.db.get_value("Evaluation Case", res["case"], "origin"), "Feedback")
		again = promote.promote_message_to_case(self.reply, self.ds.name)
		self.assertFalse(again["created"])
		self.assertEqual(again["case"], res["case"])

	def test_long_last_turn_is_truncated_not_dropped(self):
		long_idx = self._msg("user", "x " * 4000, 3)
		reply = self._msg("agent", "ok", 4)
		frappe.set_user("Administrator")
		res = promote.promote_message_to_case(reply, self.ds.name)
		self.assertTrue(frappe.db.get_value("Evaluation Case", res["case"], "input_prompt").strip())
