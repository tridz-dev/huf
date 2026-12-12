"""E2B provider (T01-PR15): recorded-fixture contract tests, no live network.

Pure unit tests use a fake HTTP layer replaying ``fixtures/e2b``. ``TestProfileIntegration``
needs a bench (Execution Profile doctype).
"""

import json
import os
import unittest
from unittest.mock import patch

from huf.ai.runtime import isolation
from huf.ai.runtime.providers import ProviderError, SandboxRequest, get_provider, list_providers
from huf.ai.runtime.providers import e2b

FX = os.path.join(os.path.dirname(__file__), "fixtures", "e2b")
CONF = {"huf_e2b_provider_enabled": 1, "huf_e2b_api_key": "sk-test-key"}


def fx(name):
	with open(os.path.join(FX, name)) as f:
		return f.read()


class FakeE2B:
	"""Replays fixtures and records calls. ``exec_behavior`` may be 'ok', 'error', 'timeout'."""

	def __init__(self, exec_behavior="ok", create_status=200, tick=0.0):
		self.calls = []
		self.exec_behavior = exec_behavior
		self.create_status = create_status
		self.live = set()
		self.now = 0.0
		self.tick = tick

	def clock(self):
		return self.now

	def __call__(self, method, url, headers, body, timeout):
		self.calls.append((method, url, headers, body, timeout))
		self.now += self.tick
		if method == "POST" and url.endswith("/sandboxes"):
			if self.create_status >= 400:
				return self.create_status, "{}"
			self.live.add("isb123abc")
			return 200, fx("create_ok.json")
		if method == "POST" and url.endswith("/execute"):
			if self.exec_behavior == "timeout":
				self.now += timeout
				raise TimeoutError("timed out")
			return 200, fx("execute_ok.ndjson" if self.exec_behavior == "ok" else "execute_error.ndjson")
		if method == "DELETE":
			self.live.discard(url.rsplit("/", 1)[1])
			return 204, ""
		if method == "GET":
			self.live.add("isb999zzz")
			return 200, fx("list_by_run.json")
		raise AssertionError(url)

	def kills(self):
		return [c for c in self.calls if c[0] == "DELETE"]


def provider(fake):
	return e2b.E2BProvider(http=fake, clock=fake.clock)


def req(**kw):
	kw.setdefault("run_id", "run-1")
	kw.setdefault("code", "print('hello')")
	return SandboxRequest(**kw)


def conf_patch(extra=None):
	conf = dict(CONF, **(extra or {}))
	return patch.object(e2b, "_conf", side_effect=lambda k, d=None: conf.get(k, d))


class TestRegistryAndTier(unittest.TestCase):
	def test_registered_untrusted_capable(self):
		caps = list_providers()["e2b"]
		self.assertEqual(caps["max_tier"], "Untrusted")
		self.assertFalse(caps["network_isolation"])
		self.assertEqual(get_provider("e2b").name, "e2b")

	def test_isolation_matrix(self):
		self.assertIn("e2b", isolation.PROVIDERS)
		self.assertIn("e2b", isolation.IMPLEMENTED_PROVIDERS)
		self.assertTrue(isolation.tier_allowed_for_provider("Untrusted", "e2b"))
		self.assertFalse(isolation.tier_allowed_for_provider("Untrusted", "local_python"))


class TestConfig(unittest.TestCase):
	def test_valid(self):
		self.assertEqual(e2b.parse_config('{"template": "t1", "cost_limit": 0.5}')["cost_limit"], 0.5)
		self.assertEqual(e2b.parse_config(None), {})

	def test_rejects_bad(self):
		for bad in ('{"nope": 1}', "[1]", "not json", '{"cpu": -1}', '{"cpu": true}',
				'{"cost_limit": 0}', '{"template": "a b;rm"}', '{"persistence": true}'):
			with self.assertRaises(ProviderError, msg=bad):
				e2b.parse_config(bad)

	def test_network_policy_refused(self):
		with self.assertRaises(ProviderError):
			e2b.validate_profile(None, "Some Policy")
		self.assertEqual(e2b.validate_profile('{"cpu": 2}', None), {"cpu": 2})


