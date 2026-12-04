"""Unit tests for trigger kinds and the trigger-creating ``set_trigger`` operation. No site data needed.

Run with: bench --site <site> run-tests --app huf --module huf.ai.flow.builder.tests.test_trigger_ops
"""

import unittest

from huf.ai.flow.builder import trigger_catalog, trigger_ops
from huf.ai.flow.builder.patch import PatchError, apply_ops, new_graph
from huf.ai.flow.support.node_schemas import build_node_schemas

SCHEMAS = build_node_schemas()


def base():
	return new_graph({"max_nodes": 5})


class TestTriggerCatalog(unittest.TestCase):
	def test_every_kind_is_a_real_schema_type(self):
		for kind, spec in trigger_catalog.TRIGGER_KINDS.items():
			self.assertIn(spec["type"], SCHEMAS, kind)
			self.assertEqual(SCHEMAS[spec["type"]]["category"], "trigger")

	def test_engine_trigger_types_are_all_listed(self):
		from huf.ai.flow.engine import TRIGGER_NODE_TYPES

		wanted = set()
		for value in TRIGGER_NODE_TYPES.values():
			wanted.update(value if isinstance(value, tuple) else (value,))
		self.assertLessEqual(wanted, set(trigger_catalog.valid_trigger_types()))

	def test_examples_are_valid_settings(self):
		for kind, spec in trigger_catalog.TRIGGER_KINDS.items():
			known = {f["name"] for f in SCHEMAS[spec["type"]]["config_schema"]} | {f["name"] for f in spec.get("fields", [])}
			self.assertLessEqual(set(spec["example"]), known, kind)

	def test_resolve(self):
		self.assertEqual(trigger_catalog.resolve_trigger_type("schedule"), "trigger.schedule")
		self.assertEqual(trigger_catalog.resolve_trigger_type("Cron"), "trigger.schedule")
		self.assertEqual(trigger_catalog.resolve_trigger_type("trigger.webhook"), "trigger.webhook")
		self.assertEqual(trigger_catalog.resolve_trigger_type("doc_event"), "trigger.doc-event")
		for bad in ("manual", "trigger.unset", "nonsense", None, ""):
			self.assertIsNone(trigger_catalog.resolve_trigger_type(bad))

	def test_extras_mark_triggers_and_ports(self):
		extras = trigger_catalog.trigger_extras("trigger.schedule")
		self.assertTrue(extras["is_trigger"])
		self.assertEqual(extras["trigger_kind"], "schedule")
		self.assertEqual(extras["output_ports"], ["next", "error"])
		self.assertFalse(trigger_catalog.trigger_extras("output")["is_trigger"])


class TestSetTriggerKind(unittest.TestCase):
	def test_schedule_replaces_placeholder_and_keeps_next(self):
		graph = base()
		graph["nodes"][0]["next"] = None
		graph, applied = apply_ops(
			graph,
			[{"op": "set_trigger", "kind": "schedule", "config": {"cron": "0 9 * * 1-5", "time_zone": "Asia/Kolkata"}}],
			SCHEMAS,
		)
		self.assertEqual([n["type"] for n in graph["nodes"]], ["trigger.schedule"])
		node = graph["nodes"][0]
		self.assertEqual(graph["entry"], node["id"])
		self.assertEqual(node["config"], {"cron": "0 9 * * 1-5", "time_zone": "Asia/Kolkata"})
		self.assertEqual(applied[0]["type"], "trigger.schedule")

	def test_type_key_and_alias_work(self):
		graph, _ = apply_ops(base(), [{"op": "set_trigger", "type": "cron", "config": {"cron": "*/15 * * * *"}}], SCHEMAS)
		self.assertEqual(graph["nodes"][0]["type"], "trigger.schedule")

	def test_webhook_secret_still_refused(self):
		with self.assertRaises(PatchError) as ctx:
			apply_ops(base(), [{"op": "set_trigger", "kind": "webhook", "config": {"method": "POST", "secret": "s" * 40}}], SCHEMAS)
		self.assertEqual(ctx.exception.code, "FORBIDDEN_FIELD")

	def test_bad_cron_and_time_zone_are_errors(self):
		for config in ({"cron": "every day"}, {"cron": "61 * * * *"}, {"cron": "0 9 * * *", "time_zone": "Mars/Base"}):
			with self.assertRaises(PatchError) as ctx:
				apply_ops(base(), [{"op": "set_trigger", "kind": "schedule", "config": config}], SCHEMAS)
			self.assertEqual(ctx.exception.code, "INVALID_SCHEDULE", config)

	def test_unknown_kind_lists_valid_ones(self):
		for kind in ("sunrise", "manual"):
			with self.assertRaises(PatchError) as ctx:
				apply_ops(base(), [{"op": "set_trigger", "kind": kind}], SCHEMAS)
			self.assertEqual(ctx.exception.code, "UNKNOWN_TRIGGER")
			message = ctx.exception.message
			for type_id in trigger_catalog.valid_trigger_types():
				self.assertIn(type_id, message)

	def test_old_forms_unchanged(self):
		graph, _ = apply_ops(
			base(),
			[{"op": "add_node", "type": "trigger.schedule", "id": "t", "config": {}}, {"op": "set_trigger", "node_id": "t"}],
			SCHEMAS,
		)
		self.assertEqual(graph["entry"], "t")

	def test_add_node_accepts_short_trigger_kind_and_explains_unknown(self):
		graph, applied = apply_ops(base(), [{"op": "add_node", "type": "schedule", "id": "t", "config": {}}], SCHEMAS)
		self.assertEqual(applied[0]["type"], "trigger.schedule")
		with self.assertRaises(PatchError) as ctx:
			apply_ops(base(), [{"op": "add_node", "type": "scheduler_x", "config": {}}], SCHEMAS)
		self.assertEqual(ctx.exception.code, "UNKNOWN_TYPE")
		self.assertIn("trigger.schedule", ctx.exception.message)

	def test_add_node_bad_cron_refused(self):
		with self.assertRaises(PatchError) as ctx:
			apply_ops(base(), [{"op": "add_node", "type": "trigger.schedule", "config": {"cron": "nope"}}], SCHEMAS)
		self.assertEqual(ctx.exception.code, "INVALID_SCHEDULE")

	def test_trigger_op_forms_and_wiring(self):
		self.assertEqual(trigger_ops.trigger_op("schedule"), {"op": "set_trigger", "kind": "schedule"})
		self.assertEqual(
			trigger_ops.trigger_op('{"kind": "schedule", "config": {"cron": "0 8 * * *"}}')["config"], {"cron": "0 8 * * *"}
		)
		with self.assertRaises(PatchError):
			trigger_ops.trigger_op({"config": {}})
		graph = {"nodes": [{"id": "t", "type": "trigger.schedule"}, {"id": "a", "type": "output"}]}
		trigger_ops.wire_first_step(graph, "t")
		self.assertEqual(graph["nodes"][0]["next"], "a")
