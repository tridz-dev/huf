"""T02-PR22: linear Flow graph -> Knowledge Pipeline Stage rows (pure) and the generated Flow node types."""

import json
import unittest

from huf.ai.knowledge.pipeline.flow_compile import (
	STAGE_PREFIX,
	TRIGGER_TYPE,
	FlowCompileError,
	compile_flow_to_stage_rows,
)


def _graph(*nodes):
	return {"entry": nodes[0]["id"] if nodes else None, "nodes": list(nodes)}


def _trigger(nxt=None, id="t"):
	return {"id": id, "type": TRIGGER_TYPE, "config": {}, "next": nxt}


def _stage(id, name, nxt=None, **config):
	return {"id": id, "type": STAGE_PREFIX + name, "config": config, "next": nxt}


class TestCompile(unittest.TestCase):
	def test_linear_chain(self):
		rows = compile_flow_to_stage_rows(
			_graph(_trigger("a"), _stage("a", "normalize_whitespace", "b"), _stage("b", "noop", None, on_error="skip", label="x"))
		)
		self.assertEqual([r["stage"] for r in rows], ["normalize_whitespace", "noop"])
		self.assertEqual(rows[1]["on_error"], "skip")
		self.assertEqual(json.loads(rows[1]["config"]), {"label": "x"})
		self.assertEqual(rows[0]["enabled"], 1)

	def test_disabled_stage(self):
		rows = compile_flow_to_stage_rows(_graph(_trigger("a"), _stage("a", "noop", enabled=False)))
		self.assertEqual(rows[0]["enabled"], 0)

	def test_empty_chain(self):
		self.assertEqual(compile_flow_to_stage_rows(_graph(_trigger())), [])

	def test_no_or_many_triggers(self):
		with self.assertRaises(FlowCompileError):
			compile_flow_to_stage_rows(_graph(_stage("a", "noop")))
		with self.assertRaises(FlowCompileError):
			compile_flow_to_stage_rows(_graph(_trigger("a"), _trigger(None, "t2"), _stage("a", "noop")))

	def test_branch_rejected(self):
		g = _graph(_trigger("a"), {**_stage("a", "noop"), "next": ["b", "c"]}, _stage("b", "noop"), _stage("c", "noop"))
		with self.assertRaisesRegex(FlowCompileError, "branches"):
			compile_flow_to_stage_rows(g)

	def test_orphan_rejected(self):
		with self.assertRaisesRegex(FlowCompileError, "not on the pipeline path"):
			compile_flow_to_stage_rows(_graph(_trigger("a"), _stage("a", "noop"), _stage("z", "noop")))

	def test_cycle_rejected(self):
		with self.assertRaisesRegex(FlowCompileError, "loops"):
			compile_flow_to_stage_rows(_graph(_trigger("a"), _stage("a", "noop", "a")))

	def test_dangling_next(self):
		with self.assertRaisesRegex(FlowCompileError, "not in the flow"):
			compile_flow_to_stage_rows(_graph(_trigger("a"), _stage("a", "noop", "gone")))

	def test_non_stage_node(self):
		g = _graph(_trigger("a"), {"id": "a", "type": "condition", "config": {}})
		with self.assertRaisesRegex(FlowCompileError, "not an ingestion stage"):
			compile_flow_to_stage_rows(g)

	def test_unknown_stage_and_bad_config(self):
		with self.assertRaisesRegex(FlowCompileError, "not available"):
			compile_flow_to_stage_rows(_graph(_trigger("a"), _stage("a", "nope")))
		with self.assertRaisesRegex(FlowCompileError, "unknown config"):
			compile_flow_to_stage_rows(_graph(_trigger("a"), _stage("a", "noop", bogus=1)))
		with self.assertRaisesRegex(FlowCompileError, "on error"):
			compile_flow_to_stage_rows(_graph(_trigger("a"), _stage("a", "noop", on_error="explode")))

	def test_rows_resolve_in_runner(self):
		from huf.ai.knowledge.pipeline.runner import resolve_stages

		rows = compile_flow_to_stage_rows(_graph(_trigger("a"), _stage("a", "noop", label="q")))
		self.assertEqual(resolve_stages(rows)[0]["config"], {"label": "q"})

	def test_indexer_has_no_flow_dependency(self):
		import importlib.util

		for mod in ("flow_compile", "runner", "registry"):
			spec = importlib.util.find_spec(f"huf.ai.knowledge.pipeline.{mod}")
			self.assertNotRegex(open(spec.origin).read(), r"(?m)^\s*(from|import) huf\.ai\.flow")
