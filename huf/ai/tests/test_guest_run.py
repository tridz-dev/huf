"""An anonymous visitor can run an allow_guest agent without gaining access to the run's records."""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai import guest_run
from huf.ai.conversation_manager import ConversationManager


class TestGuestRunScope(unittest.TestCase):
	def setUp(self):
		frappe.flags.pop(guest_run._FLAG, None)
		self.addCleanup(frappe.flags.pop, guest_run._FLAG, None)

	def _session(self, user):
		return patch.dict(frappe.local.session, {"user": user})

	def test_marks_only_a_guest_on_an_allow_guest_agent(self):
		with self._session("Guest"), patch.object(frappe.db, "get_value", return_value=1):
			self.assertTrue(guest_run.mark_guest_run("A"))
			self.assertTrue(guest_run.active())

	def test_not_marked_when_agent_disallows_guest(self):
		with self._session("Guest"), patch.object(frappe.db, "get_value", return_value=0):
			self.assertFalse(guest_run.mark_guest_run("A"))
			self.assertFalse(guest_run.active())

	def test_logged_in_user_is_never_marked(self):
		with self._session("someone@example.com"), patch.object(frappe.db, "get_value", return_value=1):
			self.assertFalse(guest_run.mark_guest_run("A"))

	def test_mark_is_ignored_for_a_non_guest_session(self):
		frappe.flags[guest_run._FLAG] = True
		with self._session("someone@example.com"):
			self.assertFalse(guest_run.active())

	def test_may_falls_back_to_the_role_check(self):
		with self._session("Guest"), patch.object(frappe, "has_permission", return_value=False) as hp:
			self.assertFalse(guest_run.may("Agent Run", "create"))
			hp.assert_called_once()
		frappe.flags[guest_run._FLAG] = True
		with self._session("Guest"), patch.object(frappe, "has_permission", return_value=False):
			self.assertTrue(guest_run.may("Agent Run", "create"))

	def test_allow_write_flags_only_an_active_guest_run(self):
		doc = MagicMock()
		doc.flags = frappe._dict()
		with self._session("Guest"):
			guest_run.allow_write(doc)
			self.assertFalse(doc.flags.get("ignore_permissions"))
			frappe.flags[guest_run._FLAG] = True
			guest_run.allow_write(doc)
			self.assertTrue(doc.flags.ignore_permissions)


class TestGuestConversationIsolation(unittest.TestCase):
	def test_anonymous_visitor_without_session_gets_a_fresh_conversation(self):
		class _Stop(Exception):
			pass

		with patch.dict(frappe.local.session, {"user": "Guest"}):
			cm = ConversationManager("A", channel="api")
			with (
				patch.object(frappe, "get_all") as get_all,
				patch.object(frappe, "get_doc", side_effect=_Stop),
				patch.object(frappe.db, "get_value", return_value="m"),
				patch.object(cm, "_stamp_solution", return_value=None),
			):
				with self.assertRaises(_Stop):  # reached the "create a new conversation" step
					cm.get_or_create_conversation()
				get_all.assert_not_called()  # no lookup of a shared "api:Guest" conversation

	def test_visitor_with_a_session_still_looks_up_its_own_conversation(self):
		with patch.dict(frappe.local.session, {"user": "Guest"}):
			cm = ConversationManager("A", channel="api", external_id="tok")
			with (
				patch.object(frappe, "get_all", return_value=[frappe._dict(name="C1")]) as get_all,
				patch.object(frappe, "get_doc", return_value="C1-doc"),
			):
				self.assertEqual(cm.get_or_create_conversation(), "C1-doc")
				get_all.assert_called_once()

	def test_guest_cannot_join_another_guests_conversation_by_id(self):
		other = MagicMock(agent="A", owner="Guest", session_id="api:other-token", is_active=1)
		other.flags = frappe._dict()
		with patch.dict(frappe.local.session, {"user": "Guest"}):
			cm = ConversationManager("A", channel="api", external_id="my-token")
			with patch.object(frappe, "get_doc", return_value=other):
				with self.assertRaises(frappe.PermissionError):
					cm.get_or_create_conversation(conversation_id="CONV-1")
