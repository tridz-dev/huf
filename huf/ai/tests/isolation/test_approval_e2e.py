"""Approval enforcement end-to-end for SSH execution: parked payload integrity, expiry, identity binding.

The unit class runs anywhere (frappe mocked). ``TestApprovalOnBench`` exercises the real cache on a live site.
Note: the ``ssh-approval-requester`` worktree was not merged into this base; assertions here target the
parked-payload contract in ``ssh_execution`` only and must be re-checked if that work changes it.
"""

import unittest
from types import SimpleNamespace
from unittest import mock

from huf.ai.tools import ssh_execution as ssh

from .conftest import needs_bench


class _Cache:
	def __init__(self):
		self.store = {}

	def set_value(self, k, v, expires_in_sec=None):
		self.store[k] = v

	def get_value(self, k):
		return self.store.get(k)

	def delete_key(self, k):
		self.store.pop(k, None)


class _Throw(Exception):
	pass


def _stash(cache, name="APR-1", command="uptime", user="a@x.com", conn="c1", agent="ag"):
	with mock.patch.object(ssh, "frappe") as fr:
		fr.cache.return_value = cache
		ssh.stash_pending_execution(
			name,
			command=command,
			policy_snapshot={"isolation_tier": "Trusted"},
			acting_user=user,
			connection_name=conn,
			agent_name=agent,
		)


def _load(cache, doc):
	with mock.patch.object(ssh, "frappe") as fr:
		fr.cache.return_value = cache
		fr.ValidationError = ValueError
		fr.throw.side_effect = _Throw
		return ssh.load_pending_execution(doc)


class TestApprovalPayload(unittest.TestCase):
	def test_approved_payload_loads_with_acting_identity(self):
		cache = _Cache()
		_stash(cache)
		out = _load(cache, SimpleNamespace(name="APR-1", code_ref=ssh._sha256("uptime")))
		self.assertEqual(out["command"], "uptime")
		self.assertEqual(out["acting_user"], "a@x.com")

	def test_command_swapped_after_approval_is_refused(self):
		cache = _Cache()
		_stash(cache, command="uptime")
		with self.assertRaises(_Throw):
			_load(cache, SimpleNamespace(name="APR-1", code_ref=ssh._sha256("rm -rf /")))

	def test_cache_tampered_command_is_refused(self):
		import json

		cache = _Cache()
		_stash(cache, command="uptime")
		key = ssh._pending_execution_key("APR-1")
		payload = json.loads(cache.store[key])
		payload["command"] = "rm -rf /"
		cache.store[key] = json.dumps(payload)
		with self.assertRaises(_Throw):
			_load(cache, SimpleNamespace(name="APR-1", code_ref=ssh._sha256("uptime")))

	def test_expired_hold_raises_expired(self):
		with self.assertRaises(ssh.PendingExecutionExpired):
			_load(_Cache(), SimpleNamespace(name="APR-X", code_ref="x"))

	def test_corrupt_hold_raises_expired(self):
		cache = _Cache()
		cache.store[ssh._pending_execution_key("APR-1")] = "{not json"
		with self.assertRaises(ssh.PendingExecutionExpired):
			_load(cache, SimpleNamespace(name="APR-1", code_ref="x"))

	def test_missing_identity_fields_refused(self):
		for field in ("user", "conn", "agent"):
			with self.subTest(field):
				cache = _Cache()
				_stash(cache, **{field: ""})
				with self.assertRaises(_Throw):
					_load(cache, SimpleNamespace(name="APR-1", code_ref=ssh._sha256("uptime")))

	def test_approval_isolated_per_approval_name(self):
		cache = _Cache()
		_stash(cache, name="APR-1", command="uptime")
		with self.assertRaises(ssh.PendingExecutionExpired):
			_load(cache, SimpleNamespace(name="APR-2", code_ref=ssh._sha256("uptime")))

	def test_enqueue_clears_hold_once(self):
		cache = _Cache()
		_stash(cache)
		doc = SimpleNamespace(name="APR-1", agent_tool_call="ATC-1", code_ref=ssh._sha256("uptime"))
		payload = _load(cache, doc)
		with mock.patch.object(ssh, "frappe") as fr, mock.patch.object(ssh, "enqueue_execution") as enq:
			fr.cache.return_value = cache
			ssh.enqueue_approved_execution(doc, payload)
		enq.assert_called_once()
		with self.assertRaises(ssh.PendingExecutionExpired):  # replay of the same approval is impossible
			_load(cache, doc)

	def test_tier_gate_blocks_restricted_profile_for_ssh_when_enforced(self):
		from huf.ai.runtime import isolation as iso

		with self.assertRaises(iso.IsolationTierError):
			iso.assert_tier(
				SimpleNamespace(isolation_tier="Restricted", profile_name="P"), iso.KIND_SSH, enforce=True
			)


@needs_bench
class TestApprovalOnBench(unittest.TestCase):
	def test_real_cache_roundtrip_and_clear(self):
		import frappe

		name = "ISO-APR-TEST"
		ssh.stash_pending_execution(
			name,
			command="uptime",
			policy_snapshot={},
			acting_user="Administrator",
			connection_name="c",
			agent_name="a",
		)
		try:
			out = ssh.load_pending_execution(SimpleNamespace(name=name, code_ref=ssh._sha256("uptime")))
			self.assertEqual(out["acting_user"], "Administrator")
		finally:
			ssh.clear_pending_execution(name)
		with self.assertRaises(ssh.PendingExecutionExpired):
			ssh.load_pending_execution(SimpleNamespace(name=name, code_ref=ssh._sha256("uptime")))
		self.assertTrue(frappe.local.site)


if __name__ == "__main__":
	unittest.main()
