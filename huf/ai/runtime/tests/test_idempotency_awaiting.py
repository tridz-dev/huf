"""has_unsafe_effect must treat a parked 'Awaiting Approval' external call as unsafe."""
import unittest
from unittest.mock import patch

from huf.ai.runtime import idempotency


class TestHasUnsafeEffectAwaitingApproval(unittest.TestCase):
	def test_filter_includes_awaiting_approval(self):
		with patch.object(idempotency, "frappe") as fr:
			ex = fr.db.exists
			ex.return_value = True
			self.assertTrue(idempotency.has_unsafe_effect("RUN-1"))
		filters = ex.call_args.args[1]
		self.assertEqual(filters["effect_class"], idempotency.EXTERNAL)
		self.assertEqual(filters["agent_run"], "RUN-1")
		statuses = filters["status"][1]
		for s in ("Queued", "Started", "Awaiting Approval"):
			self.assertIn(s, statuses)
