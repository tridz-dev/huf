# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Pure tests for the flow version diff and snapshot helpers (no database)."""

import copy
import unittest

from huf.ai.flow.versions.diff import diff_graphs

BASE = {
	"schema_version": "1.0.0",
	"entry": ["t"],
	"nodes": [
		{"id": "t", "type": "trigger.webhook", "config": {"method": "POST"}, "next": "o"},
		{"id": "o", "type": "output", "config": {"value": "a"}},
	],
}


class TestDiffGraphs(unittest.TestCase):
	def test_identical(self):
		d = diff_graphs(BASE, copy.deepcopy(BASE))
		self.assertTrue(d["identical"])
		self.assertEqual(d["summary"], {"added": 0, "removed": 0, "changed": 0, "meta": 0})

	def test_added_removed_changed(self):
		after = copy.deepcopy(BASE)
		after["nodes"][1]["config"]["value"] = "b"
		after["nodes"].append({"id": "x", "type": "output", "config": {}})
		before = copy.deepcopy(BASE)
		before["nodes"].append({"id": "gone", "type": "output", "config": {}})
		d = diff_graphs(before, after)
		self.assertEqual([n["id"] for n in d["added"]], ["x"])
		self.assertEqual([n["id"] for n in d["removed"]], ["gone"])
		self.assertEqual(d["changed"][0]["id"], "o")
		self.assertEqual(d["changed"][0]["fields"], ["config.value"])
		self.assertFalse(d["identical"])

	def test_meta_changes_and_garbage_input(self):
		after = copy.deepcopy(BASE)
		after["entry"] = ["o"]
		self.assertEqual(diff_graphs(BASE, after)["meta_changed"], ["entry"])
		self.assertTrue(diff_graphs(None, {})["identical"])

	def test_nodes_as_dict(self):
		a = {"nodes": {"t": {"type": "output", "config": {"v": 1}}}}
		b = {"nodes": {"t": {"type": "output", "config": {"v": 2}}}}
		self.assertEqual(diff_graphs(a, b)["changed"][0]["fields"], ["config.v"])
