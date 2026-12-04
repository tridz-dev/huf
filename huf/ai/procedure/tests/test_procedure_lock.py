# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Unit tests for huf.ai.procedure.lock (T-21, GT-08).

Runs standalone (frappe-free stub, per this package's convention -- see
huf.ai.graph.tests.test_graph_permissions for the documented reason the stub must be
installed before ``huf`` is first imported) and unmodified on a real bench.

frappe.cache() is patched to a small hand-written fake implementing real set/expire/
delete/nx semantics (not a MagicMock, per this track's test convention: a MagicMock's
``.set()`` is truthy by default regardless of ``nx``, which would make the "second
acquire fails" assertion meaningless).

Run with:
  pytest huf/ai/procedure/tests/test_procedure_lock.py
  bench --site <site> run-tests --app huf --module huf.ai.procedure.tests.test_procedure_lock
"""

import sys
import types
import unittest
from unittest.mock import patch

from redis.exceptions import ResponseError


def _install_standalone_frappe_stub():
	existing = sys.modules.get("frappe")
	if existing is not None and hasattr(existing, "__file__"):
		return

	fake = types.ModuleType("frappe")
	fake._ = lambda msg, *a, **k: msg
	fake.whitelist = lambda *a, **k: lambda f: f
	sys.modules["frappe"] = fake


# Stubs must not outlive this module: they are taken out of sys.modules once the
# code under test is imported, and put back only while these tests run.
_before = set(sys.modules)

_install_standalone_frappe_stub()

import frappe

from huf.ai.procedure import lock as procedure_lock

_stubs = {
	name: sys.modules.pop(name)
	for name, module in list(sys.modules.items())
	if name not in _before and name.split(".")[0] in ("frappe",) and not hasattr(module, "__file__")
}
_run_patch = patch.dict(sys.modules, _stubs)


def setUpModule():
	if _stubs:
		_run_patch.start()


def tearDownModule():
	if _stubs:
		_run_patch.stop()


class FakeCache:
	"""Hand-written double with real set(nx=)/expire/delete semantics -- no MagicMock."""

	def __init__(self):
		self._store = {}
		self.renewals = []

	def set(self, key, value, ex=None, nx=False):
		if nx and key in self._store:
			return False
		self._store[key] = value
		return True

	def eval(self, script, key_count, key, owner, *args):
		if self._store.get(key) != owner:
			return 0
		if script == procedure_lock._RENEW_LEASE:
			self.renewals.append((key, args[0]))
		elif script == procedure_lock._RELEASE_LEASE:
			self.delete(key)
		else:
			raise AssertionError("Unexpected lease script")
		return 1

	def delete(self, key):
		self._store.pop(key, None)


class TestProcedureRunLock(unittest.TestCase):
	def setUp(self):
		self.cache = FakeCache()
		self.patcher = patch.object(frappe, "cache", lambda: self.cache, create=True)
		self.patcher.start()
		self.addCleanup(self.patcher.stop)
		# frappe.logger is used only on exception paths; give it a no-op double.
		self.logger_patcher = patch.object(
			frappe, "logger", lambda *a, **k: types.SimpleNamespace(debug=lambda *a, **k: None), create=True
		)
		self.logger_patcher.start()
		self.addCleanup(self.logger_patcher.stop)

	def test_acquire_succeeds_when_unheld(self):
		self.assertTrue(procedure_lock.acquire_run_lock("run-1"))

	def test_second_acquire_fails_while_first_holds(self):
		self.assertTrue(procedure_lock.acquire_run_lock("run-1"))
		self.assertFalse(procedure_lock.acquire_run_lock("run-1"))

	def test_different_runs_do_not_contend(self):
		self.assertTrue(procedure_lock.acquire_run_lock("run-1"))
		self.assertTrue(procedure_lock.acquire_run_lock("run-2"))

	def test_release_then_reacquire_succeeds(self):
		owner = procedure_lock.acquire_run_lock("run-1")
		self.assertTrue(owner)
		procedure_lock.release_run_lock("run-1", owner)
		self.assertTrue(procedure_lock.acquire_run_lock("run-1"))

	def test_context_manager_releases_on_exit(self):
		with procedure_lock.ProcedureRunLock("run-1") as lock:
			self.assertTrue(lock.acquired)
			self.assertFalse(procedure_lock.acquire_run_lock("run-1"))
		self.assertTrue(procedure_lock.acquire_run_lock("run-1"))

	def test_context_manager_reports_not_acquired_when_contended(self):
		procedure_lock.acquire_run_lock("run-1")
		with procedure_lock.ProcedureRunLock("run-1") as lock:
			self.assertFalse(lock.acquired)
		# A non-acquiring context manager must not release the other holder's lock.
		self.assertFalse(procedure_lock.acquire_run_lock("run-1"))

	def test_context_manager_releases_even_on_exception(self):
		with self.assertRaises(ValueError):
			with procedure_lock.ProcedureRunLock("run-1") as lock:
				self.assertTrue(lock.acquired)
				raise ValueError("boom")
		self.assertTrue(procedure_lock.acquire_run_lock("run-1"))

	def test_release_error_does_not_mask_body_exception(self):
		with patch.object(self.cache, "eval", side_effect=ResponseError("cleanup failed")):
			with self.assertRaisesRegex(ValueError, "body failed"):
				with procedure_lock.ProcedureRunLock("run-1") as lock:
					self.assertTrue(lock.acquired)
					raise ValueError("body failed")

	def test_renewal_error_does_not_interrupt_caller(self):
		owner = procedure_lock.acquire_run_lock("run-1")
		with patch.object(self.cache, "eval", side_effect=ResponseError("renewal failed")):
			procedure_lock.extend_run_lock("run-1", owner)

	def test_extend_does_not_raise_when_lock_missing(self):
		# extend_run_lock must be safe to call defensively; it must never raise into
		# the caller's execution loop even if the key already expired.
		procedure_lock.extend_run_lock("no-such-run", "expired-owner")

	def test_expired_owner_cannot_renew_or_release_successor(self):
		run_name = "run-1"
		key = procedure_lock._run_lock_key(run_name)
		prior_owner = procedure_lock.acquire_run_lock(run_name)
		self.assertTrue(prior_owner)
		self.cache.delete(key)
		successor = procedure_lock.acquire_run_lock(run_name)
		self.assertTrue(successor)
		self.assertNotEqual(prior_owner, successor)

		procedure_lock.extend_run_lock(run_name, prior_owner, ttl=80)
		procedure_lock.release_run_lock(run_name, prior_owner)
		self.assertEqual(self.cache.renewals, [])
		self.assertFalse(procedure_lock.acquire_run_lock(run_name))

		procedure_lock.extend_run_lock(run_name, successor, ttl=90)
		self.assertEqual(self.cache.renewals, [(key, 90)])
		procedure_lock.release_run_lock(run_name, successor)
		self.assertTrue(procedure_lock.acquire_run_lock(run_name))

	def test_lock_key_is_scoped_per_run_not_per_procedure(self):
		self.assertNotEqual(
			procedure_lock._run_lock_key("run-1"),
			procedure_lock._run_lock_key("run-2"),
		)


if __name__ == "__main__":
	unittest.main()
