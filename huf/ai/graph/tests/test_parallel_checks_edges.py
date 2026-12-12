# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""T0 edge cases for the pure parallel publish checks (``check_parallel_nodes`` / ``check_parallel_mode``).

No site: the Flow parallel setting is patched at ``safety.parallel_enabled``.

Run with:
  python -m pytest huf/ai/graph/tests/test_parallel_checks_edges.py
"""

import unittest
from unittest.mock import patch

from huf.ai.graph.parallel.helpers import MAX_PARALLEL_DEPTH
from huf.ai.graph.validation.parallel_checks import _WRITE_KEYS, check_parallel_mode, check_parallel_nodes

_SAFE = "huf.ai.flow.parallel.safety.parallel_enabled"


def _par(id_, branches, **cfg):
	config = {"branches": branches}
	config.setdefault("join", "all")
	config.update(cfg)
	return {"id": id_, "type": "parallel", "config": config}


def _leaf(id_, **cfg):
	return {"id": id_, "type": "transform", "config": cfg}


def _codes(nodes):
	return [e.code for e in check_parallel_nodes(nodes)]


class TestFirstN(unittest.TestCase):
	def _nodes(self, **cfg):
		return [_par("p", [["a"], ["b"], ["c"]], **cfg), _leaf("a"), _leaf("b"), _leaf("c")]

	def test_first_n_equal_to_branch_count_ok(self):
		self.assertEqual(_codes(self._nodes(join="first_n", first_n=3)), [])

	def test_first_n_one_over_rejected(self):
		self.assertEqual(_codes(self._nodes(join="first_n", first_n=4)), ["PARALLEL_BAD_FIRST_N"])

	def test_first_n_zero_negative_bool_float_str(self):
		for bad in (0, -1, True, False, 1.5, "2"):
			self.assertEqual(_codes(self._nodes(join="first_n", first_n=bad)), ["PARALLEL_BAD_FIRST_N"], repr(bad))

	def test_first_n_missing_with_join_first_n(self):
		self.assertEqual(_codes(self._nodes(join="first_n")), ["PARALLEL_BAD_FIRST_N"])

	def test_first_n_with_other_joins_rejected(self):
		for join in ("all", "any"):
			self.assertEqual(_codes(self._nodes(join=join, first_n=2)), ["PARALLEL_BAD_FIRST_N"], join)

	def test_first_n_zero_with_join_all_is_still_rejected(self):
		# 0 is "present", so it must not slip through as falsy.
		self.assertEqual(_codes(self._nodes(join="all", first_n=0)), ["PARALLEL_BAD_FIRST_N"])


class TestJoinAndShape(unittest.TestCase):
	def test_join_absent_vs_null_both_missing(self):
		absent = {"id": "p", "type": "parallel", "config": {"branches": [["a"]]}}
		null = {"id": "p", "type": "parallel", "config": {"branches": [["a"]], "join": None}}
		for node in (absent, null):
			self.assertEqual(_codes([node, _leaf("a")]), ["PARALLEL_MISSING_JOIN"])

	def test_unknown_join_values(self):
		for bad in ("ALL", "", "some", 1, True):
			self.assertEqual(_codes([_par("p", [["a"]], join=bad), _leaf("a")]), ["PARALLEL_BAD_JOIN"], repr(bad))

	def test_empty_branches_list_does_not_crash(self):
		self.assertEqual(_codes([_par("p", [])]), [])

	def test_first_n_with_empty_branches_exceeds(self):
		self.assertEqual(_codes([_par("p", [], join="first_n", first_n=1)]), ["PARALLEL_BAD_FIRST_N"])

	def test_branches_non_list_and_mixed_entries_are_tolerated(self):
		for branches in (None, "a", {"x": 1}, 5):
			self.assertEqual(_codes([_par("p", branches)]), [], repr(branches))
		mixed = [["a", 7, None, {"k": 1}], "notalist", 3, ["b"]]
		self.assertEqual(_codes([_par("p", mixed), _leaf("a"), _leaf("b")]), [])

	def test_member_ids_that_do_not_exist_are_not_flagged_here(self):
		# Missing targets are reported by the reference check in validate_graph, not by the parallel checks.
		self.assertEqual(_codes([_par("p", [["ghost"], ["phantom"]])]), [])

	def test_non_parallel_and_garbage_nodes_ignored(self):
		nodes = [_leaf("a"), "junk", None, 5, {"type": "parallel"}]
		self.assertIsInstance(check_parallel_nodes(nodes), list)  # no exception

	def test_on_branch_error_values(self):
		for ok in ("fail", "continue", None):
			self.assertEqual(_codes([_par("p", [["a"]], on_branch_error=ok), _leaf("a")]), [], repr(ok))
		for bad in ("skip", "", "Fail", 0, True):
			self.assertEqual(
				_codes([_par("p", [["a"]], on_branch_error=bad), _leaf("a")]), ["PARALLEL_BAD_ON_ERROR"], repr(bad)
			)


class TestMaxConcurrencyCheck(unittest.TestCase):
	def test_accepts_positive_ints_including_large(self):
		for ok in (1, 3, 10, 11, 500, None):
			self.assertEqual(_codes([_par("p", [["a"]], max_concurrency=ok), _leaf("a")]), [], repr(ok))

	def test_rejects_zero_negative_bool_float_str(self):
		for bad in (0, -2, True, False, 3.0, 2.5, "3", [3]):
			self.assertEqual(
				_codes([_par("p", [["a"]], max_concurrency=bad), _leaf("a")]),
				["PARALLEL_BAD_CONCURRENCY"],
				repr(bad),
			)


class TestNestingDepth(unittest.TestCase):
	def _chain(self, levels):
		nodes = []
		for i in range(levels):
			child = f"p{i + 1}" if i + 1 < levels else "leaf"
			nodes.append(_par(f"p{i}", [[child]]))
		nodes.append(_leaf("leaf"))
		return nodes

	def test_exactly_max_depth_ok_and_one_more_rejected(self):
		self.assertEqual(_codes(self._chain(MAX_PARALLEL_DEPTH)), [])
		codes = _codes(self._chain(MAX_PARALLEL_DEPTH + 1))
		self.assertEqual(codes, ["PARALLEL_TOO_DEEP"])

	def test_error_names_the_outermost_node(self):
		errs = check_parallel_nodes(self._chain(MAX_PARALLEL_DEPTH + 1))
		self.assertEqual([e.node_id for e in errs], ["p0"])
		self.assertEqual(errs[0].field, "config.branches")

	def test_self_and_mutual_cycles_terminate(self):
		self.assertEqual(_codes([_par("p", [["p"]])]), [])
		cyc = [_par("a", [["b"]]), _par("b", [["a"]])]
		self.assertIsInstance(check_parallel_nodes(cyc), list)


class TestSharedWrites(unittest.TestCase):
	def test_each_write_key_collides_across_branches(self):
		for key in _WRITE_KEYS:
			nodes = [_par("p", [["a"], ["b"]]), _leaf("a", **{key: "total"}), _leaf("b", **{key: "total"})]
			self.assertEqual(_codes(nodes), ["PARALLEL_SHARED_WRITE"], key)

	def test_different_variables_ok_and_different_keys_same_name_collide(self):
		ok = [_par("p", [["a"], ["b"]]), _leaf("a", variable="x"), _leaf("b", variable="y")]
		self.assertEqual(_codes(ok), [])
		cross = [_par("p", [["a"], ["b"]]), _leaf("a", variable="x"), _leaf("b", assign_to="x")]
		self.assertEqual(_codes(cross), ["PARALLEL_SHARED_WRITE"])

	def test_same_variable_twice_inside_one_branch_is_fine(self):
		nodes = [_par("p", [["a", "b"], ["c"]]), _leaf("a", variable="x"), _leaf("b", variable="x"), _leaf("c")]
		self.assertEqual(_codes(nodes), [])

	def test_same_node_twice_inside_one_branch_allowed_but_across_branches_not(self):
		self.assertEqual(_codes([_par("p", [["a", "a"], ["b"]]), _leaf("a"), _leaf("b")]), [])
		self.assertEqual(_codes([_par("p", [["a"], ["a"]]), _leaf("a")]), ["PARALLEL_SHARED_NODE"])

	def test_blank_or_nonstring_variable_ignored(self):
		nodes = [_par("p", [["a"], ["b"]]), _leaf("a", variable=""), _leaf("b", variable="")]
		self.assertEqual(_codes(nodes), [])
		nodes = [_par("p", [["a"], ["b"]]), _leaf("a", variable=3), _leaf("b", variable=3)]
		self.assertEqual(_codes(nodes), [])


class TestErrorOrdering(unittest.TestCase):
	def test_codes_are_stable_and_ordered_policy_then_writes_then_depth(self):
		nodes = [
			_par("p", [["a"], ["b"]], join="first_n", first_n=9, on_branch_error="bad", max_concurrency=0),
			_leaf("a", variable="v"),
			_leaf("b", variable="v"),
		]
		first = _codes(nodes)
		self.assertEqual(
			first,
			["PARALLEL_BAD_FIRST_N", "PARALLEL_BAD_ON_ERROR", "PARALLEL_BAD_CONCURRENCY", "PARALLEL_SHARED_WRITE"],
		)
		self.assertEqual(_codes(nodes), first)

	def test_errors_carry_node_id_and_config_field_paths(self):
		errs = check_parallel_nodes([_par("p", [["a"]], join="zzz"), _leaf("a")])
		self.assertEqual((errs[0].node_id, errs[0].field), ("p", "config.join"))


class TestParallelMode(unittest.TestCase):
	def _foreach(self, mode="parallel", **cfg):
		return {"id": "f", "type": "foreach", "config": {"mode": mode, "body": ["t"], **cfg}}

	def test_procedure_profile_refuses_parallel_foreach_only(self):
		nodes = [self._foreach(), _leaf("t")]
		errs = check_parallel_mode(nodes, {n["id"]: n for n in nodes}, "procedure")
		self.assertEqual([e.code for e in errs], ["PARALLEL_BRANCH_UNSAFE"])
		self.assertEqual(errs[0].field, "config.mode")
		seq = [self._foreach("sequential"), _leaf("t")]
		self.assertEqual(check_parallel_mode(seq, {n["id"]: n for n in seq}, "procedure"), [])

	def test_procedure_parallel_node_with_any_max_concurrency_is_not_checked_here(self):
		nodes = [_par("p", [["a"]], max_concurrency=99), _leaf("a")]
		self.assertEqual(check_parallel_mode(nodes, {n["id"]: n for n in nodes}, "procedure"), [])

	def test_flow_without_parallel_never_reads_the_setting(self):
		nodes = [_leaf("t")]
		with patch(_SAFE, side_effect=AssertionError("must not be read")):
			self.assertEqual(check_parallel_mode(nodes, {"t": nodes[0]}, "flow"), [])

	def test_flow_parallel_loop_with_flag_off_is_disabled(self):
		nodes = [self._foreach(), _leaf("t")]
		with patch(_SAFE, return_value=False):
			errs = check_parallel_mode(nodes, {n["id"]: n for n in nodes}, "flow")
		self.assertEqual([e.code for e in errs], ["PARALLEL_DISABLED"])
		self.assertEqual(errs[0].node_id, "f")

	def test_flow_parallel_node_with_flag_off_returns_nothing_here(self):
		# A parallel *node* is refused by the node-type allow-list while the flag is off, not by this check.
		nodes = [_par("p", [["a"]]), _leaf("a")]
		with patch(_SAFE, return_value=False):
			self.assertEqual(check_parallel_mode(nodes, {n["id"]: n for n in nodes}, "flow"), [])

	def test_flow_flag_on_safe_branch_ok(self):
		nodes = [self._foreach(max_concurrency=4), _leaf("t")]
		with patch(_SAFE, return_value=True):
			self.assertEqual(check_parallel_mode(nodes, {n["id"]: n for n in nodes}, "flow"), [])

	def test_flow_flag_on_unsafe_branch_member(self):
		nodes = [self._foreach(), {"id": "t", "type": "tool.call", "config": {}}]
		with patch(_SAFE, return_value=True):
			errs = check_parallel_mode(nodes, {n["id"]: n for n in nodes}, "flow")
		self.assertEqual([e.code for e in errs], ["PARALLEL_BRANCH_UNSAFE"])
		self.assertEqual(errs[0].node_id, "f")
		self.assertTrue(errs[0].message[0].isupper() and errs[0].message.endswith("."))

	def test_flow_flag_on_missing_member_is_unsafe(self):
		nodes = [self._foreach(body=["gone"])]
		with patch(_SAFE, return_value=True):
			errs = check_parallel_mode(nodes, {"f": nodes[0]}, "flow")
		self.assertEqual([e.code for e in errs], ["PARALLEL_BRANCH_UNSAFE"])

	def test_flow_flag_on_retry_step_unsafe(self):
		nodes = [self._foreach(), _leaf("t", retry={"max_attempts": 2})]
		with patch(_SAFE, return_value=True):
			errs = check_parallel_mode(nodes, {n["id"]: n for n in nodes}, "flow")
		self.assertEqual(len(errs), 1)
		self.assertIn("try again", errs[0].message)

	def test_flow_max_concurrency_bounds_1_to_10(self):
		for ok in (1, 4, 10):
			nodes = [self._foreach(max_concurrency=ok), _leaf("t")]
			with patch(_SAFE, return_value=True):
				self.assertEqual(check_parallel_mode(nodes, {n["id"]: n for n in nodes}, "flow"), [], ok)
		for bad in (0, 11, True, 2.5, "4"):
			nodes = [self._foreach(max_concurrency=bad), _leaf("t")]
			with patch(_SAFE, return_value=True):
				errs = check_parallel_mode(nodes, {n["id"]: n for n in nodes}, "flow")
			self.assertEqual([e.code for e in errs], ["PARALLEL_BRANCH_UNSAFE"], repr(bad))

	def test_flow_parallel_node_max_concurrency_11_refused_unlike_procedure(self):
		nodes = [_par("p", [["a"]], max_concurrency=11), _leaf("a")]
		with patch(_SAFE, return_value=True):
			flow = check_parallel_mode(nodes, {n["id"]: n for n in nodes}, "flow")
		self.assertEqual([e.code for e in flow], ["PARALLEL_BRANCH_UNSAFE"])
		self.assertEqual(_codes(nodes), [])  # the Procedure-side check accepts it


class TestSafetyHelpers(unittest.TestCase):
	def test_clamp_concurrency(self):
		from huf.ai.flow.parallel.safety import clamp_concurrency

		self.assertEqual(clamp_concurrency(None), 4)
		self.assertEqual(clamp_concurrency(True), 4)
		self.assertEqual(clamp_concurrency(0), 4)
		self.assertEqual(clamp_concurrency(-3), 4)
		self.assertEqual(clamp_concurrency("5"), 4)
		self.assertEqual(clamp_concurrency(7), 7)
		self.assertEqual(clamp_concurrency(10), 10)
		self.assertEqual(clamp_concurrency(500), 10)

	def test_parallel_enabled_fails_closed_without_a_site(self):
		from huf.ai.flow.parallel.safety import parallel_enabled

		self.assertFalse(parallel_enabled())
