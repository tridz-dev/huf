# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""Run-cap tests against real Agent Run rows (nothing in ``limits`` is patched except the clock).

reserve -> track_agent_run with a real run name -> status change frees the slot; stale reservations
expire; a flushed cache is rebuilt from the Agent Run table so active runs are not forgotten.

bench --site <site> run-tests --app huf --module huf.ai.external.tests.test_run_cap_agent_run_rows
"""

import time
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.external import limits
from huf.ai.external.capabilities import CapabilityError

CAP = 2
USER = "cap-rows-a@example.com"
OTHER = "cap-rows-b@example.com"


def make_run(user: str, status: str = "Started") -> str:
	"""Insert a real Agent Run owned by ``user`` (the owner is who the cache fallback counts)."""
	doc = frappe.get_doc({"doctype": "Agent Run", "status": status})
	doc.insert(ignore_permissions=True, ignore_mandatory=True)
	frappe.db.set_value("Agent Run", doc.name, "owner", user, update_modified=False)
	return doc.name


def set_status(name: str, status: str) -> None:
	frappe.db.set_value("Agent Run", name, "status", status, update_modified=False)


class TestRunCapAgentRunRows(IntegrationTestCase):
	def setUp(self):
		patcher = patch.dict(frappe.conf, {"huf_mcp_max_active_agent_runs_per_user": CAP})
		patcher.start()
		self.addCleanup(patcher.stop)
		self.runs: list[str] = []
		self._clear()
		self.addCleanup(self._clear)
		self.addCleanup(self._delete_runs)

	def _clear(self):
		for u in (USER, OTHER):
			frappe.cache.delete(limits._slot(u))

	def _delete_runs(self):
		for name in self.runs:
			frappe.delete_doc("Agent Run", name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _start(self, user=USER, status="Started") -> str:
		"""What targets._run_agent does: reserve, start a real run, record it."""
		token = limits.reserve_agent_run(user)
		run = make_run(user, status)
		self.runs.append(run)
		limits.track_agent_run(user, run, token)
		return run

	def _refused(self, user=USER) -> bool:
		try:
			limits.release_agent_run(user, limits.reserve_agent_run(user))
		except CapabilityError as e:
			self.assertEqual(e.code, "too_many_active_runs")
			return True
		return False

	def test_cap_holds_while_runs_are_active(self):
		[self._start() for _ in range(CAP)]
		self.assertTrue(self._refused())
		self.assertFalse(self._refused(OTHER))

	def test_queued_runs_count(self):
		[self._start(status="Queued") for _ in range(CAP)]
		self.assertTrue(self._refused())

	def test_success_frees_the_slot(self):
		first, _ = [self._start() for _ in range(CAP)]
		set_status(first, "Success")
		self.assertFalse(self._refused())

	def test_failed_frees_the_slot(self):
		first, _ = [self._start() for _ in range(CAP)]
		set_status(first, "Failed")
		self.assertFalse(self._refused())

	def test_queued_to_started_keeps_the_slot(self):
		first, _ = [self._start(status="Queued") for _ in range(CAP)]
		set_status(first, "Started")
		self.assertTrue(self._refused())

	def test_release_gives_back_a_failed_start(self):
		tokens = [limits.reserve_agent_run(USER) for _ in range(CAP)]
		self.assertTrue(self._refused())
		limits.release_agent_run(USER, tokens[0])
		self.assertFalse(self._refused())

	def test_stale_reservation_expires(self):
		[limits.reserve_agent_run(USER) for _ in range(CAP)]  # worker died before tracking
		self.assertTrue(self._refused())
		with patch.object(limits.time, "time", return_value=time.time() + limits._PENDING_TTL + 5):
			self.assertFalse(self._refused())

	def test_unknown_run_id_is_dropped(self):
		limits.track_agent_run(USER, "does-not-exist")
		self.assertEqual(limits._prune(limits._load(USER)), [])

	def test_flushed_cache_is_rebuilt_from_agent_run_rows(self):
		[self._start() for _ in range(CAP)]
		frappe.cache.delete(limits._slot(USER))  # redis flushed or restarted mid-run
		self.assertTrue(self._refused(), "active runs must still count after a cache flush")

	def test_flush_does_not_count_finished_runs(self):
		first, _ = [self._start() for _ in range(CAP)]
		set_status(first, "Success")
		frappe.cache.delete(limits._slot(USER))
		self.assertFalse(self._refused())

	def test_flush_only_counts_this_users_runs(self):
		[self._start(OTHER) for _ in range(CAP)]
		frappe.cache.delete(limits._slot(OTHER))
		frappe.cache.delete(limits._slot(USER))
		self.assertFalse(self._refused(USER))
		self.assertTrue(self._refused(OTHER))

	def test_flush_ignores_runs_older_than_the_slot_ttl(self):
		run = self._start()
		old = frappe.utils.add_to_date(None, seconds=-(limits._ACTIVE_TTL + 60))
		frappe.db.set_value("Agent Run", run, "creation", old, update_modified=False)
		frappe.cache.delete(limits._slot(USER))
		self.assertEqual(limits._recount(USER), [])

	def test_flush_loses_unrecorded_reservations(self):
		"""Documented limit: a placeholder that was only in the lost cache entry cannot be recovered."""
		[limits.reserve_agent_run(USER) for _ in range(CAP)]
		frappe.cache.delete(limits._slot(USER))
		self.assertFalse(self._refused())
