# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Negotiated discount details are redacted from run snapshots for non-System Managers."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "testing"))
import _stub_env  # noqa: E402

_stub_env.install()

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from huf.ai.cost_calculator.snapshot_access import redact_snapshot  # noqa: E402

SNAP = {
	"source": "litellm",
	"list_cost": 1.0,
	"rates": {"input": 1.0},
	"discount": {"applied": True, "percent": 20, "rates": {"input": 0.8}, "list_cost": 1.0, "net_cost": 0.8, "rule_ref": "OpenAI"},
}


class RedactSnapshotTests(unittest.TestCase):
	def test_system_manager_sees_everything(self):
		self.assertEqual(redact_snapshot(SNAP, True), SNAP)

	def test_others_lose_discount_details_and_list_cost(self):
		out = redact_snapshot(SNAP, False)
		self.assertEqual(out["discount"], {"applied": True, "redacted": True})
		self.assertNotIn("list_cost", out)
		self.assertEqual(out["rates"], {"input": 1.0})
		self.assertEqual(SNAP["discount"]["percent"], 20)  # input not mutated

	def test_no_discount_keeps_list_cost(self):
		snap = {"list_cost": 2.0, "discount": {"applied": False}}
		out = redact_snapshot(snap, False)
		self.assertEqual(out["list_cost"], 2.0)
		self.assertEqual(out["discount"], {"applied": False, "redacted": True})

	def test_none(self):
		self.assertIsNone(redact_snapshot(None, False))


if __name__ == "__main__":
	unittest.main()
