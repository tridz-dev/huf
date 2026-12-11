"""Unit tests for the pure draft-graph patch engine (T06-PR2a). No site needed.

Run with: python -m unittest huf.ai.flow.builder.tests.test_patch   (or bench run-tests --module ...)
"""

import copy
import unittest

from huf.ai.flow.builder import patch
from huf.ai.flow.builder.patch import PatchError, apply_ops, new_graph
from huf.ai.flow.support.node_schemas import build_node_schemas

SCHEMAS = build_node_schemas()
LIMITS = {"max_nodes": 5}


def base():
	return new_graph(LIMITS)


def code(exc_ctx):
	return exc_ctx.exception.code


class TestOps(unittest.TestCase):
	def test_build_trigger_condition_tool_output(self):
		ops = [
			{"op": "add_node", "type": "trigger.schedule", "id": "t", "config": {}},
			{"op": "set_trigger", "node_id": "t"},
			{"op": "remove_node", "node_id": "empty_trigger"},
			{"op": "add_node", "type": "condition", "id": "c", "config": {"expression": {"$from": "x"}}},
			{"op": "add_node", "type": "tool.call", "id": "tc", "config": {"tool_id": "x", "input": {}}},
			{"op": "add_node", "type": "output", "id": "o", "config": {"value": "ok"}},
			{"op": "connect", "from": "t", "to": "c"},
			{"op": "connect", "from": "c", "to": "tc", "port": "on_true"},
			{"op": "connect", "from": "c", "to": "o", "port": "on_false"},
			{"op": "connect", "from": "tc", "to": "o"},
		]
		graph, applied = apply_ops(base(), ops, SCHEMAS)
		self.assertEqual(graph["entry"], "t")
		self.assertEqual(len(applied), len(ops))
		by_id = {n["id"]: n for n in graph["nodes"]}
		self.assertEqual(by_id["c"]["config"]["on_true"], "tc")
		self.assertEqual(by_id["t"]["next"], "c")
		self.assertNotIn("empty_trigger", by_id)

	def test_input_never_mutated_and_failure_is_atomic(self):
		g = base()
		snap = copy.deepcopy(g)
		with self.assertRaises(PatchError) as ctx:
			apply_ops(
				g,
				[{"op": "add_node", "type": "output", "id": "o", "config": {"value": 1}}, {"op": "remove_node", "node_id": "nope"}],
				SCHEMAS,
			)
		self.assertEqual(g, snap)
		self.assertEqual(ctx.exception.code, "NODE_NOT_FOUND")
		self.assertEqual(ctx.exception.op_index, 1)

	def test_generated_ids_are_unique_and_valid(self):
		ops = [{"op": "add_node", "type": "tool.call"} for _ in range(3)]
		graph, applied = apply_ops(base(), ops, SCHEMAS)
		ids = [a["node_id"] for a in applied]
		self.assertEqual(ids, ["tool_call_1", "tool_call_2", "tool_call_3"])
		for i in ids:
			self.assertRegex(i, patch.NODE_ID_RE)

	def test_id_collision_and_invalid_id(self):
		with self.assertRaises(PatchError) as c:
			apply_ops(base(), [{"op": "add_node", "type": "output", "id": "empty_trigger"}], SCHEMAS)
		self.assertEqual(c.exception.code, "NODE_ID_EXISTS")
		with self.assertRaises(PatchError) as c:
			apply_ops(base(), [{"op": "add_node", "type": "output", "id": "1 bad"}], SCHEMAS)
		self.assertEqual(c.exception.code, "INVALID_NODE_ID")

	def test_unknown_type_op_and_config_key(self):
		for op, expected in (
			({"op": "add_node", "type": "nope"}, "UNKNOWN_TYPE"),
			({"op": "frobnicate"}, "UNKNOWN_OP"),
			({"op": "add_node", "type": "output", "config": {"bogus": 1}}, "UNKNOWN_CONFIG_KEY"),
		):
			with self.assertRaises(PatchError) as c:
				apply_ops(base(), [op], SCHEMAS)
			self.assertEqual(c.exception.code, expected)

	def test_forbidden_fields_and_types(self):
		cases = [
			({"op": "add_node", "type": "trigger.webhook", "config": {"secret": "x" * 40}}, "FORBIDDEN_FIELD"),
			({"op": "add_node", "type": "tool.call", "config": {"tool_id": "a", "input": {}, "approved": True}}, "FORBIDDEN_FIELD"),
			({"op": "add_node", "type": "code.run", "config": {}}, "FORBIDDEN_TYPE"),
		]
		for op, expected in cases:
			with self.assertRaises(PatchError) as c:
				apply_ops(base(), [op], SCHEMAS)
			self.assertEqual(c.exception.code, expected)

	def test_update_config_merge_and_null_removes(self):
		g, _ = apply_ops(base(), [{"op": "add_node", "type": "output", "id": "o", "config": {"value": 1}}], SCHEMAS)
		g2, _ = apply_ops(g, [{"op": "update_node_config", "node_id": "o", "config": {"value": None, "outcome": {"label": "Done"}}}], SCHEMAS)
		cfg = [n for n in g2["nodes"] if n["id"] == "o"][0]["config"]
		self.assertNotIn("value", cfg)
		self.assertEqual(cfg["outcome"]["label"], "Done")

	def test_update_forbidden_field_on_existing_webhook(self):
		g, _ = apply_ops(base(), [{"op": "add_node", "type": "trigger.webhook", "id": "w", "config": {"method": "POST"}}], SCHEMAS)
		with self.assertRaises(PatchError) as c:
			apply_ops(g, [{"op": "update_node_config", "node_id": "w", "config": {"secret": "y" * 40}}], SCHEMAS)
		self.assertEqual(c.exception.code, "FORBIDDEN_FIELD")

	def test_cannot_edit_existing_code_node(self):
		g = base()
		g["nodes"].append({"id": "cr", "type": "code.run", "config": {"code": "1", "profile": "p"}})
		with self.assertRaises(PatchError) as c:
			apply_ops(g, [{"op": "update_node_config", "node_id": "cr", "config": {"code": "2"}}], SCHEMAS)
		self.assertEqual(c.exception.code, "FORBIDDEN_TYPE")

	def test_remove_clears_pointers_and_protects_entry(self):
		g, _ = apply_ops(
			base(),
			[
				{"op": "add_node", "type": "output", "id": "o", "config": {"value": 1}},
				{"op": "connect", "from": "empty_trigger", "to": "o"},
				{"op": "add_node", "type": "condition", "id": "c", "config": {"expression": 1}},
				{"op": "connect", "from": "c", "to": "o", "port": "on_true"},
			],
			SCHEMAS,
		)
		g2, _ = apply_ops(g, [{"op": "remove_node", "node_id": "o"}], SCHEMAS)
		by_id = {n["id"]: n for n in g2["nodes"]}
		self.assertNotIn("next", by_id["empty_trigger"])
		self.assertNotIn("on_true", by_id["c"]["config"])
		with self.assertRaises(PatchError) as c:
			apply_ops(g, [{"op": "remove_node", "node_id": "empty_trigger"}], SCHEMAS)
		self.assertEqual(c.exception.code, "CANNOT_REMOVE_ENTRY")

	def test_connect_errors(self):
		g, _ = apply_ops(base(), [{"op": "add_node", "type": "condition", "id": "c", "config": {}}, {"op": "add_node", "type": "output", "id": "o", "config": {}}], SCHEMAS)
		for op, expected in (
			({"op": "connect", "from": "c", "to": "o"}, "PORT_NOT_ALLOWED"),
			({"op": "connect", "from": "c", "to": "o", "port": "zzz"}, "UNKNOWN_PORT"),
			({"op": "connect", "from": "c", "to": "c", "port": "on_true"}, "SELF_LOOP"),
			({"op": "connect", "from": "c", "to": "ghost", "port": "on_true"}, "NODE_NOT_FOUND"),
		):
			with self.assertRaises(PatchError) as ctx:
				apply_ops(g, [op], SCHEMAS)
			self.assertEqual(ctx.exception.code, expected)

	def test_error_port_and_disconnect(self):
		g, _ = apply_ops(
			base(),
			[
				{"op": "add_node", "type": "output", "id": "o", "config": {}},
				{"op": "connect", "from": "empty_trigger", "to": "o", "port": "error"},
			],
			SCHEMAS,
		)
		self.assertEqual(g["nodes"][0]["on_error"], "o")
		g, _ = apply_ops(g, [{"op": "disconnect", "from": "empty_trigger", "port": "error"}], SCHEMAS)
		self.assertNotIn("on_error", g["nodes"][0])

	def test_list_port_connect_disconnect(self):
		g, _ = apply_ops(
			base(),
			[
				{"op": "add_node", "type": "foreach", "id": "f", "config": {}},
				{"op": "add_node", "type": "output", "id": "a", "config": {}},
				{"op": "connect", "from": "f", "to": "a", "port": "body"},
				{"op": "connect", "from": "f", "to": "a", "port": "body"},
			],
			SCHEMAS,
		)
		self.assertEqual([n for n in g["nodes"] if n["id"] == "f"][0]["config"]["body"], ["a"])
		g, _ = apply_ops(g, [{"op": "disconnect", "from": "f", "port": "body", "to": "a"}], SCHEMAS)
		self.assertEqual([n for n in g["nodes"] if n["id"] == "f"][0]["config"]["body"], [])

	def test_set_trigger_requires_trigger(self):
		g, _ = apply_ops(base(), [{"op": "add_node", "type": "output", "id": "o", "config": {}}], SCHEMAS)
		with self.assertRaises(PatchError) as c:
			apply_ops(g, [{"op": "set_trigger", "node_id": "o"}], SCHEMAS)
		self.assertEqual(c.exception.code, "NOT_A_TRIGGER")

	def test_rename_updates_entry_and_references(self):
		g, _ = apply_ops(
			base(),
			[
				{"op": "add_node", "type": "output", "id": "o", "config": {}},
				{"op": "connect", "from": "empty_trigger", "to": "o"},
				{"op": "rename", "node_id": "empty_trigger", "new_id": "start"},
				{"op": "rename", "node_id": "o", "new_id": "end"},
			],
			SCHEMAS,
		)
		self.assertEqual(g["entry"], "start")
		self.assertEqual(g["nodes"][0]["next"], "end")

	def test_move_and_validation(self):
		g, _ = apply_ops(base(), [{"op": "move", "node_id": "empty_trigger", "x": 10, "y": 20.5}], SCHEMAS)
		self.assertEqual(g["nodes"][0]["_position"], {"x": 10, "y": 20.5})
		with self.assertRaises(PatchError) as c:
			apply_ops(base(), [{"op": "move", "node_id": "empty_trigger", "x": "a", "y": 1}], SCHEMAS)
		self.assertEqual(c.exception.code, "INVALID_POSITION")

	def test_op_count_limits(self):
		with self.assertRaises(PatchError) as c:
			apply_ops(base(), [], SCHEMAS)
		self.assertEqual(c.exception.code, "NO_OPS")
		with self.assertRaises(PatchError) as c:
			apply_ops(base(), [{"op": "move", "node_id": "empty_trigger", "x": 1, "y": 1}] * (patch.MAX_OPS + 1), SCHEMAS)
		self.assertEqual(c.exception.code, "TOO_MANY_OPS")


