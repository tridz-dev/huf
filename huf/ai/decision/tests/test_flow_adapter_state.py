"""Flow adapter state projection: node bindings also reach the policy's own nested paths."""

import unittest

from huf.ai.decision.ops.flow_adapter import _build_state


class TestFlowAdapterState(unittest.TestCase):
	def test_binding_is_exposed_by_name_and_at_its_path(self):
		ctx = {"ticket": {"subject": "Double charged", "body": "Charged twice"}}
		config = {"state_bindings": [{"name": "subject", "path": "ticket.subject"}]}
		state = _build_state(config, ctx)
		self.assertEqual(state["subject"], "Double charged")
		self.assertEqual(state["ticket"]["subject"], "Double charged")

	def test_whole_context_binding_is_unchanged(self):
		state = _build_state({"state_bindings": [{"name": "all", "path": "$"}]}, {"a": 1})
		self.assertEqual(state, {"all": {"a": 1}})

	def test_target_places_value_where_the_policy_reads_it(self):
		ctx = {"webhook": {"payload": {"title": "Double charged"}}}
		config = {"state_bindings": [{"name": "subject", "path": "webhook.payload.title", "target": "ticket.subject"}]}
		state = _build_state(config, ctx)
		self.assertEqual(state["ticket"]["subject"], "Double charged")
		self.assertEqual(state["subject"], "Double charged")
		self.assertNotIn("webhook", state)

	def test_target_overrides_a_context_value_at_the_same_path(self):
		ctx = {"ticket": {"subject": "old"}, "other": "new"}
		config = {"state_bindings": [{"name": "subject", "path": "other", "target": "ticket.subject"}]}
		self.assertEqual(_build_state(config, ctx)["ticket"]["subject"], "new")
