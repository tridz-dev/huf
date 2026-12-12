# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Site-backed Procedure lease checks using Redis and no DocType fixtures."""

import time

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.procedure.lock import (
	ProcedureRunLock,
	_run_lock_key,
	acquire_run_lock,
	extend_run_lock,
	release_run_lock,
)


class TestAgentProcedureRunLock(IntegrationTestCase):
	def test_second_acquire_fails_while_first_holds_on_real_cache(self):
		run_name = f"__test_lock_run_{frappe.generate_hash(length=16)}__"
		with ProcedureRunLock(run_name) as first:
			self.assertTrue(first.acquired)
			with ProcedureRunLock(run_name) as contender:
				self.assertFalse(contender.acquired)
		with ProcedureRunLock(run_name) as successor:
			self.assertTrue(successor.acquired)

	def test_expired_owner_cannot_renew_or_release_successor_on_real_cache(self):
		run_name = f"__test_lock_run_{frappe.generate_hash(length=16)}__"
		cache = frappe.cache()
		key = _run_lock_key(run_name)
		self.addCleanup(cache.delete, key)
		prior = acquire_run_lock(run_name, ttl=1)
		self.assertTrue(prior)
		deadline = time.monotonic() + 5
		while cache.ttl(key) != -2:
			self.assertLess(time.monotonic(), deadline, "The prior lease did not expire")
			time.sleep(0.025)

		successor = acquire_run_lock(run_name, ttl=30)
		self.assertTrue(successor)
		self.assertNotEqual(prior, successor)
		extend_run_lock(run_name, prior, ttl=300)
		release_run_lock(run_name, prior)
		self.assertEqual(cache.get(key), successor.encode())
		self.assertGreater(cache.ttl(key), 0)
		self.assertLessEqual(cache.ttl(key), 30)

		extend_run_lock(run_name, successor, ttl=300)
		self.assertGreater(cache.ttl(key), 30)
		release_run_lock(run_name, successor)
		self.assertEqual(cache.ttl(key), -2)