class TestSchemaContract(unittest.TestCase):
	"""Every step type the editor advertises must be addable and every node-id port connectable."""

	def test_every_advertised_type_is_addable_or_explicitly_forbidden(self):
		for node_type in SCHEMAS:
			ops = [{"op": "add_node", "type": node_type, "id": "n1", "config": {}}]
			if node_type in patch.FORBIDDEN_TYPES:
				with self.assertRaises(PatchError):
					apply_ops(base(), ops, SCHEMAS)
				continue
			graph, _ = apply_ops(base(), ops, SCHEMAS)
			self.assertEqual(graph["nodes"][-1]["type"], node_type)

	def test_every_node_id_port_is_connectable(self):
		for node_type in SCHEMAS:
			if node_type in patch.FORBIDDEN_TYPES:
				continue
			for port, kind in patch.node_id_ports(SCHEMAS, node_type).items():
				graph, _ = apply_ops(
					base(),
					[
						{"op": "add_node", "type": node_type, "id": "a", "config": {}},
						{"op": "add_node", "type": "output", "id": "b", "config": {}},
						{"op": "connect", "from": "a", "to": "b", "port": port},
					],
					SCHEMAS,
				)
				value = [n for n in graph["nodes"] if n["id"] == "a"][0]["config"][port]
				self.assertEqual(value, ["b"] if kind == "list" else "b", f"{node_type}.{port}")

	def test_every_config_key_is_accepted(self):
		for node_type in SCHEMAS:
			if node_type in patch.FORBIDDEN_TYPES:
				continue
			blocked = patch._forbidden_fields(node_type)
			for key in patch._config_props(SCHEMAS, node_type):
				if key in blocked:
					continue
				apply_ops(base(), [{"op": "add_node", "type": node_type, "config": {key: None}}], SCHEMAS)


