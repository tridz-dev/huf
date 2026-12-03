"""A run's policy snapshot is frozen: editing the profile mid-run never loosens or tightens an in-flight run."""

import copy
import unittest
from types import SimpleNamespace
from unittest import mock

from huf.ai.tools import ssh_execution as ssh


def _profile(**kw):
	base = dict(
		approval_mode="Ask Every Time", isolation_tier="Restricted", network_policy="Deny All", disabled=0
	)
	base.update(kw)
	return SimpleNamespace(**base)


def _conn():
	return SimpleNamespace(name="conn1", host="10.0.0.5", port=22)


class TestPolicySnapshotFrozen(unittest.TestCase):
	def _snap(self, profile, timeout=30):
		with mock.patch.object(ssh, "_profile_for_ssh", return_value=profile):
			return ssh._build_policy_snapshot(SimpleNamespace(), _conn(), timeout)

	def test_snapshot_is_detached_from_profile(self):
		profile = _profile()
		snap = self._snap(profile)
		frozen = copy.deepcopy(snap)
		profile.approval_mode = "Never Ask"
		profile.isolation_tier = "Trusted"
		profile.network_policy = "Allow All"
		self.assertEqual(snap, frozen)

	def test_snapshot_values_reflect_profile_at_build_time(self):
		snap = self._snap(_profile(approval_mode="Never Ask", isolation_tier="Trusted"))
		self.assertEqual(snap["approval_mode"], "Never Ask")
		self.assertEqual(snap["isolation_tier"], "Trusted")

	def test_no_profile_defaults_fail_closed(self):
		snap = self._snap(None)
		self.assertEqual(snap["approval_mode"], "Ask Every Time")
		self.assertEqual(snap["isolation_tier"], "Restricted")

	def test_timeout_bounded_into_snapshot(self):
		self.assertEqual(self._snap(_profile(), timeout=45)["limits"]["execution_timeout_seconds"], 45)

	def test_stash_roundtrip_preserves_original_snapshot_after_profile_change(self):
		store = {}
		cache = SimpleNamespace(
			set_value=lambda k, v, expires_in_sec=None: store.__setitem__(k, v),
			get_value=lambda k: store.get(k),
			delete_key=lambda k: store.pop(k, None),
		)
		profile = _profile()
		snap = self._snap(profile)
		cmd = "ls /tmp"
		with mock.patch.object(ssh, "frappe") as fr:
			fr.cache.return_value = cache
			ssh.stash_pending_execution(
				"APR-1",
				command=cmd,
				policy_snapshot=snap,
				acting_user="a@x.com",
				connection_name="conn1",
				agent_name="ag",
			)
			profile.isolation_tier = "Trusted"  # policy loosened after approval was requested
			doc = SimpleNamespace(name="APR-1", code_ref=ssh._sha256(cmd))
			loaded = ssh.load_pending_execution(doc)
		self.assertEqual(loaded["policy_snapshot"]["isolation_tier"], "Restricted")
		self.assertEqual(loaded["policy_snapshot"], snap)

	def test_sandbox_limits_are_per_call_arguments(self):
		"""run_sandboxed takes limits by value: mutating the dict after launch cannot alter the running child."""
		from huf.ai.tools import execution_sandbox as sb

		limits = {"max_wall_time_s": 5}
		with mock.patch.object(sb, "_supervise_child", return_value="r") as sup:
			sb.run_sandboxed("1", limits, None)
		self.assertEqual(sup.call_args.args[1], {"max_wall_time_s": 5})


if __name__ == "__main__":
	unittest.main()
