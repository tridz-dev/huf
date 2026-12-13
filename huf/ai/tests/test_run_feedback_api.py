"""submit_run_feedback is idempotent per (user, agent run): a repeat updates, never duplicates."""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.conversation import run_feedback_api as api


def _doc(name="AGF-1", feedback="Thumbs Up"):
	doc = MagicMock()
	doc.name = name
	doc.feedback = feedback
	doc.flags = MagicMock()
	return doc


class TestSubmitRunFeedback(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		if not getattr(frappe.local, "site", None):
			raise unittest.SkipTest("needs an initialised Frappe site")

	def setUp(self):
		self.user = patch.object(frappe.local, "session", MagicMock(user="u@example.com"), create=True)
		self.user.start()
		self.addCleanup(self.user.stop)

	def test_first_vote_inserts_with_run_resolved_from_message(self):
		created = _doc()
		with patch.object(api, "require_permission"), patch.object(api.frappe, "has_permission", return_value=True), patch.object(api.frappe.db, "get_value", side_effect=["RUN-1", None]) as gv, patch.object(
			api.frappe, "get_doc", return_value=created
		) as get_doc:
			out = api.submit_run_feedback("A", "Thumbs Up", agent_message="MSG-1")
		self.assertTrue(out["created"])
		created.insert.assert_called_once()
		payload = get_doc.call_args[0][0]
		self.assertEqual(payload["agent_run"], "RUN-1")
		self.assertNotIn("conversation", payload)
		# the existing-row lookup is scoped to the caller and the run
		self.assertEqual(
			gv.call_args_list[1][0][1], {"owner": "u@example.com", "agent_run": "RUN-1"}
		)

	def test_repeat_vote_updates_the_existing_row(self):
		existing = _doc(feedback="Thumbs Up")
		with patch.object(api, "require_permission"), patch.object(api.frappe, "has_permission", return_value=True), patch.object(api.frappe.db, "get_value", side_effect=["RUN-1", "AGF-1"]), patch.object(
			api.frappe, "get_doc", return_value=existing
		) as get_doc:
			out = api.submit_run_feedback("A", "Thumbs Down", comments="no", agent_message="MSG-1")
		self.assertFalse(out["created"])
		self.assertEqual(existing.feedback, "Thumbs Down")
		self.assertEqual(existing.comments, "no")
		existing.save.assert_called_once()
		existing.insert.assert_not_called()
		get_doc.assert_called_once_with("Agent Run Feedback", "AGF-1")

	def test_message_without_run_dedupes_on_message(self):
		with patch.object(api, "require_permission"), patch.object(api.frappe, "has_permission", return_value=True), patch.object(api.frappe.db, "get_value", side_effect=[None, "AGF-9"]) as gv, patch.object(
			api.frappe, "get_doc", return_value=_doc("AGF-9")
		):
			out = api.submit_run_feedback("A", "Thumbs Up", agent_message="MSG-2")
		self.assertFalse(out["created"])
		self.assertEqual(
			gv.call_args_list[1][0][1], {"owner": "u@example.com", "agent_message": "MSG-2"}
		)

	def test_rejects_unknown_feedback_value(self):
		with self.assertRaises(frappe.ValidationError):
			api.submit_run_feedback("A", "Meh", agent_message="MSG-1")