if __name__ == "__main__":
	unittest.main()


class TestStringifiedOps(unittest.TestCase):
	OP = {"op": "add_node", "type": "output", "id": "o", "config": {"value": "ok"}}

	def test_json_string_items_are_parsed(self):
		import json

		graph, applied = apply_ops(base(), [json.dumps(self.OP)], SCHEMAS)
		self.assertEqual(applied[0]["op"], "add_node")
		self.assertTrue(any(n["id"] == "o" for n in graph["nodes"]))

	def test_single_json_string_for_whole_list(self):
		import json

		graph, _ = apply_ops(base(), json.dumps([self.OP]), SCHEMAS)
		self.assertTrue(any(n["id"] == "o" for n in graph["nodes"]))

	def test_unparseable_item_gives_clear_error_with_index(self):
		with self.assertRaises(PatchError) as ctx:
			apply_ops(base(), [self.OP, "not json"], SCHEMAS)
		self.assertEqual(code(ctx), "INVALID_OP")
		self.assertEqual(ctx.exception.op_index, 1)
		self.assertIn("not valid JSON", str(ctx.exception))

	def test_unparseable_list_string_is_invalid_op(self):
		with self.assertRaises(PatchError) as ctx:
			apply_ops(base(), "{broken", SCHEMAS)
		self.assertEqual(code(ctx), "INVALID_OP")

	def test_non_object_json_item_still_invalid(self):
		with self.assertRaises(PatchError) as ctx:
			apply_ops(base(), ["42"], SCHEMAS)
		self.assertEqual(code(ctx), "INVALID_OP")


