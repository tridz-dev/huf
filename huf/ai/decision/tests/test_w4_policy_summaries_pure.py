"""Pure tests for the policy list summary shape and nested CSV state (no site needed)."""

import json
import unittest

from huf.ai.decision.api.eval_sets import nest_dotted_state
from huf.ai.decision.api.read import build_policy_summaries


class TestBuildPolicySummaries(unittest.TestCase):
	def test_published_version_wins_and_usage_is_counted(self):
		policies = [{"name": "p1"}, {"name": "p2"}]
		versions = [
			{"policy": "p1", "status": "Retired", "version_number": 0},
			{"policy": "p1", "status": "Published", "version_number": 1},
		]
		bindings = [
			{"policy": "p1", "parent": "agent-a"},
			{"policy": "p1", "parent": "agent-a"},
			{"policy": "p1", "parent": "agent-b"},
		]
		rows = {r["name"]: r for r in build_policy_summaries(policies, versions, bindings, {"p1": 2})}
		self.assertEqual((rows["p1"]["status"], rows["p1"]["version_number"]), ("Published", 1))
		self.assertEqual((rows["p1"]["agent_count"], rows["p1"]["flow_count"]), (2, 2))
		self.assertEqual((rows["p2"]["status"], rows["p2"]["version_number"]), ("Draft", None))
		self.assertEqual((rows["p2"]["agent_count"], rows["p2"]["flow_count"]), (0, 0))

	def test_newest_retired_when_nothing_published(self):
		versions = [
			{"policy": "p", "status": "Retired", "version_number": 0},
			{"policy": "p", "status": "Retired", "version_number": 2},
		]
		row = build_policy_summaries([{"name": "p"}], versions, [], {})[0]
		self.assertEqual((row["status"], row["version_number"]), ("Retired", 2))


class TestNestDottedState(unittest.TestCase):
	def test_dotted_columns_become_nested_state(self):
		rows = [{"state.ticket.subject": "Hi", "state.ticket.body": "B", "state.flat": "x", "expected.q": "yes"}]
		out = nest_dotted_state(rows)[0]
		self.assertEqual(
			json.loads(out["state"]), {"ticket": {"subject": "Hi", "body": "B"}, "flat": "x"}
		)
		self.assertEqual(out["expected.q"], "yes")
		self.assertFalse(any(k.startswith("state.") for k in out))

	def test_state_json_cell_and_undotted_rows_pass_through(self):
		with_json = {"state": '{"a": 1}', "state.b.c": "z"}
		self.assertIs(nest_dotted_state([with_json])[0], with_json)
		plain = {"state.text": "hello"}
		self.assertIs(nest_dotted_state([plain])[0], plain)

	def test_conflicting_paths_stay_flat(self):
		out = nest_dotted_state([{"state.a": "x", "state.a.b": "y"}])[0]
		state = json.loads(out["state"])
		self.assertIn("a", state)


if __name__ == "__main__":
	unittest.main()
