"""Children are killed on timeout; documented gaps for cancel paths are pinned as strict xfails.

Known gap (product fix goes in its own PR, never here): ``_supervise_child`` only kills the child on
``subprocess.TimeoutExpired``. If ``communicate`` is interrupted by anything else (worker cancel /
SIGTERM-driven exception / KeyboardInterrupt) the child is orphaned until its own rlimits fire.
Tracking: T01-PR5 follow-up "sandbox cancel cleanup" (owner PR: T01-PR4 run attempts/leases).
"""

import subprocess
import unittest
from unittest import mock

from .conftest import SandboxCase, default_limits, needs_posix, needs_restricted_python, pid_alive, wait_until

SPIN = "while True:\n\tpass"


class _SpyPopen:
	"""Records every child Popen so tests can assert on liveness afterwards."""

	def __init__(self, real):
		self.real = real
		self.procs = []

	def __call__(self, *a, **kw):
		proc = self.real(*a, **kw)
		self.procs.append(proc)
		return proc


@needs_restricted_python
@needs_posix
class TestCancelCleanup(SandboxCase):
	def _spy(self):
		spy = _SpyPopen(subprocess.Popen)
		patcher = mock.patch.object(self.sandbox.subprocess, "Popen", spy)
		patcher.start()
		self.addCleanup(patcher.stop)
		self.addCleanup(lambda: [p.kill() for p in spy.procs if p.poll() is None])
		return spy

	def test_wall_timeout_kills_child(self):
		spy = self._spy()
		res = self.run_guarded(SPIN, default_limits(max_wall_time_s=2, max_cpu_seconds=0))
		self.assertEqual(res.exit_status, "Timeout")
		self.assertTrue(res.limits_hit)
		self.assertEqual(len(spy.procs), 1)
		self.assertTrue(wait_until(lambda: not pid_alive(spy.procs[0].pid)))

	def test_cpu_limit_kills_child(self):
		spy = self._spy()
		res = self.run_guarded(SPIN, default_limits(max_cpu_seconds=1, max_wall_time_s=15))
		self.assertNotEqual(res.exit_status, "Ok")
		self.assertTrue(wait_until(lambda: not pid_alive(spy.procs[0].pid)))

	def test_normal_exit_leaves_no_child(self):
		spy = self._spy()
		res = self.run_guarded("print(1)")
		self.assertEqual(res.exit_status, "Ok")
		self.assertIsNotNone(spy.procs[0].poll())

	def test_bookkeeping_dir_removed_after_timeout(self):
		import glob
		import tempfile

		# Point tempfile at a private directory: the shared system temp dir also receives
		# bookkeeping dirs from other sandbox runs in parallel processes (CI shards, benches
		# on one host), which made a global before/after diff flaky.
		with tempfile.TemporaryDirectory(prefix="huf-cancel-test-") as private_tmp:
			with mock.patch.object(tempfile, "tempdir", private_tmp):
				self.run_guarded(SPIN, default_limits(max_wall_time_s=2, max_cpu_seconds=0))
			leftover = glob.glob(f"{private_tmp}/huf-exec-meta-*")
		self.assertEqual(leftover, [])

	def test_broker_thread_stops_after_timeout(self):
		import threading

		self.run_guarded(
			SPIN, default_limits(max_wall_time_s=2, max_cpu_seconds=0), broker_handler=lambda c, p: (True, {})
		)
		self.assertTrue(wait_until(lambda: not [t for t in threading.enumerate() if t.name == "huf-broker"]))

	@unittest.expectedFailure  # strict: flips to a failure the day the product fix lands, forcing removal
	def test_child_killed_when_supervisor_interrupted(self):
		"""XFAIL(strict) T01-PR5 gap: non-timeout interruption of ``communicate`` orphans the child."""
		spy = self._spy()
		real_popen = spy.real

		def interrupting(*a, **kw):
			proc = real_popen(*a, **kw)
			spy.procs.append(proc)
			orig = proc.communicate
			state = {"n": 0}

			def communicate(*ca, **ckw):
				state["n"] += 1
				if state["n"] == 1:
					raise RuntimeError("simulated cancel")
				return orig(*ca, **ckw)

			proc.communicate = communicate
			return proc

		spy.procs.clear()
		with mock.patch.object(self.sandbox.subprocess, "Popen", interrupting):
			with self.assertRaises(RuntimeError):
				self.sandbox._supervise_child(
					SPIN,
					default_limits(max_wall_time_s=30, max_cpu_seconds=0),
					self.tenant_dir(),
					None,
					self.tenant_dir(),
				)
		self.assertTrue(wait_until(lambda: not pid_alive(spy.procs[0].pid), timeout=5))


if __name__ == "__main__":
	unittest.main()
