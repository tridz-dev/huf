"""Runtime Pool tests (T01-PR3). Unit tests use the in-memory admission
backend; ``TestRuntimePoolIntegration`` needs a bench (and redis)."""

import threading
import unittest
from unittest.mock import patch

import frappe

from huf.ai.runtime import admission as adm
from huf.ai.runtime import queues as q
from huf.ai.runtime.pools import Pool


def _pool(**kw):
	return Pool(name=kw.pop("name", "p1"), queue_name=kw.pop("queue_name", "huf-p1"), **kw)


class TestAdmission(unittest.TestCase):
	def setUp(self):
		adm.set_backend(adm.MemoryBackend())
		self.addCleanup(adm.set_backend, None)

	def test_unlimited_pool_always_admits(self):
		p = _pool()
		self.assertTrue(all(adm.try_admit(p, f"r{i}", "u") == adm.ADMITTED for i in range(20)))

	def test_cap_and_release(self):
		p = _pool(max_concurrency=2)
		self.assertEqual(adm.try_admit(p, "a", "u"), adm.ADMITTED)
		self.assertEqual(adm.try_admit(p, "b", "u"), adm.ADMITTED)
		self.assertEqual(adm.try_admit(p, "c", "u"), adm.WAIT)
		adm.release("p1", "a", "u")
		self.assertEqual(adm.try_admit(p, "c", "u"), adm.ADMITTED)

	def test_readmit_is_idempotent(self):
		p = _pool(max_concurrency=1)
		self.assertEqual(adm.try_admit(p, "a", "u"), adm.ADMITTED)
		self.assertEqual(adm.try_admit(p, "a", "u"), adm.ADMITTED)
		self.assertEqual(adm.try_admit(p, "b", "u"), adm.WAIT)

	def test_expired_member_self_heals(self):
		p = _pool(max_concurrency=1)
		adm.try_admit(p, "dead", "u", ttl=10, now=1000)
		self.assertEqual(adm.try_admit(p, "b", "u", now=1005), adm.WAIT)
		self.assertEqual(adm.try_admit(p, "b", "u", now=1011), adm.ADMITTED)

	def test_refresh_extends_membership(self):
		p = _pool(max_concurrency=1)
		adm.try_admit(p, "a", "u", ttl=10, now=1000)
		adm.refresh("p1", "a", "u", ttl=10, now=1009)
		self.assertEqual(adm.try_admit(p, "b", "u", now=1015), adm.WAIT)

	def test_tenant_quota_fails_fast_other_tenant_unaffected(self):
		p = _pool(max_concurrency=5, tenant_quota={"per_user": 1})
		self.assertEqual(adm.try_admit(p, "a", "alice"), adm.ADMITTED)
		self.assertEqual(adm.try_admit(p, "b", "alice"), adm.QUOTA)
		self.assertEqual(adm.try_admit(p, "c", "bob"), adm.ADMITTED)

	def test_role_quota_tightest_wins(self):
		quota = {"per_user": 3, "roles": {"Huf User": 1, "Other": 2}}
		self.assertEqual(adm.tenant_cap(quota, {"Huf User"}), 1)
		self.assertEqual(adm.tenant_cap(quota, {"Other"}), 2)
		self.assertEqual(adm.tenant_cap(quota, set()), 3)
		self.assertEqual(adm.tenant_cap(None, {"x"}), 0)
		self.assertEqual(adm.tenant_cap({"roles": {"R": 2}}, {"Z"}), 0)

	def test_cap_respected_under_concurrent_enqueue(self):
		p = _pool(max_concurrency=3)
		results, lock = [], threading.Lock()

		def go(i):
			r = adm.try_admit(p, f"r{i}", f"u{i}")
			with lock:
				results.append(r)

		threads = [threading.Thread(target=go, args=(i,)) for i in range(40)]
		[t.start() for t in threads]
		[t.join() for t in threads]
		self.assertEqual(results.count(adm.ADMITTED), 3)
		self.assertEqual(results.count(adm.WAIT), 37)
		self.assertEqual(len(adm.active_runs("p1")), 3)


