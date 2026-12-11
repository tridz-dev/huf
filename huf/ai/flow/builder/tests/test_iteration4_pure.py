"""Iteration 4 unit tests with no site data: forward ``next`` references and trigger summaries.

Run with: bench --site <site> run-tests --app huf --module huf.ai.flow.builder.tests.test_iteration4_pure
"""

import json
import unittest

from huf.ai.flow.builder.patch import PatchError, apply_ops, new_graph
from huf.ai.flow.builder.helpers.trigger_summary import trigger_summary
from huf.ai.flow.support.node_schemas import build_node_schemas
from huf.ai.tools.hub import flow_guidance

SCHEMAS = build_node_schemas()
TOOL = {"tool_id": "x", "input": {}}


def base():
	return new_graph({"max_nodes": 5})


class TestForwardNext(unittest.TestCase):
	def test_next_may_name_a_later_step(self):
		ops = [
			{"op": "add_node", "type": "tool.call", "id": "first", "config": TOOL, "next": "finish"},
			{"op": "add_node", "type": "tool.call", "id": "finish", "config": TOOL},
		]
		graph, applied = apply_ops(base(), ops, SCHEMAS)
		first = next(n for n in graph["nodes"] if n["id"] == "first")
		self.assertEqual(first["next"], "finish")
		self.assertEqual(len(applied), 2)

	def test_json_string_ops_still_accepted(self):
		ops = [
			{"op": "add_node", "type": "tool.call", "id": "a", "config": TOOL, "next": "b"},
			{"op": "add_node", "type": "tool.call", "id": "b", "config": TOOL},
		]
		for payload in (json.dumps(ops), [json.dumps(o) for o in ops]):
			graph, _ = apply_ops(base(), payload, SCHEMAS)
			self.assertEqual(next(n for n in graph["nodes"] if n["id"] == "a")["next"], "b")

	def test_target_that_never_appears_is_a_clear_error(self):
		ops = [{"op": "add_node", "type": "tool.call", "id": "a", "config": TOOL, "next": "ghost"}]
		with self.assertRaises(PatchError) as ctx:
			apply_ops(base(), ops, SCHEMAS)
		self.assertEqual(ctx.exception.code, "NODE_NOT_FOUND")
		self.assertEqual(ctx.exception.op_index, 0)
		self.assertIn("ghost", ctx.exception.message)

	def test_failed_batch_changes_nothing(self):
		graph = base()
		before = json.dumps(graph, sort_keys=True)
		with self.assertRaises(PatchError):
			apply_ops(
				graph,
				[{"op": "add_node", "type": "tool.call", "id": "a", "config": TOOL, "next": "ghost"}],
				SCHEMAS,
			)
		self.assertEqual(json.dumps(graph, sort_keys=True), before)


class TestTriggerSummary(unittest.TestCase):
	def _g(self, kind, config):
		return {"nodes": [{"id": "t", "type": kind, "config": config}]}

	def test_daily_schedule_with_zone(self):
		text = trigger_summary(
			self._g("trigger.schedule", {"cron": "0 9 * * *", "time_zone": "Asia/Kolkata"})
		)
		self.assertEqual(text, "daily at 09:00 Asia/Kolkata")

	def test_other_cron_and_other_kinds(self):
		self.assertIn("*/15 * * * *", trigger_summary(self._g("trigger.schedule", {"cron": "*/15 * * * *"})))
		self.assertIn(
			"ToDo",
			trigger_summary(self._g("trigger.doc-event", {"doctype": "ToDo", "event": "after_insert"})),
		)
		self.assertIn("webhook", trigger_summary(self._g("trigger.webhook", {})))
		self.assertIn("no trigger", trigger_summary({}))

	def test_original_message_leads_with_original_trigger(self):
		text = flow_guidance.original_message("F1", "Daily report", "daily at 09:00 Asia/Kolkata")
		self.assertTrue(text.startswith("Original still runs: daily at 09:00 Asia/Kolkata."))
		self.assertIn("until the copy is published", text)