class TestGates(unittest.TestCase):
	def test_disabled_by_default(self):
		fake = FakeE2B()
		with conf_patch({"huf_e2b_provider_enabled": 0}):
			with self.assertRaises(ProviderError):
				provider(fake).run(req())
		self.assertEqual(fake.calls, [])

	def test_no_api_key(self):
		with conf_patch({"huf_e2b_api_key": None}), self.assertRaises(ProviderError):
			provider(FakeE2B()).run(req())

	def test_broker_and_network_policy_refused(self):
		fake = FakeE2B()
		with conf_patch():
			with self.assertRaises(ProviderError):
				provider(fake).run(req(needs_broker=True))
			with self.assertRaises(ProviderError):
				provider(fake).run(req(network_policy="P"))
		self.assertEqual(fake.calls, [])

	def test_bad_run_id_and_template_allowlist_and_http_url(self):
		fake = FakeE2B()
		with conf_patch():
			with self.assertRaises(ProviderError):
				provider(fake).run(req(run_id="../x"))
		with conf_patch({"huf_e2b_template_allowlist": ["other"]}), self.assertRaises(ProviderError):
			provider(fake).run(req(provider_config={"template": "t1"}))
		with conf_patch({"huf_e2b_api_url": "http://evil"}), self.assertRaises(ProviderError):
			provider(fake).run(req())


class TestContract(unittest.TestCase):
	def test_ok_run_creates_executes_kills(self):
		fake = FakeE2B()
		with conf_patch():
			res = provider(fake).run(req(provider_config={"template": "t1", "cpu": 2, "memory_mb": 512}))
		self.assertEqual(res.exit_status, "Ok")
		self.assertEqual(res.stdout, "hello\n")
		self.assertEqual(res.stderr, "warn\n")
		create = fake.calls[0]
		self.assertEqual(create[3]["templateID"], "t1")
		self.assertEqual(create[3]["cpuCount"], 2)
		self.assertEqual(create[3]["metadata"], {"huf_run": "run-1"})
		self.assertEqual(create[2]["X-API-Key"], "sk-test-key")
		self.assertTrue(fake.calls[1][1].startswith("https://49999-isb123abc.e2b.app"))
		self.assertEqual(len(fake.kills()), 1)
		self.assertEqual(fake.live, set())

	def test_api_key_never_in_sandbox_payloads(self):
		fake = FakeE2B()
		with conf_patch():
			provider(fake).run(req())
		for _m, _u, _h, body, _t in fake.calls:
			self.assertNotIn("sk-test-key", json.dumps(body))

	def test_error_event(self):
		fake = FakeE2B("error")
		with conf_patch():
			res = provider(fake).run(req())
		self.assertEqual(res.exit_status, "Error")
		self.assertIn("ZeroDivisionError", res.stderr)
		self.assertEqual(len(fake.kills()), 1)

	def test_create_failure_leaves_nothing(self):
		fake = FakeE2B(create_status=500)
		with conf_patch(), self.assertRaises(ProviderError):
			provider(fake).run(req())
		self.assertEqual(fake.kills(), [])

	def test_output_truncated(self):
		fake = FakeE2B()
		with conf_patch():
			res = provider(fake).run(req(limits={"max_output_bytes": 3}))
		self.assertTrue(res.output_truncated)
		self.assertEqual(res.stdout, "hel")

	def test_wall_timeout(self):
		fake = FakeE2B("timeout")
		with conf_patch():
			res = provider(fake).run(req(limits={"max_wall_time_s": 5}))
		self.assertEqual(res.exit_status, "Timeout")
		self.assertTrue(res.limits_hit)
		self.assertEqual(len(fake.kills()), 1)


class TestCostLimit(unittest.TestCase):
	def test_hard_cost_limit_kills(self):
		fake = FakeE2B("timeout")
		cfg = {"cost_limit": 0.01, "cost_per_second": 0.001}  # affords 10s of 30s wall
		with conf_patch():
			res = provider(fake).run(req(provider_config=cfg, limits={"max_wall_time_s": 30}))
		self.assertEqual(res.exit_status, "Killed")
		self.assertTrue(res.limits_hit)
		self.assertIn("cost_limit", res.stderr)
		self.assertEqual(fake.calls[1][4], 10.0)  # exec deadline clamped to what the limit buys
		self.assertEqual(len(fake.kills()), 1)
		self.assertLessEqual(res.cost_usd, 0.0101)

	def test_cost_reported_when_within_limit(self):
		fake = FakeE2B(tick=1.0)
		with conf_patch():
			res = provider(fake).run(req(provider_config={"cost_limit": 5, "cost_per_second": 0.01}))
		self.assertEqual(res.exit_status, "Ok")
		self.assertGreater(res.cost_usd, 0)

	def test_wall_wins_when_cheaper(self):
		fake = FakeE2B()
		with conf_patch():
			provider(fake).run(req(provider_config={"cost_limit": 100}, limits={"max_wall_time_s": 7}))
		self.assertEqual(fake.calls[1][4], 7.0)