class TestPoolRouting(unittest.TestCase):
	def _resolve(self, kind, pool, conf=None):
		with patch.object(q.frappe, "conf", dict(conf or {}), create=True), patch.object(q.frappe, "log_error"):
			return q.resolve_queue(kind, pool=pool)

	def test_no_pool_is_legacy(self):
		self.assertEqual(self._resolve("agent_run_interactive", None), ("default", None))

	def test_pool_queue_and_priority_suffix(self):
		self.assertEqual(self._resolve("agent_run_interactive", _pool())[0], "huf-p1")
		self.assertEqual(self._resolve("agent_run_interactive", _pool(priority="High"))[0], "huf-p1-high")
		self.assertEqual(self._resolve("agent_run_background", _pool(priority="Low"))[0], "huf-p1-low")

	def test_pool_wins_over_queue_map(self):
		conf = {"huf_queue_map": {"agent_run_interactive": "huf-interactive"}}
		self.assertEqual(self._resolve("agent_run_interactive", _pool(), conf)[0], "huf-p1")

	def test_pool_does_not_reroute_other_kinds(self):
		self.assertEqual(self._resolve("code_execution", _pool())[0], "code-execution")

	def test_invalid_pool_queue_falls_back(self):
		self.assertEqual(self._resolve("agent_run_interactive", _pool(queue_name="Bad Name"))[0], "default")


class TestPoolPermissions(unittest.TestCase):
	def test_capability_registered_and_in_roles(self):
		from huf.permissions import CAPABILITIES, DEFAULT_ROLE_CAPABILITIES

		self.assertIn("runtime_pool.manage", CAPABILITIES)
		self.assertIn("runtime_pool.manage", DEFAULT_ROLE_CAPABILITIES["Huf Admin"])
		self.assertIn("runtime_pool.manage", DEFAULT_ROLE_CAPABILITIES["Huf Manager"])
		self.assertNotIn("runtime_pool.manage", DEFAULT_ROLE_CAPABILITIES["Huf User"])


