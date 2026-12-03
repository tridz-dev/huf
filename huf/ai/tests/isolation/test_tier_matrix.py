"""Tool-kind x isolation-tier matrix (hooks T01-PR2): the full table is pinned in one place."""

import unittest
from types import SimpleNamespace

from huf.ai.runtime import isolation as iso

TIERS = ("Trusted", "Restricted", "Untrusted")
# kind -> tiers that may run it (enforced)
EXPECTED = {
	iso.KIND_PYTHON: {"Trusted", "Restricted"},
	iso.KIND_SSH: {"Trusted"},
	iso.KIND_DOCKER_CLI: {"Trusted"},
	iso.KIND_SANDBOX_CONTAINER: {"Trusted", "Restricted", "Untrusted"},
	"unknown-kind": {"Trusted"},
}


class TestTierMatrix(unittest.TestCase):
	def test_enforced_matrix(self):
		for kind, allowed in EXPECTED.items():
			for tier in TIERS:
				with self.subTest(kind=kind, tier=tier):
					profile = SimpleNamespace(isolation_tier=tier, profile_name="P")
					if tier in allowed:
						self.assertTrue(iso.assert_tier(profile, kind, enforce=True)["allowed"])
					else:
						with self.assertRaises(iso.IsolationTierError):
							iso.assert_tier(profile, kind, enforce=True)

	def test_no_profile_is_restricted_so_ssh_denied(self):
		with self.assertRaises(iso.IsolationTierError):
			iso.assert_tier(None, iso.KIND_SSH, enforce=True)

	def test_garbage_tier_fails_closed_to_restricted(self):
		with self.assertRaises(iso.IsolationTierError):
			iso.assert_tier(SimpleNamespace(isolation_tier="root"), iso.KIND_DOCKER_CLI, enforce=True)


if __name__ == "__main__":
	unittest.main()