class TestTriggerAlias(unittest.TestCase):
	def _graph(self):
		graph, _ = apply_ops(
			base(),
			[{"op": "set_trigger", "kind": "schedule", "config": {"cron": "0 9 * * *"}, "id": "trigger_schedule_1"}],
			SCHEMAS,
		)
		return graph

	def test_trigger_alias_connects_from_the_real_trigger_step(self):
		graph, _ = apply_ops(
			self._graph(),
			[
				{"op": "add_node", "type": "output", "id": "end", "config": {}},
				{"op": "connect", "from": "trigger", "to": "end"},
			],
			SCHEMAS,
		)
		node = next(n for n in graph["nodes"] if n["id"] == "trigger_schedule_1")
		self.assertEqual(node["next"], "end")

	def test_a_real_step_named_trigger_wins_over_the_alias(self):
		graph, _ = apply_ops(base(), [{"op": "add_node", "type": "output", "id": "trigger", "config": {}}], SCHEMAS)
		self.assertEqual(patch._find(graph, "trigger")["type"], "output")

	def test_unknown_step_lists_the_real_ids(self):
		with self.assertRaises(PatchError) as ctx:
			apply_ops(self._graph(), [{"op": "connect", "from": "nope", "to": "trigger_schedule_1"}], SCHEMAS)
		self.assertEqual(code(ctx), "NODE_NOT_FOUND")
		self.assertIn("Did you mean one of: trigger_schedule_1", ctx.exception.message)
