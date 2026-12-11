"""The retire follow-up patch re-runs the original and is registered after it."""

import unittest
from pathlib import Path
from unittest.mock import patch

from huf.patches.v1 import retire_decision_provider, retire_decision_provider_retry


class TestRetireRetry(unittest.TestCase):
	def test_follow_up_delegates_to_the_original(self):
		with patch.object(retire_decision_provider, "execute") as run:
			retire_decision_provider_retry.execute()
		run.assert_called_once_with()

	def test_follow_up_propagates_unresolved_error_so_it_is_retried(self):
		with patch.object(retire_decision_provider, "execute", side_effect=ValueError("unmapped")):
			with self.assertRaises(ValueError):
				retire_decision_provider_retry.execute()

	def test_registered_once_after_the_original(self):
		lines = (Path(retire_decision_provider.__file__).parents[2] / "patches.txt").read_text().splitlines()
		first = lines.index("huf.patches.v1.retire_decision_provider")
		self.assertEqual(lines.count("huf.patches.v1.retire_decision_provider_retry"), 1)
		self.assertGreater(lines.index("huf.patches.v1.retire_decision_provider_retry"), first)
