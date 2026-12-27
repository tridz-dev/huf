"""The schema stage's fast path gives exactly the answer of the full check, only faster (Q-46)."""

import copy
import json
import os
import time
import unittest
from unittest.mock import patch

from huf.ai.graph.validation import schema_fast
from huf.ai.graph.validation.flow_validation import validate_flow

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "chat_booking_flow.json")


def _flow():
	with open(FIXTURE, encoding="utf-8") as f:
		return json.load(f)


def _variants():
	base = _flow()
	yield "valid", base
	v = copy.deepcopy(base)
	v["nodes"][1]["config"].pop("key")
	yield "missing setting", v
	v = copy.deepcopy(base)
	v["nodes"][1]["config"]["bogus"] = 1
	yield "unknown setting", v
	v = copy.deepcopy(base)
	v["nodes"][2]["config"]["options"] = "not a list"
	yield "wrong type", v
	v = copy.deepcopy(base)
	v["nodes"][3]["type"] = "no.such.step"
	yield "unknown step type", v
	v = copy.deepcopy(base)
	v["unexpected_top_level"] = True
	yield "unknown top-level key", v


def _shape(result):
	return (result.ok, [repr(e) for e in result.errors], [repr(i) for i in result.issues])


class TestSchemaFastPath(unittest.TestCase):
	def test_same_result_as_the_full_check_in_both_modes(self):
		for label, graph in _variants():
			for mode in ("draft", "publish"):
				fast = validate_flow(copy.deepcopy(graph), mode, check_people=False)
				with patch.object(schema_fast, "valid", return_value=False):
					full = validate_flow(copy.deepcopy(graph), mode, check_people=False)
				self.assertEqual(_shape(fast), _shape(full), f"{label} / {mode}")

	def test_a_valid_flow_takes_the_fast_path_and_an_invalid_one_does_not(self):
		calls = []
		real = schema_fast.valid

		def spy(*args, **kwargs):
			calls.append(real(*args, **kwargs))
			return calls[-1]

		with patch.object(schema_fast, "valid", side_effect=spy):
			validate_flow(_flow(), "publish", check_people=False)
		self.assertTrue(calls and all(calls))
		calls.clear()
		broken = _flow()
		broken["nodes"][1]["config"]["bogus"] = 1
		with patch.object(schema_fast, "valid", side_effect=spy):
			validate_flow(broken, "publish", check_people=False)
		self.assertFalse(calls[0])

	def test_it_is_faster(self):
		graph = _flow()
		validate_flow(copy.deepcopy(graph), "publish", check_people=False)  # warm the caches and imports
		start = time.perf_counter()
		for _ in range(3):
			validate_flow(copy.deepcopy(graph), "publish", check_people=False)
		fast = time.perf_counter() - start
		with patch.object(schema_fast, "valid", return_value=False):
			start = time.perf_counter()
			for _ in range(3):
				validate_flow(copy.deepcopy(graph), "publish", check_people=False)
			full = time.perf_counter() - start
		print(f"validate_flow x3: fast path {fast:.3f}s, full check {full:.3f}s")
		self.assertLess(fast, full)
