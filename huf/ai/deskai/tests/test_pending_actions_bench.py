# ruff: noqa: S101
"""Pending-action confirm on the REAL site cache (redis). Runs on any bench:

    bench --site <site> run-tests --module huf.ai.deskai.tests.test_pending_actions_bench

Creates and removes its own user, Agent Conversation rows are faked through a patched owner lookup,
so no other data is touched.
"""

import threading
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.deskai import pending_actions as pa

HANDLER = "huf.ai.deskai.tests.test_pending_actions_bench.record_run"
RUNS: list[dict] = []


def record_run(**kwargs):
	RUNS.append(kwargs)
	return {"ok": True}


class TestPendingActionsRealCache(IntegrationTestCase):
	def setUp(self):
		RUNS.clear()
		self._owner = {"CONV-A": "Administrator", "CONV-B": "Administrator"}
		self._patches = [
			patch.object(pa, "_owns_conversation", side_effect=lambda c, u: self._owner.get(c) == u),
			patch.object(pa, "registered_handlers", return_value={HANDLER}),
			patch.object(pa, "_note_in_conversation"),
		]
		for p in self._patches:
			p.start()
		frappe.set_user("Administrator")

	def tearDown(self):
		for p in self._patches:
			p.stop()
		frappe.set_user("Administrator")

	def _request(self, conv="CONV-A"):
		return pa.request_confirmation(conversation_id=conv, handler=HANDLER, args={"n": 1}, summary="Do it.")["pending_action"]["id"]

	def test_double_confirm_runs_once(self):
		action_id = self._request()
		first = pa.resolve(action_id, "approve", "CONV-A")
		second = pa.resolve(action_id, "approve", "CONV-A")
		self.assertEqual(first["status"], "done")
		self.assertIn(second["status"], ("already_resolved",))
		self.assertEqual(len(RUNS), 1)

	def test_claim_is_atomic_on_real_redis(self):
		action_id = self._request()
		wins = []
		barrier = threading.Barrier(8)
		site = frappe.local.site

		def go():
			frappe.init(site=site)  # frappe.local is per thread: each worker needs its own site config to reach the shared redis
			barrier.wait()
			wins.append(pa._claim(action_id, 60))

		threads = [threading.Thread(target=go) for _ in range(8)]
		for t in threads:
			t.start()
		for t in threads:
			t.join()
		self.assertEqual(sum(1 for w in wins if w), 1)

	def test_other_conversation_is_refused_and_nothing_runs(self):
		action_id = self._request("CONV-A")
		with self.assertRaises(frappe.PermissionError):
			pa.resolve(action_id, "approve", "CONV-B")
		self.assertEqual(RUNS, [])
		# the rightful conversation can still approve afterwards
		self.assertEqual(pa.resolve(action_id, "approve", "CONV-A")["status"], "done")

	def test_other_user_is_refused_and_nothing_runs(self):
		action_id = self._request()
		frappe.set_user("Guest")
		with self.assertRaises((frappe.PermissionError, frappe.AuthenticationError)):
			pa.resolve(action_id, "approve", "CONV-A")
		self._owner["CONV-A"] = "Administrator"
		with patch.object(pa, "_user", return_value="someone.else@example.test"):
			with self.assertRaises(frappe.PermissionError):
				pa.resolve(action_id, "approve", "CONV-A")
		self.assertEqual(RUNS, [])
