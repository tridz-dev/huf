"""Unit tests (no DB) for annotation constants and allowlist."""

import unittest
from unittest import mock

from huf.ai.evals import annotation


class TestAllowlist(unittest.TestCase):
	def test_default_all(self):
		with mock.patch.object(annotation.frappe, "conf", {}):
			self.assertEqual(annotation.allowed_dispositions(), annotation.DISPOSITIONS)

	def test_restricted(self):
		with mock.patch.object(annotation.frappe, "conf", {"huf_annotation_dispositions": ["Eval Case", "bogus"]}):
			self.assertEqual(annotation.allowed_dispositions(), ("Eval Case",))

	def test_rate_limit_default_and_override(self):
		with mock.patch.object(annotation.frappe, "conf", {}):
			self.assertEqual(annotation._rate_limit(), annotation.DEFAULT_RATE_LIMIT_PER_HOUR)
		with mock.patch.object(annotation.frappe, "conf", {"huf_annotation_rate_limit_per_hour": 3}):
			self.assertEqual(annotation._rate_limit(), 3)
