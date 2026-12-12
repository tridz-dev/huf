"""Unit tests (no bench) for the schedule cron helpers in huf.ai.evals.scheduler."""

import unittest
from datetime import datetime

from huf.ai.evals import scheduler


class TestCronHelpers(unittest.TestCase):
	def test_valid_five_field_expression(self):
		self.assertTrue(scheduler.is_valid_cron("0 6 * * 1-5"))

	def test_rejects_blank_and_garbage(self):
		self.assertFalse(scheduler.is_valid_cron(None))
		self.assertFalse(scheduler.is_valid_cron("   "))
		self.assertFalse(scheduler.is_valid_cron("every tuesday"))
		self.assertFalse(scheduler.is_valid_cron("99 * * * *"))

	def test_next_run_is_strictly_after_and_daily(self):
		after = datetime(2026, 12, 2, 6, 0, 0)
		nxt = scheduler.next_run_after("0 6 * * *", after)
		self.assertEqual(nxt, datetime(2026, 12, 3, 6, 0, 0))

	def test_next_run_hourly(self):
		after = datetime(2026, 12, 2, 6, 15, 0)
		self.assertEqual(scheduler.next_run_after("0 * * * *", after), datetime(2026, 12, 2, 7, 0, 0))
