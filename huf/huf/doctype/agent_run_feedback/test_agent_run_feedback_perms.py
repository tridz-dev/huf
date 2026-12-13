"""Static DocPerm check for Agent Run Feedback (no site needed).

Huf Manager users are not System Managers; without their own DocPerm row the
thumbs up/down POST from chat returned 403 PermissionError for them.
"""

import json
import os
import unittest

DOCTYPE_JSON = os.path.join(os.path.dirname(__file__), "agent_run_feedback.json")


def _perms_by_role():
	with open(DOCTYPE_JSON) as f:
		return {p["role"]: p for p in json.load(f)["permissions"]}


class TestAgentRunFeedbackDocPerms(unittest.TestCase):
	def test_every_chat_role_can_create_own_feedback(self):
		perms = _perms_by_role()
		for role in ("Huf User", "Huf Manager", "System Manager"):
			self.assertIn(role, perms, f"{role} has no DocPerm on Agent Run Feedback")
			self.assertTrue(perms[role].get("create"), role)
			self.assertTrue(perms[role].get("read"), role)

	def test_non_admin_roles_are_scoped_to_their_own_rows(self):
		perms = _perms_by_role()
		for role in ("Huf User", "Huf Manager"):
			self.assertTrue(perms[role].get("if_owner"), role)
			self.assertFalse(perms[role].get("write") or perms[role].get("delete"), role)
