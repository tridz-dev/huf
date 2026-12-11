"""Unit tests for the policy version and API access helpers (pure parts need no site)."""

import unittest

from huf.ai.decision.api.policy import diff_definitions


class TestDiffDefinitions(unittest.TestCase):
	def test_identical_definitions_have_no_changes(self):
		d = {"policy_id": "p", "questions": [{"id": "q1", "kind": "judge"}]}
		self.assertEqual(diff_definitions(d, dict(d)), [])

	def test_changed_added_removed_paths(self):
		a = {"policy_id": "p", "minimum_confidence": 0.5, "questions": [{"id": "q1"}]}
		b = {"policy_id": "p", "minimum_confidence": 0.7, "questions": [{"id": "q1"}, {"id": "q2"}]}
		changes = {c["path"]: c for c in diff_definitions(a, b)}
		self.assertEqual(changes["minimum_confidence"]["before"], 0.5)
		self.assertEqual(changes["minimum_confidence"]["after"], 0.7)
		self.assertIsNone(changes["questions[1].id"]["before"])
		self.assertEqual(changes["questions[1].id"]["after"], "q2")
		self.assertNotIn("policy_id", changes)

	def test_none_inputs_are_empty(self):
		self.assertEqual(diff_definitions(None, {}), [])


if __name__ == "__main__":
	unittest.main()