class TestRuntimePoolIntegration(unittest.TestCase):
	"""Needs a bench: real doctype, validation, permission denial, resolution."""

	@classmethod
	def setUpClass(cls):
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _mk(self, **kw):
		d = frappe.get_doc({"doctype": "Runtime Pool", "pool_name": kw.pop("pool_name", "t-pool"),
			"queue_name": kw.pop("queue_name", "huf-t"), **kw})
		return d.insert()

	def test_validation(self):
		with self.assertRaises(frappe.ValidationError):
			self._mk(queue_name="Bad Queue")
		with self.assertRaises(frappe.ValidationError):
			self._mk(queue_name="x" * 38, priority="High")  # suffix pushes past 40
		with self.assertRaises(frappe.ValidationError):
			self._mk(max_concurrency=-1)
		with self.assertRaises(frappe.ValidationError):
			self._mk(tenant_quota='{"per_user": -1}')
		with self.assertRaises(frappe.ValidationError):
			self._mk(tenant_quota='[1]')
		with self.assertRaises(frappe.ValidationError):
			self._mk(required_capabilities=[{"capability": "gpu"}, {"capability": "gpu"}])

	def test_resolution_precedence_and_disabled(self):
		from huf.ai.runtime.pools import load_pool, resolve_pool

		self._mk(pool_name="t-a", queue_name="huf-a", max_concurrency=1, tenant_quota='{"per_user": 2}',
			required_capabilities=[{"capability": "gpu"}])
		self._mk(pool_name="t-b", queue_name="huf-b")
		p = load_pool("t-a")
		self.assertEqual((p.queue, p.max_concurrency, p.tenant_quota, p.required_capabilities),
			("huf-a", 1, {"per_user": 2}, ["gpu"]))
		agent = frappe.db.get_value("Agent", {}, "name")
		if agent:
			prev = frappe.db.get_value("Agent", agent, ["runtime_pool", "execution_profile"], as_dict=True)
			frappe.db.set_value("Agent", agent, "runtime_pool", "t-b")
			self.assertEqual(resolve_pool(agent).name, "t-b")
			frappe.db.set_value("Agent", agent, "runtime_pool", None)
			self.assertEqual(resolve_pool(agent) is None or resolve_pool(agent).name != "t-b", True)
			frappe.db.set_value("Agent", agent, "runtime_pool", prev.runtime_pool)
		frappe.db.set_value("Runtime Pool", "t-a", "disabled", 1)
		frappe.clear_document_cache("Runtime Pool", "t-a")
		self.assertIsNone(load_pool("t-a"))
		self.assertIsNone(load_pool("does-not-exist"))

	def test_permission_denied_without_capability(self):
		pool = self._mk(pool_name="t-perm", queue_name="huf-perm")
		user = "pool-test-user@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "Pool", "send_welcome_email": 0}).insert()
		frappe.set_user(user)
		self.assertFalse(pool.has_permission("write"))
		self.assertFalse(pool.has_permission("create"))
		self.assertFalse(pool.has_permission("delete"))
		self.assertTrue(pool.has_permission("read"))

	def test_manage_capability_allows_write(self):
		pool = self._mk(pool_name="t-cap", queue_name="huf-cap")
		with patch("huf.permissions.has_capability", return_value=True):
			frappe.set_user("pool-test-user@example.com") if frappe.db.exists("User", "pool-test-user@example.com") else None
			self.assertTrue(pool.has_permission("write"))

	def test_list_pools_api_and_status(self):
		from huf.ai.runtime.api import list_pools

		self._mk(pool_name="t-api", queue_name="huf-api", max_concurrency=2)
		rows = {r["pool"]: r for r in list_pools()}
		self.assertEqual(rows["t-api"]["max_concurrency"], 2)
		self.assertEqual(rows["t-api"]["active"], 0)

	def test_redis_backend_cap(self):
		backend = adm.RedisBackend()
		adm.set_backend(backend)
		self.addCleanup(adm.set_backend, None)
		p = _pool(name="t-redis", max_concurrency=1)
		try:
			self.assertEqual(adm.try_admit(p, "r1", "u"), adm.ADMITTED)
			self.assertEqual(adm.try_admit(p, "r2", "u"), adm.WAIT)
			adm.release("t-redis", "r1", "u")
			self.assertEqual(adm.try_admit(p, "r2", "u"), adm.ADMITTED)
		finally:
			adm.release("t-redis", "r1", "u")
			adm.release("t-redis", "r2", "u")

	def test_no_pool_agent_resolves_none(self):
		from huf.ai.runtime.pools import resolve_pool

		self.assertIsNone(resolve_pool(None))
		self.assertIsNone(resolve_pool("no-such-agent"))


class TestDrainWiring(unittest.TestCase):
	"""``_drain_run`` honours admission outcomes without executing the run."""

	def _run(self, outcome):
		from types import SimpleNamespace

		from huf.ai.agent import integration as ig

		run = SimpleNamespace(name="RUN-X", agent="a", owner="u@example.com", conversation="c")
		with patch("huf.ai.run_control.is_run_cancelled", return_value=False), \
			patch("huf.ai.runtime.pools.admit_run", return_value=(outcome, _pool())), \
			patch.object(ig, "_fail_queued_run") as fail, \
			patch.object(ig, "_execute_agent_run") as execute:
			result = ig._drain_run(run, "lock")
		return ig, result, fail, execute

	def test_wait_defers_without_running(self):
		ig, result, fail, execute = self._run(adm.WAIT)
		self.assertIs(result, ig._POOL_DEFERRED)
		fail.assert_not_called()
		execute.assert_not_called()

	def test_quota_fails_fast(self):
		ig, result, fail, execute = self._run(adm.QUOTA)
		self.assertIsNone(result)
		fail.assert_called_once()
		self.assertIn("quota", fail.call_args[0][1].lower())
		execute.assert_not_called()
