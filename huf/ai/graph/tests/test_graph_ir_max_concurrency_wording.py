# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""T0 guard on the ``max_concurrency`` contract in ``graph_ir.schema.json``.

The same setting means different things per profile: a Flow parallel node caps live branches, a Procedure
parallel node accepts the field but ignores it (branches run in order on the run's thread). Foreach has a hard
1..10 range. The wording is pinned here so schema, frontend copy and docs/procedure-parallel-nodes.md cannot
drift apart silently. Reads the schema file directly; no frappe, no site.

Run with:
  python -m pytest huf/ai/graph/tests/test_graph_ir_max_concurrency_wording.py
"""

import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

_SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "graph_ir.schema.json").read_text())


def _config_props(def_name: str) -> dict:
	"""The ``properties`` of a node def's ``config`` (found by key, so allOf nesting does not matter)."""

	def walk(obj):
		if isinstance(obj, dict):
			if "max_concurrency" in (obj.get("properties") or {}):
				return obj["properties"]
			for v in obj.values():
				found = walk(v)
				if found:
					return found
		elif isinstance(obj, list):
			for v in obj:
				found = walk(v)
				if found:
					return found
		return None

	props = walk(_SCHEMA["$defs"][def_name])
	assert props is not None, f"{def_name} has no max_concurrency property"
	return props


def _accepts(def_name: str, value) -> bool:
	sub = _config_props(def_name)["max_concurrency"]
	return Draft202012Validator(sub).is_valid(value)


class TestParallelWording(unittest.TestCase):
	def setUp(self):
		self.desc = _config_props("ParallelNode")["max_concurrency"]["description"]

	def test_names_both_profiles(self):
		self.assertIn("Flow profile", self.desc)
		self.assertIn("Procedure profile", self.desc)

	def test_procedure_profile_is_reserved_and_serial(self):
		self.assertIn("reserved, no effect today", self.desc)
		self.assertIn("one after another", self.desc)
		self.assertIn("no speed-up", self.desc)
		self.assertIn("does not change the wall time", self.desc)

	def test_flow_profile_is_a_cap(self):
		self.assertIn("cap on branches running at once", self.desc)

	def test_branches_description_is_consistent(self):
		text = _config_props("ParallelNode")["branches"]["description"]
		self.assertIn("one after another", text)
		self.assertIn("no speed-up", text)


class TestForeachWording(unittest.TestCase):
	def test_range_and_default_stated(self):
		spec = _config_props("ForeachNode")["max_concurrency"]
		self.assertEqual((spec["minimum"], spec["maximum"]), (1, 10))
		self.assertIn("default 4", spec["description"])
		self.assertIn("at most 10", spec["description"])

	def test_mode_enum_exact(self):
		mode = _config_props("ForeachNode")["mode"]
		self.assertEqual(mode["enum"], ["sequential", "parallel"])
		self.assertIn("Flow profile only", mode["description"])


class TestAcceptance(unittest.TestCase):
	def test_foreach_bounds(self):
		for ok in (1, 4, 10):
			self.assertTrue(_accepts("ForeachNode", ok), ok)
		for bad in (0, -1, 11, 99, 1.5, "x", "3", None, True, False, [1], {}):
			self.assertFalse(_accepts("ForeachNode", bad), repr(bad))

	def test_parallel_has_no_upper_bound(self):
		self.assertNotIn("maximum", _config_props("ParallelNode")["max_concurrency"])
		for ok in (1, 3, 10, 11, 1000):
			self.assertTrue(_accepts("ParallelNode", ok), ok)
		for bad in (0, -5, 2.5, "x", None, True, False):
			self.assertFalse(_accepts("ParallelNode", bad), repr(bad))

	def test_integral_float_is_a_json_integer(self):
		# JSON Schema 2020-12 treats 3.0 as an integer; the publish-time check (isinstance int) is stricter.
		self.assertTrue(_accepts("ParallelNode", 3.0))
