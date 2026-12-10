# ruff: noqa: TRY003
"""Mutation-audit gap tests for lane L8-USAGE-STREAM, Track-Item: AUDIT-MUT-2.

The wiring tests parse source with ``ast`` (no import of the heavy modules): the run paths are
too large to execute offline, but a lost call is exactly the regression the lane fixed.
"""

import ast
import os
import sys
import unittest
from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from huf.ai.agent import run_stats
from huf.ai.agent.run_stats import live_run_stats, reconcile_stats, resolve_cost_source
from huf.ai.providers.stream_usage import MAX_TRAILER_CHUNKS, chunk_usage, drain_trailing_usage

HUF = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def _calls_in(path, func_name):
	tree = ast.parse(open(os.path.join(HUF, path), encoding="utf-8").read())
	for node in ast.walk(tree):
		if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == func_name:
			return [
				c.func.id if isinstance(c.func, ast.Name) else getattr(c.func, "attr", "")
				for c in ast.walk(node)
				if isinstance(c, ast.Call)
			]
	raise AssertionError(f"{func_name} not found in {path}")


class TestWiring(unittest.TestCase):
	def test_agent_header_stats_use_live_numbers_in_both_paths(self):
		self.assertIn("live_run_stats", _calls_in("agent/integration.py", "_update_agent_run_stats"))
		self.assertIn("live_run_stats", _calls_in("agent/integration.py", "_run_agent_stream_impl"))

	def test_cost_source_is_resolved_not_hardcoded_in_both_paths(self):
		self.assertIn("resolve_cost_source", _calls_in("agent/integration.py", "_execute_agent_run_impl"))
		self.assertIn("resolve_cost_source", _calls_in("agent/integration.py", "_run_agent_stream_impl"))

	def test_streamed_tool_round_drains_trailing_usage(self):
		self.assertIn("drain_trailing_usage", _calls_in("providers/litellm.py", "run_stream"))


class TestLiveRunStats(unittest.TestCase):
	def _stats(self, rows):
		with patch.object(run_stats.frappe, "db", MagicMock(), create=True) as db:
			db.sql.return_value = rows
			result = live_run_stats("agent-1")
		return result, db.sql.call_args

	def test_returns_count_and_newest(self):
		t = datetime(2026, 12, 2, 9, 0, 0)
		result, call = self._stats([(4, t)])
		self.assertEqual(result, (4, t))
		self.assertEqual(call.args[1][0], "agent-1")

	def test_query_excludes_drafts_and_falls_back_to_creation(self):
		_, call = self._stats([(0, None)])
		sql = call.args[0]
		self.assertIn("run_kind", sql)
		self.assertEqual(set(call.args[1][1]), {"draft_test", "eval"})
		self.assertIn("coalesce(start_time, creation)", sql)

	def test_no_rows_and_null_count_are_zero(self):
		self.assertEqual(self._stats([])[0], (0, None))
		self.assertEqual(self._stats([(None, None)])[0], (0, None))


class TestReconcile(unittest.TestCase):
	def test_total_is_never_lower_than_stored(self):
		self.assertEqual(reconcile_stats(9, None, 3, None)[0], 9)

	def test_stored_last_survives_when_live_has_none(self):
		t = datetime(2026, 12, 1)
		self.assertEqual(reconcile_stats(5, t, 3, None), (5, t))

	def test_older_live_last_does_not_replace_newer_stored(self):
		new, old = datetime(2026, 12, 1), datetime(2026, 1, 1)
		self.assertEqual(reconcile_stats(5, new, 5, old), (5, new))


class TestCostSourceEdges(unittest.TestCase):
	def test_unknown_cost_stays_unknown_even_with_pricing(self):
		self.assertEqual(resolve_cost_source("m", None, _pricing_lookup=lambda m: {"in": 1}), "unknown")

	def test_pricing_lookup_failure_falls_back_to_litellm(self):
		def boom(_m):
			raise RuntimeError("pricing table down")

		self.assertEqual(resolve_cost_source("m", 0.5, _pricing_lookup=boom), "litellm")

	def test_blank_model_is_not_looked_up(self):
		seen = []
		self.assertEqual(
			resolve_cost_source("", 0.5, _pricing_lookup=lambda m: seen.append(m) or {"p": 1}), "litellm"
		)
		self.assertEqual(seen, [])


def _usage_stream(n):
	for i in range(n):
		yield NS(choices=[], usage={"prompt_tokens": i})


class TestDrainEdges(unittest.TestCase):
	def test_falsy_usage_is_none(self):
		for falsy in ({}, 0, ""):
			self.assertIsNone(chunk_usage(NS(usage=falsy)))
			self.assertIsNone(chunk_usage({"usage": falsy}))

	def test_default_limit_is_eight_chunks(self):
		self.assertEqual(MAX_TRAILER_CHUNKS, 8)
		stream = _usage_stream(30)
		self.assertEqual(drain_trailing_usage(stream)["prompt_tokens"], 7)
		self.assertEqual(next(stream).usage["prompt_tokens"], 8)  # nothing beyond the 8th was consumed

	def test_explicit_limit_reads_exactly_that_many(self):
		stream = _usage_stream(30)
		self.assertEqual(drain_trailing_usage(stream, limit=3)["prompt_tokens"], 2)
		self.assertEqual(next(stream).usage["prompt_tokens"], 3)

	def test_newest_usage_wins_over_earlier_and_current(self):
		self.assertEqual(drain_trailing_usage(_usage_stream(3), {"prompt_tokens": 99})["prompt_tokens"], 2)

	def test_stream_failure_keeps_usage_seen_so_far(self):
		def broken():
			yield NS(choices=[], usage={"prompt_tokens": 1})
			raise RuntimeError("socket closed")

		self.assertEqual(drain_trailing_usage(broken())["prompt_tokens"], 1)


class TestSectionResponseReconciles(unittest.TestCase):
	def _response(self, values, live=(7, datetime(2026, 12, 2)), live_error=None):
		from huf.ai.agent import config_api

		doc = MagicMock()
		doc.name = "agent-1"
		doc.modified = "2026-12-02 10:00:00"
		doc.get.side_effect = lambda f: values[f]
		with (
			patch.object(config_api, "_get_section_fields", return_value=list(values)),
			patch.object(config_api, "_serialize_value", side_effect=lambda v: v),
			patch("huf.ai.agent.run_stats.live_run_stats", side_effect=live_error, return_value=live),
			patch.object(config_api.frappe, "log_error") as log,
		):
			out = config_api._section_response(doc, "header")
		return out, log

	def test_stale_denormalized_header_numbers_are_replaced(self):
		out, _ = self._response({"total_run": 0, "last_run": None, "name": "x"})
		self.assertEqual(out["values"]["total_run"], 7)
		self.assertEqual(out["values"]["last_run"], datetime(2026, 12, 2))
		self.assertEqual(out["values"]["name"], "x")

	def test_sections_without_run_stats_are_untouched(self):
		out, _ = self._response({"name": "x"}, live_error=AssertionError("must not be called"))
		self.assertEqual(out["values"], {"name": "x"})

	def test_live_stats_failure_never_breaks_the_editor(self):
		out, log = self._response({"total_run": 2, "last_run": None}, live_error=RuntimeError("db"))
		self.assertEqual(out["values"]["total_run"], 2)
		log.assert_called_once()
