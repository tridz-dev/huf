import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from huf.ai.agent.run_stats import reconcile_stats  # noqa: E402
from huf.ai.run_budget import RunBudget  # noqa: E402


class TestStats(unittest.TestCase):
	def test_empty_stored_uses_live(self):
		t = datetime(2026, 12, 2, 10, 0, 0)
		self.assertEqual(reconcile_stats(0, None, 5, t), (5, t))

	def test_stale_stored_is_advanced(self):
		old, new = datetime(2026, 1, 1), datetime(2026, 12, 1)
		self.assertEqual(reconcile_stats(3, old, 7, new), (7, new))

	def test_no_runs(self):
		self.assertEqual(reconcile_stats(None, None, 0, None), (0, None))


class TestBudgetNullDeadline(unittest.TestCase):
	def test_null_deadline_never_raises(self):
		b = RunBudget(deadline_at=None, max_turns_ceiling=10, depth=0, ancestry=[], spend_cap_usd=0)
		self.assertFalse(b.is_deadline_exceeded())

	def test_from_run_doc_with_null_deadline(self):
		from unittest.mock import patch

		doc = {"agent": "a", "budget_deadline_at": None}
		with patch("huf.ai.run_budget.frappe") as fr, patch("huf.ai.run_budget.ai_policy") as pol:
			fr.db.get_single_value.return_value = 0
			pol.return_value = {"spend_cap_usd": 0, "enabled": True}
			b = RunBudget.from_run_doc(doc)
		self.assertIsNotNone(b.deadline_at)
		self.assertFalse(b.is_deadline_exceeded())
