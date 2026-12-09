"""Wrapper tool-call linkage and cache-hit marker for bound procedures (round 9, finding 8)."""

import json
import unittest
from types import SimpleNamespace

from huf.ai.graph.procedure_binding import procedure_run_from_tool_result
from huf.ai.graph.procedure_runtime import stamp_cache_hit


class WrapperLinkage(unittest.TestCase):
	def test_dict_and_json_string_results(self):
		res = {"ok": True, "run": "AGPR-00001"}
		self.assertEqual(procedure_run_from_tool_result("procedure__x", res), "AGPR-00001")
		self.assertEqual(procedure_run_from_tool_result("procedure__x", json.dumps(res)), "AGPR-00001")

	def test_other_tools_and_bad_results_ignored(self):
		self.assertIsNone(procedure_run_from_tool_result("qa_list_todos", {"run": "AGPR-1"}))
		self.assertIsNone(procedure_run_from_tool_result("procedure__x", "not json"))
		self.assertIsNone(procedure_run_from_tool_result("procedure__x", {"run": None}))


class CacheHit(unittest.TestCase):
	def test_cache_hit_is_marked_and_timed(self):
		run = SimpleNamespace(status="Queued", started_at=None, completed_at=None, intermediate_outputs=None)
		stamp_cache_hit(run, "T")
		self.assertEqual((run.status, run.started_at, run.completed_at), ("Completed", "T", "T"))
		self.assertTrue(json.loads(run.intermediate_outputs)["__cache_hit__"])
