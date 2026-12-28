"""The schema fast path answers once per graph per request (WF-HUF-UP2: about 77% of a Flow apply, 8 checks per Flow)."""

import copy
import unittest
from unittest.mock import patch

import frappe

from huf.ai.graph.tests.test_schema_fast_path import _flow, _shape, _variants
from huf.ai.graph.validation import schema_fast
from huf.ai.graph.validation.flow_validation import validate_flow


class TestSchemaRequestMemo(unittest.TestCase):
	def setUp(self):
		self._reset()
		self.addCleanup(self._reset)

	def _reset(self):
		if hasattr(frappe.local, schema_fast._MEMO_ATTR):
			delattr(frappe.local, schema_fast._MEMO_ATTR)

	def _count(self):
		calls = []
		real = schema_fast._valid

		def spy(*args):
			calls.append(1)
			return real(*args)

		return calls, patch.object(schema_fast, "_valid", side_effect=spy)

	def test_one_check_per_graph_in_both_modes(self):
		calls, spy = self._count()
		graph = _flow()
		with spy:
			for _ in range(4):
				for mode in ("draft", "publish"):
					self.assertTrue(validate_flow(copy.deepcopy(graph), mode, check_people=False).ok)
		self.assertEqual(len(calls), 1)

	def test_a_changed_graph_is_checked_again(self):
		calls, spy = self._count()
		graph = _flow()
		with spy:
			validate_flow(graph, "publish", check_people=False)
			graph["nodes"][1]["config"]["bogus"] = 1
			self.assertFalse(validate_flow(graph, "publish", check_people=False).ok)
			validate_flow(graph, "publish", check_people=False)
		self.assertEqual(len(calls), 2)

	def test_same_results_with_and_without_the_memo(self):
		for label, graph in _variants():
			for mode in ("draft", "publish"):
				self._reset()
				first = _shape(validate_flow(copy.deepcopy(graph), mode, check_people=False))
				again = _shape(validate_flow(copy.deepcopy(graph), mode, check_people=False))  # answered from the memo
				with patch.object(schema_fast, "_request_memo", return_value=None):
					plain = _shape(validate_flow(copy.deepcopy(graph), mode, check_people=False))
				self.assertEqual(first, again, f"{label} / {mode}")
				self.assertEqual(first, plain, f"{label} / {mode}")

	def test_nothing_is_kept_beyond_the_request_and_the_memo_is_bounded(self):
		validate_flow(_flow(), "publish", check_people=False)
		self.assertEqual(len(getattr(frappe.local, schema_fast._MEMO_ATTR)), 1)
		self._reset()  # what frappe.init's release_local does at the start of every request and job
		calls, spy = self._count()
		with spy:
			validate_flow(_flow(), "publish", check_people=False)
		self.assertEqual(len(calls), 1)
		memo = getattr(frappe.local, schema_fast._MEMO_ATTR)
		for i in range(schema_fast._MEMO_MAX + 5):
			memo[("x", str(i))] = True
			schema_fast._request_memo()
		self.assertLessEqual(len(getattr(frappe.local, schema_fast._MEMO_ATTR)), schema_fast._MEMO_MAX)
