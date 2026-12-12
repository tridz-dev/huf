"""Changing a flow's trigger never duplicates it: same kind updates in place, another kind replaces, add_trigger adds.

Also: a trigger with nothing after it is a publish problem, several connected triggers are valid (the engine
starts a run from the trigger that fired), and the diff shows an in-place change as changed, not added.

Run with: bench --site <site> run-tests --app huf --module huf.ai.flow.builder.tests.test_trigger_in_place
"""

import unittest

from huf.ai.flow.builder import trigger_ops
from huf.ai.flow.builder.patch import PatchError, apply_ops, new_graph
from huf.ai.flow.support.node_schemas import build_node_schemas
from huf.ai.flow.versions.diff import diff_graphs

SCHEMAS = build_node_schemas()
SET9 = {"op": "set_trigger", "kind": "schedule", "config": {"cron": "0 9 * * *", "time_zone": "Asia/Kolkata"}}


def flow(trigger_kind="schedule", config=None):
	"""A started flow: a trigger wired to ``send_morning`` and then an End step."""
	graph = new_graph({"max_nodes": 5})
	op = {"op": "set_trigger", "kind": trigger_kind, "config": config if config is not None else SET9["config"]}
	graph, _ = apply_ops(graph, [op, {"op": "add_node", "type": "output", "id": "send_morning", "config": {"value": "hi"}}], SCHEMAS)
	trigger_ops.wire_first_step(graph, graph["entry"])
	return graph


def triggers(graph):
	return [n for n in graph["nodes"] if n["type"].startswith("trigger.")]


class TestSetTriggerInPlace(unittest.TestCase):
	def test_same_kind_updates_config_keeps_id_and_connection(self):
		before = flow()
		old = triggers(before)[0]
		after, applied = apply_ops(before, [{"op": "set_trigger", "kind": "schedule", "config": {"cron": "0 8 * * *"}}], SCHEMAS)
		self.assertEqual(len(triggers(after)), 1)
		new = triggers(after)[0]
		self.assertEqual(new["id"], old["id"])
		self.assertEqual(new["next"], "send_morning")
		self.assertEqual(new["config"], {"cron": "0 8 * * *", "time_zone": "Asia/Kolkata"})  # time zone kept, cron replaced
		self.assertEqual(after["entry"], old["id"])
		self.assertEqual(applied[0]["action"], "updated")
		self.assertEqual(before["nodes"][0]["config"]["cron"], "0 9 * * *")  # input untouched

	def test_same_kind_null_removes_a_key_and_bad_cron_is_refused(self):
		after, _ = apply_ops(flow(), [{"op": "set_trigger", "kind": "schedule", "config": {"time_zone": None}}], SCHEMAS)
		self.assertEqual(triggers(after)[0]["config"], {"cron": "0 9 * * *"})
		with self.assertRaises(PatchError) as ctx:
			apply_ops(flow(), [{"op": "set_trigger", "kind": "schedule", "config": {"cron": "nope"}}], SCHEMAS)
		self.assertEqual(ctx.exception.code, "INVALID_SCHEDULE")

	def test_repeating_the_same_op_is_idempotent(self):
		once, _ = apply_ops(flow(), [SET9], SCHEMAS)
		twice, _ = apply_ops(once, [SET9, SET9], SCHEMAS)
		self.assertEqual(once, twice)

	def test_different_kind_replaces_and_rewires(self):
		before = flow()
		old = triggers(before)[0]
		after, applied = apply_ops(before, [{"op": "set_trigger", "kind": "webhook", "config": {"method": "POST"}}], SCHEMAS)
		self.assertEqual([t["type"] for t in triggers(after)], ["trigger.webhook"])
		new = triggers(after)[0]
		self.assertNotIn(old["id"], [n["id"] for n in after["nodes"]])
		self.assertEqual(new["next"], "send_morning")
		self.assertEqual(after["entry"], new["id"])
		self.assertEqual((applied[0]["action"], applied[0]["replaced"]), ("replaced", old["id"]))

	def test_never_two_triggers_from_set_trigger(self):
		graph = flow()
		for kind, config in (("schedule", {"cron": "0 8 * * *"}), ("webhook", {"method": "POST"}), ("schedule", {"cron": "0 7 * * *"})):
			graph, _ = apply_ops(graph, [{"op": "set_trigger", "kind": kind, "config": config}], SCHEMAS)
			self.assertEqual(len(triggers(graph)), 1)

	def test_several_triggers_need_a_target(self):
		graph, _ = apply_ops(flow(), [{"op": "add_trigger", "kind": "webhook", "config": {"method": "POST"}}], SCHEMAS)
		with self.assertRaises(PatchError) as ctx:
			apply_ops(graph, [{"op": "set_trigger", "kind": "doc-event", "config": {"doctype": "ToDo", "event": "after_insert"}}], SCHEMAS)
		self.assertEqual(ctx.exception.code, "AMBIGUOUS_TRIGGER")
		same, _ = apply_ops(graph, [{"op": "set_trigger", "kind": "schedule", "config": {"cron": "0 8 * * *"}}], SCHEMAS)
		self.assertEqual(len(triggers(same)), 2)  # one schedule exists, so it is the target
		self.assertEqual([t["config"].get("cron") for t in triggers(same) if t["type"] == "trigger.schedule"], ["0 8 * * *"])

	def test_add_trigger_adds_a_connected_second_trigger(self):
		after, applied = apply_ops(flow(), [{"op": "add_trigger", "kind": "webhook", "config": {"method": "POST"}}], SCHEMAS)
		self.assertEqual(len(triggers(after)), 2)
		self.assertEqual(applied[0]["op"], "add_trigger")
		self.assertTrue(all(t["next"] == "send_morning" for t in triggers(after)))
		self.assertEqual(len(after["entry"]), 2)

	def test_first_trigger_replaces_the_placeholder(self):
		after, applied = apply_ops(new_graph({"max_nodes": 5}), [SET9], SCHEMAS)
		self.assertEqual([n["type"] for n in after["nodes"]], ["trigger.schedule"])
		self.assertEqual(applied[0]["action"], "created")


class TestDiffCounts(unittest.TestCase):
	def test_in_place_change_is_changed_not_added(self):
		before = flow()
		after, _ = apply_ops(before, [{"op": "set_trigger", "kind": "schedule", "config": {"cron": "0 8 * * *"}}], SCHEMAS)
		diff = diff_graphs(before, after)
		self.assertEqual(diff["added"], [])
		self.assertEqual(diff["removed"], [])
		self.assertEqual([c["id"] for c in diff["changed"]], [triggers(before)[0]["id"]])

	def test_replace_is_one_removed_and_one_added(self):
		before = flow()
		after, _ = apply_ops(before, [{"op": "set_trigger", "kind": "webhook", "config": {"method": "POST"}}], SCHEMAS)
		diff = diff_graphs(before, after)
		self.assertEqual((diff["summary"]["added"], diff["summary"]["removed"]), (1, 1))
