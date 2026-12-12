# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Unit tests for the per-breakdown-row unpriced run counts."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, os.pardir, "testing"))
import _stub_env  # noqa: E402

_stub_env.install()

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")))

from huf.ai.agent import run_analytics_api as api  # noqa: E402


class _Query:
	def __init__(self, rows=None, error=None):
		self._rows = rows
		self._error = error

	def groupby(self, _column):
		return self

	def run(self):
		if self._error:
			raise self._error
		return self._rows


def _patch_query(query):
	return mock.patch.object(api, "_unpriced_runs_query", return_value=(mock.MagicMock(), query))


class TestUnpricedBreakdown(unittest.TestCase):
	def test_counts_grouped_by_dimension_with_unknown_fallback(self):
		query = _Query(rows=[("openai", 3), (None, 2), ("", 1)])
		with _patch_query(query):
			counts = api._count_unpriced_runs_by_dimension("s", "e", "provider")
		self.assertEqual(counts, {"openai": 3, "Unknown": 3})

	def test_attach_sets_count_per_row_defaulting_to_zero(self):
		rows = [{"dimension": "openai", "run_count": 6}, {"dimension": "anthropic", "run_count": 3}]
		with mock.patch.object(api, "_count_unpriced_runs_by_dimension", return_value={"openai": 4}):
			api._attach_unpriced_runs(rows, "s", "e", "provider")
		self.assertEqual(rows[0]["unpriced_runs"], 4)
		self.assertEqual(rows[1]["unpriced_runs"], 0)

	def test_count_capped_at_row_run_count(self):
		rows = [{"dimension": "openai", "run_count": 2}]
		with mock.patch.object(api, "_count_unpriced_runs_by_dimension", return_value={"openai": 5}):
			api._attach_unpriced_runs(rows, "s", "e", "provider")
		self.assertEqual(rows[0]["unpriced_runs"], 2)

	def test_failure_leaves_rows_without_key_and_logs(self):
		rows = [{"dimension": "openai"}]
		with _patch_query(_Query(error=RuntimeError("boom"))), mock.patch.object(api.frappe, "log_error") as log:
			api._attach_unpriced_runs(rows, "s", "e", "provider")
		self.assertNotIn("unpriced_runs", rows[0])
		log.assert_called_once()

	def test_no_rows_skips_query(self):
		with mock.patch.object(api, "_count_unpriced_runs_by_dimension") as counter:
			api._attach_unpriced_runs([], "s", "e", "provider")
		counter.assert_not_called()


if __name__ == "__main__":
	unittest.main()
