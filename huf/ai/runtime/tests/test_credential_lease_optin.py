"""Raw provider key lease is a per-pool opt-in (SEC-FIXES). No bench needed (mocked)."""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.runtime import dispatcher as dp


def _fake_frappe(db_value=None, conf=None):
	f = MagicMock()
	f.PermissionError = frappe.PermissionError
	f.conf = conf or {}
	f.db.get_value.return_value = db_value
	return f


class TestRawKeyOptIn(unittest.TestCase):
	def test_default_off(self):
		for val in (0, None, "0"):
			with patch.object(dp, "frappe", _fake_frappe(val)):
				self.assertFalse(dp.pool_allows_raw_key_lease("P"))
		with patch.object(dp, "frappe", _fake_frappe(1)):
			self.assertFalse(dp.pool_allows_raw_key_lease(None))

	def test_on_when_flagged(self):
		with patch.object(dp, "frappe", _fake_frappe(1)):
			self.assertTrue(dp.pool_allows_raw_key_lease("P"))

	def test_lease_denied_and_key_never_read_when_off(self):
		ctx = MagicMock(pool="P", runner="R", token_id="t")
		row = MagicMock(attempt=1)
		fake = _fake_frappe(conf={"huf_runner_credential_lease": 1})
		with (
			patch.object(dp, "frappe", fake),
			patch.object(dp, "check_lease", return_value=row),
			patch.object(dp, "_cancel_requested", return_value=False),
			patch.object(dp, "pool_allows_raw_key_lease", return_value=False),
			patch.object(dp, "_audit"),
		):
			with self.assertRaises(frappe.PermissionError) as cm:
				dp.lease_credential(ctx, "run", "tok")
			self.assertIn("model proxy", str(cm.exception))
			fake.get_doc.assert_not_called()
