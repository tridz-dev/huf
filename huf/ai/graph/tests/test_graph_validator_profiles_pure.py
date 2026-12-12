# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""T0 profile matrix for ``validate_graph`` that runs WITHOUT a bound site.

``test_graph_validator.test_agent_run_valid_under_flow_profile`` is skipped when no site is bound because the Flow
profile reads the node registry (installed apps' hooks) and ``Agent Settings.flow_parallel_enabled``. Here both are
stubbed, so the Procedure/Flow split, the parallel gate and authoring edge cases are guarded on every run.

Run with:
  python -m pytest huf/ai/graph/tests/test_graph_validator_profiles_pure.py
"""

import unittest
from contextlib import contextmanager
from unittest.mock import patch

from huf.ai.graph.tests.test_graph_validator import _contract, _graph, _node, _validate

_REGISTRY = "huf.ai.flow.catalog.node_registry.registered_types"
_REGISTERED = "huf.ai.graph.validation.step_checks.registered_node_types"
_FLAG = "huf.ai.flow.parallel.safety.parallel_enabled"


@contextmanager
def _site_free(flag=False):
	with patch(_REGISTRY, return_value={}), patch(_REGISTERED, return_value=frozenset()), patch(
		_FLAG, return_value=flag
	):
		yield


def _check(graph, profile="procedure", flag=False):
	with _site_free(flag):
		return _validate(graph, profile)


def _codes(result):
	return [e.code for e in result.errors]


def _agent_graph(profile):
	nodes = [
		_node("ask", "agent.run", {"agent": "a", "prompt": "p"}, next_="emit"),
		_node("emit", "output", {"value": {}}),
	]
	return _graph(nodes, "ask", profile=profile)


def _parallel_graph(profile, member_type="transform", member_cfg=None):
	cfg = member_cfg if member_cfg is not None else {"op": "coalesce", "input": {"values": [1]}}
	nodes = [
		_node("fan", "parallel", {"branches": [["a"], ["b"]], "join": "all"}, next_="emit"),
		_node("a", member_type, cfg),
		_node("b", "transform", {"op": "coalesce", "input": {"values": [2]}}),
		_node("emit", "output", {"value": {}}),
	]
	return _graph(nodes, "fan", profile=profile)


class TestProfileSplit(unittest.TestCase):
	def test_flow_only_node_rejected_under_procedure(self):
		result = _check(_agent_graph("procedure"), "procedure")
		self.assertFalse(result.ok)
		self.assertEqual(result.errors[0].node_id, "ask")
		self.assertIn("agent.run", result.errors[0].message)

	def test_same_node_valid_under_flow(self):
		result = _check(_agent_graph("flow"), "flow")
		self.assertTrue(result.ok, [str(e) for e in result.errors])

	def test_profile_arg_wins_but_document_profile_must_agree(self):
		# The document's own ``profile`` is informational for selection, yet the schema pins it to the profile asked for.
		for doc_profile, asked in (("procedure", "flow"), ("flow", "procedure")):
			result = _check(_agent_graph(doc_profile), asked)
			self.assertFalse(result.ok)
			self.assertTrue(any(e.field == "profile" for e in result.errors), asked)

	def test_unknown_profile_is_a_clear_result_not_an_exception(self):
		for bad in ("bogus", "", "Flow", None):
			result = _check(_agent_graph("flow"), bad)
			self.assertFalse(result.ok)
			self.assertEqual(_codes(result), ["UNKNOWN_PROFILE"], repr(bad))
			self.assertIn("flow", result.errors[0].message)

	def test_non_dict_graph(self):
		for bad in (None, [], "x", 3):
			self.assertEqual(_codes(_check(bad)), ["NOT_AN_OBJECT"], repr(bad))

	def test_errors_are_frozen_with_stable_field_paths(self):
		result = _check(_agent_graph("flow"), "procedure")
		self.assertIsInstance(result.errors, tuple)
		self.assertIsNone(result.envelope)
		self.assertIn(result.errors[0].field, ("profile", "type"))


class TestParallelGate(unittest.TestCase):
	def test_procedure_always_allows_parallel(self):
		for flag in (False, True):
			self.assertTrue(_check(_parallel_graph("procedure"), "procedure", flag).ok, flag)

	def test_flow_parallel_node_needs_the_setting(self):
		off = _check(_parallel_graph("flow"), "flow", flag=False)
		self.assertFalse(off.ok)
		self.assertEqual(_codes(off), ["PROFILE_VIOLATION"])
		self.assertEqual(off.errors[0].node_id, "fan")
		on = _check(_parallel_graph("flow"), "flow", flag=True)
		self.assertTrue(on.ok, [str(e) for e in on.errors])

	def test_flow_unsafe_member_refused_when_flag_on(self):
		g = _parallel_graph("flow", "agent.run", {"agent": "a", "prompt": "p"})
		result = _check(g, "flow", flag=True)
		self.assertEqual(_codes(result), ["PARALLEL_BRANCH_UNSAFE"])
		self.assertEqual(result.errors[0].node_id, "fan")
		self.assertIn("agent.run", result.errors[0].message)

	def test_procedure_parallel_with_large_max_concurrency_valid_flow_one_refused(self):
		def graph(profile):
			g = _parallel_graph(profile)
			g["nodes"][0]["config"]["max_concurrency"] = 50
			return g

		self.assertTrue(_check(graph("procedure"), "procedure").ok)
		flow = _check(graph("flow"), "flow", flag=True)
		self.assertEqual(_codes(flow), ["PARALLEL_BRANCH_UNSAFE"])
		self.assertIn("between 1 and 10", flow.errors[0].message)

	def test_procedure_parallel_integral_float_concurrency_passes_schema_fails_check(self):
		g = _parallel_graph("procedure")
		g["nodes"][0]["config"]["max_concurrency"] = 3.0
		self.assertEqual(_codes(_check(g)), ["PARALLEL_BAD_CONCURRENCY"])

	def test_procedure_parallel_publish_rejects_bad_first_n(self):
		g = _parallel_graph("procedure")
		g["nodes"][0]["config"].update(join="first_n", first_n=3)
		self.assertEqual(_codes(_check(g)), ["PARALLEL_BAD_FIRST_N"])

	def _foreach_graph(self, profile, **extra):
		cfg = {"items": {"$from": "seed"}, "item_var": "x", "body": ["t"], "collect": {"$from": "t"},
			"max_iterations": 5, "on_item_error": "fail", **extra}
		nodes = [
			_node("seed", "transform", {"op": "coalesce", "input": {"values": [1]}}, next_="each"),
			_node("each", "foreach", cfg, next_="emit"),
			_node("t", "transform", {"op": "coalesce", "input": {"values": [1]}}),
			_node("emit", "output", {"value": {}}),
		]
		return _graph(nodes, "seed", profile=profile)

	def test_procedure_foreach_sequential_ok_parallel_mode_refused(self):
		self.assertTrue(_check(self._foreach_graph("procedure", mode="sequential")).ok)
		result = _check(self._foreach_graph("procedure", mode="parallel"), flag=True)
		self.assertEqual(_codes(result), ["PARALLEL_BRANCH_UNSAFE"])
		self.assertEqual(result.errors[0].field, "config.mode")

	def test_flow_foreach_parallel_needs_setting(self):
		g = self._foreach_graph("flow", mode="parallel")
		off = _check(g, "flow", flag=False)
		self.assertEqual(_codes(off), ["PARALLEL_DISABLED"])
		on = _check(g, "flow", flag=True)
		self.assertTrue(on.ok, [str(e) for e in on.errors])

	def test_flow_foreach_parallel_concurrency_bounds(self):
		self.assertTrue(_check(self._foreach_graph("flow", mode="parallel", max_concurrency=10), "flow", True).ok)
		for bad in (0, 11):
			result = _check(self._foreach_graph("flow", mode="parallel", max_concurrency=bad), "flow", True)
			self.assertFalse(result.ok, bad)  # schema range 1..10


def _tool_graph(cfg, *, write=False, contract=None):
	nodes = [_node("w", "tool.call", cfg, next_="emit"), _node("emit", "output", {"value": {}})]
	contract = contract or _contract(write=["ToDo"] if write else (), read=["Customer"])
	return _graph(nodes, "w", contract=contract)


class TestToolCallAuthoring(unittest.TestCase):
	READ = {"tool_id": "erpnext.get_customer", "input": {}}
	WRITE = {"tool_id": "erpnext.create_todo", "input": {}}

	def test_fail_on_tool_error_must_be_boolean(self):
		for bad in ("no", 0, 1, None, []):
			result = _check(_tool_graph({**self.READ, "fail_on_tool_error": bad}))
			self.assertFalse(result.ok, repr(bad))
			self.assertTrue(any(e.field == "config.fail_on_tool_error" for e in result.errors), repr(bad))
		for ok in (True, False):
			self.assertTrue(_check(_tool_graph({**self.READ, "fail_on_tool_error": ok})).ok, ok)

	def test_on_compensate_shape(self):
		base = {**self.WRITE, "recovery": "compensate"}
		good = {**base, "on_compensate": {"tool_id": "erpnext.create_todo", "input": {}}}
		self.assertTrue(_check(_tool_graph(good, write=True)).ok)
		missing = {**base, "on_compensate": {"input": {}}}
		extra = {**base, "on_compensate": {"tool_id": "erpnext.create_todo", "input": {}, "extra": 1}}
		dynamic = {**base, "on_compensate": {"tool_id": {"$from": "w"}, "input": {}}}
		for bad in (missing, extra, dynamic):
			result = _check(_tool_graph(bad, write=True))
			self.assertFalse(result.ok)
			self.assertTrue(all(e.code == "SCHEMA" for e in result.errors))
			self.assertTrue(any(e.field.startswith("config.on_compensate") for e in result.errors))

	def test_recovery_enum(self):
		for ok in ("retry", "resume", "abort", "compensate"):
			cfg = {**self.WRITE, "recovery": ok}
			if ok == "compensate":
				cfg["on_compensate"] = {"tool_id": "erpnext.create_todo", "input": {}}
			self.assertTrue(_check(_tool_graph(cfg, write=True)).ok, ok)
		self.assertFalse(_check(_tool_graph({**self.WRITE, "recovery": "zzz"}, write=True)).ok)

	def test_idempotency_key_is_not_a_node_setting(self):
		# It travels in ``input`` (read at run time), never as a sibling of ``input``.
		result = _check(_tool_graph({**self.WRITE, "idempotency_key": "k"}, write=True))
		self.assertFalse(result.ok)

	def test_write_node_without_recovery_or_key_still_publishes_characterisation(self):
		# Characterisation of a gap, not an endorsement: publish accepts a write step that the runtime will
		# always refuse (no idempotency_key / no recovery). See test_procedure_runtime_edges for the run-time half.
		self.assertTrue(_check(_tool_graph(self.WRITE, write=True)).ok)

	def test_write_undeclared_in_envelope_rejected(self):
		result = _check(_tool_graph(self.WRITE, write=False))
		self.assertEqual(_codes(result), ["ENVELOPE_UNDER_DECLARED"])


def _validate_graph(expr):
	nodes = [
		_node("r", "tool.call", {"tool_id": "erpnext.get_customer", "input": {}}, next_="v"),
		_node("v", "validate", {"assertions": [{"expression": expr, "code": "C", "message": "m"}]}, next_="emit"),
		_node("emit", "output", {"value": {}}),
	]
	return _graph(nodes, "r", contract=_contract(read=["Customer"]))


class TestExpressionsAndReferences(unittest.TestCase):
	def test_validate_expression_attribute_and_call_rejected(self):
		for expr in ("r.a > 0", "r.a.b == 1", "len(r) > 0", "r.get('a') == 1"):
			result = _check(_validate_graph(expr))
			self.assertEqual(_codes(result), ["BAD_EXPRESSION"], expr)
			self.assertEqual(result.errors[0].node_id, "v")
			self.assertEqual(result.errors[0].field, "config.assertions[0].expression")

	def test_validate_expression_subscript_and_input_ok(self):
		for expr in ('r["a"] > 0', 'input["x"] == 1', "1 == 1"):
			self.assertTrue(_check(_validate_graph(expr)).ok, expr)

	def test_from_bare_node_id_and_dotted_path_both_resolve(self):
		for ref in ("r", "r.result", "r.rows"):
			nodes = [
				_node("r", "tool.call", {"tool_id": "erpnext.get_customer", "input": {}}, next_="emit"),
				_node("emit", "output", {"value": {"$from": ref}}),
			]
			g = _graph(nodes, "r", contract=_contract(read=["Customer"]))
			self.assertTrue(_check(g).ok, ref)

	def test_from_unknown_node_is_dangling(self):
		for ref in ("nosuch", "nosuch.x"):
			nodes = [_node("emit", "output", {"value": {"$from": ref}})]
			result = _check(_graph(nodes, "emit"))
			self.assertEqual(_codes(result), ["DANGLING_REFERENCE"], ref)
			self.assertEqual(result.errors[0].node_id, "emit")


class TestLimitsBoundary(unittest.TestCase):
	def _limits(self, n):
		limits = dict(max_nodes=50, max_rows=10, max_output_bytes=1000, max_parallel_calls=n,
			max_foreach_iterations=5, max_external_calls=5, max_writes=0, max_wall_time_ms=1000, fail_closed=True)
		return _graph([_node("emit", "output", {"value": {}})], "emit", contract=_contract(limits=limits))

	def test_max_parallel_calls_ceiling_is_16(self):
		self.assertTrue(_check(self._limits(16)).ok)
		over = _check(self._limits(17))
		self.assertEqual(_codes(over), ["LIMIT_EXCEEDS_POLICY"])
		self.assertEqual(over.errors[0].field, "contract.limits.max_parallel_calls")

	def test_max_parallel_calls_zero_and_negative_fail_schema(self):
		for n in (0, -1):
			result = _check(self._limits(n))
			self.assertEqual(_codes(result), ["SCHEMA"], n)
			self.assertEqual(result.errors[0].field, "contract.limits.max_parallel_calls")
