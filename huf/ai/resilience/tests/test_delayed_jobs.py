"""Delayed jobs wait outside the worker and are released once due, as the user who asked (LIVE6 retries)."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.resilience import delayed_jobs as dj


class TestDelayedJobs(IntegrationTestCase):
	def setUp(self):
		self.conn = dj._conn()
		self._clear()
		self.addCleanup(self._clear)

	def _clear(self):
		self.conn.delete(dj._set_key(), dj._guard_key(), dj._running_key())

	def _later(self, seconds, tick_queued=False, **kwargs):
		with patch("frappe.enqueue") as enqueue, patch.object(dj, "_tick_queued", return_value=tick_queued):
			dj.enqueue_after("huf.tests.method", seconds, queue="long", enqueue_after_commit=False, **kwargs)
		return enqueue

	def test_a_delayed_job_waits_in_the_set_and_starts_one_tick(self):
		enqueue = self._later(5, change={"a": 1})
		(entry, due), = dj.pending()
		self.assertEqual((entry["method"], entry["queue"], entry["kwargs"]), ("huf.tests.method", "long", {"change": {"a": 1}}))
		self.assertEqual(entry["user"], frappe.session.user)
		enqueue.assert_called_once_with(dj._TICK_METHOD, queue="long", timeout=120, job_id=dj._TICK_JOB_IDS[0],
			job_n=dj._TICK_JOB_IDS[0])  # one tick, nothing slept
		enqueue = self._later(5, tick_queued=True)
		enqueue.assert_not_called()  # a tick is already queued or running
		self.assertEqual(len(dj.pending()), 2)

	def test_a_lost_tick_is_found_by_its_job_id_and_restarted(self):
		with patch("frappe.enqueue") as enqueue:
			dj._ensure_tick()  # no tick job exists on this queue
		enqueue.assert_called_once()

	def test_zero_delay_enqueues_at_once(self):
		with patch("frappe.enqueue") as enqueue:
			dj.enqueue_after("huf.tests.method", 0, queue="short", enqueue_after_commit=False, x=1)
		enqueue.assert_called_once_with("huf.tests.method", queue="short", timeout=None, enqueue_after_commit=False, x=1)
		self.assertEqual(dj.pending(), [])

	def test_release_only_what_is_due_as_the_user_who_asked(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		self._later(5, n=1)
		frappe.set_user("Administrator")
		seen = []
		with patch("frappe.enqueue", side_effect=lambda m, **kw: seen.append((m, kw, frappe.session.user))):
			self.assertEqual(dj.release_due(), 0)  # not due yet
			due = dj.pending()[0][1]
			with patch.object(dj.time, "time", return_value=due + 0.1):
				self.assertEqual(dj.release_due(), 1)
				self.assertEqual(dj.release_due(), 0)  # claimed once
		self.assertEqual(seen, [("huf.tests.method", {"queue": "long", "timeout": None, "n": 1}, "Guest")])
		self.assertEqual(frappe.session.user, "Administrator")  # restored

	def test_a_member_claimed_by_another_releaser_is_skipped(self):
		self._later(1)
		due = dj.pending()[0][1]
		with patch("frappe.enqueue") as enqueue, patch.object(dj.time, "time", return_value=due + 1), patch.object(
			self.conn.__class__, "zrem", return_value=0
		):
			self.assertEqual(dj.release_due(), 0)
		enqueue.assert_not_called()

	def test_after_commit_by_default(self):
		with patch("frappe.enqueue"):
			dj.enqueue_after("huf.tests.method", 5)
			self.assertEqual(dj.pending(), [])  # nothing until the transaction commits
			frappe.db.after_commit.run()
		self.assertEqual(len(dj.pending()), 1)

	def test_after_job_hook_releases_due_jobs_and_never_raises(self):
		self._later(1)
		due = dj.pending()[0][1]
		with patch("frappe.enqueue") as enqueue, patch.object(dj.time, "time", return_value=due + 1):
			dj.release_after_job(method="huf.something", kwargs={}, result=None)
		enqueue.assert_called_once()
		with patch.object(dj, "_conn", side_effect=ConnectionError("down")):
			dj.release_after_job(method="huf.something")  # no exception

	def test_tick_never_sleeps_longer_than_the_cap_and_queues_the_other_tick(self):
		self._later(60)
		with patch("frappe.enqueue") as enqueue, patch.object(dj.time, "sleep") as slept, patch.object(
			dj, "_other_work_waiting", return_value=False
		):
			dj.tick(job_n=dj._TICK_JOB_IDS[0])
		self.assertLessEqual(slept.call_args.args[0], dj.TICK_SLEEP_SECONDS)
		self.assertEqual(enqueue.call_args.kwargs["job_id"], dj._TICK_JOB_IDS[1])
		self.assertEqual(len(dj.pending()), 1)
		self.assertFalse(self.conn.exists(dj._running_key()))

	def test_tick_only_pauses_briefly_when_other_work_waits(self):
		self._later(60)
		with patch("frappe.enqueue"), patch.object(dj.time, "sleep") as slept, patch.object(dj, "_other_work_waiting", return_value=True):
			dj.tick()
		self.assertEqual(slept.call_args.args[0], dj.BUSY_PAUSE_SECONDS)

	def test_tick_stops_when_nothing_waits(self):
		with patch("frappe.enqueue") as enqueue, patch.object(dj.time, "sleep") as slept:
			dj.tick()
		enqueue.assert_not_called()
		slept.assert_not_called()

	def test_a_duplicate_tick_returns_at_once(self):
		self._later(60)
		self.conn.set(dj._running_key(), 1)
		with patch("frappe.enqueue") as enqueue, patch.object(dj.time, "sleep") as slept:
			dj.tick()
		enqueue.assert_not_called()
		slept.assert_not_called()

	def test_scheduler_backstop_restarts_a_lost_tick(self):
		self._later(60, tick_queued=True)
		with patch("frappe.enqueue") as enqueue, patch.object(dj, "_tick_queued", return_value=False):
			dj.scheduler_release()
		enqueue.assert_called_once()

	def test_the_set_is_per_site(self):
		self.assertIn(frappe.local.site, dj._set_key())