class TestCancelCleanup(unittest.TestCase):
	def test_cancel_kills_tracked_and_listed_sandboxes(self):
		fake = FakeE2B()
		p = provider(fake)
		p._sandboxes["run-1"] = "isb123abc"
		with conf_patch():
			self.assertTrue(p.cancel("run-1"))
		killed = {c[1].rsplit("/", 1)[1] for c in fake.kills()}
		self.assertEqual(killed, {"isb123abc", "isb999zzz"})
		self.assertEqual(fake.live, set())

	def test_cancel_rejects_bad_run_id(self):
		with self.assertRaises(ProviderError):
			provider(FakeE2B()).cancel("a;b")

	def test_cleanup_swallows_errors(self):
		def boom(*a, **k):
			raise ProviderError("down")

		with conf_patch():
			e2b.E2BProvider(http=boom).cleanup("run-1")

	def test_kill_called_even_when_execute_raises(self):
		fake = FakeE2B()
		orig = fake.__call__

		def http(method, url, *a):
			if url.endswith("/execute"):
				raise ProviderError("boom")
			return orig(method, url, *a)

		with conf_patch(), self.assertRaises(ProviderError):
			e2b.E2BProvider(http=http).run(req())
		self.assertEqual(len(fake.kills()), 1)


class TestProfileIntegration(unittest.TestCase):
	"""Needs a bench."""

	def _doc(self, name, **kw):
		import frappe

		d = frappe.get_doc({"doctype": "Execution Profile", "profile_name": name, "provider": "e2b",
			"isolation_tier": "Untrusted", **kw})
		return d

	def test_untrusted_e2b_profile_saves_with_config(self):
		import frappe

		d = self._doc("t01pr15-ok", provider_config=json.dumps({"template": "t1", "cost_limit": 1}))
		d.insert(ignore_permissions=True)
		try:
			self.assertEqual(frappe.db.get_value("Execution Profile", d.name, "provider"), "e2b")
		finally:
			frappe.delete_doc("Execution Profile", d.name, force=True)
			frappe.db.commit()

	def test_bad_config_and_network_policy_refused(self):
		import frappe

		with self.assertRaises(frappe.ValidationError):
			self._doc("t01pr15-bad", provider_config='{"bogus": 1}').validate()
		with self.assertRaises(frappe.ValidationError):
			self._doc("t01pr15-bad2", network_policy="x-nonexistent").validate()

	def test_local_python_untrusted_still_refused(self):
		import frappe

		with self.assertRaises(frappe.ValidationError):
			self._doc("t01pr15-lp", provider="local_python").validate()

	def test_snapshot_carries_provider_config(self):
		import frappe

		from huf.ai.tools import code_execution as ce

		d = self._doc("t01pr15-snap", provider_config='{"template": "t1"}')
		snap = ce._build_profile_snapshot(d)
		self.assertEqual(snap["provider"], "e2b")
		self.assertEqual(snap["provider_config"], {"template": "t1"})

	def test_cost_recorded_in_resource_usage(self):
		from unittest.mock import MagicMock, patch

		from huf.ai.tools import code_execution as ce
		from huf.ai.tools.execution_sandbox import ExecutionResult

		res = ExecutionResult(
			exit_status="Ok", stdout="x", stderr="", cpu_s=0.0, wall_s=1.0,
			mem_mb_peak=None, output_bytes=1, limits_hit=False, output_truncated=False,
		)
		res.cost_usd = 0.0123
		call = MagicMock()
		with patch("huf.ai.conversation_manager.sync_tool_status_to_message"):
			ce._apply_result(call, res, 1000)
		self.assertEqual(call.resource_usage["cost_usd"], 0.0123)
