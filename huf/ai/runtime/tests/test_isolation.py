"""Isolation tier matrix + enforcement (T01-PR2). Pure unit tests; no bench needed."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai.runtime import isolation as iso
from huf.ai.runtime.isolation import Tier


def _p(tier, name="P"):
	return SimpleNamespace(isolation_tier=tier, profile_name=name)


class TestMatrix(unittest.TestCase):
	def test_required(self):
		self.assertEqual(iso.required_tier(iso.KIND_PYTHON), Tier.RESTRICTED)
		self.assertEqual(iso.required_tier(iso.KIND_SSH), Tier.TRUSTED)
		self.assertEqual(iso.required_tier(iso.KIND_DOCKER_CLI), Tier.TRUSTED)
		self.assertEqual(iso.required_tier(iso.KIND_SANDBOX_CONTAINER), Tier.UNTRUSTED)
		self.assertEqual(iso.required_tier("mystery"), Tier.TRUSTED)  # fail closed

	def test_satisfies(self):
		self.assertTrue(iso.satisfies("Trusted", "Trusted"))
		self.assertTrue(iso.satisfies("Trusted", "Restricted"))
		self.assertTrue(iso.satisfies("Restricted", "Restricted"))
		self.assertFalse(iso.satisfies("Restricted", "Trusted"))
		self.assertFalse(iso.satisfies("Untrusted", "Restricted"))
		self.assertTrue(iso.satisfies("Untrusted", "Untrusted"))

	def test_unknown_tier_is_restricted(self):
		self.assertEqual(iso.coerce_tier(None), Tier.RESTRICTED)
		self.assertEqual(iso.coerce_tier("bogus"), Tier.RESTRICTED)
		self.assertEqual(iso.coerce_tier(" trusted "), Tier.TRUSTED)
		self.assertEqual(iso.profile_tier(None), Tier.RESTRICTED)

	def test_provider_rules(self):
		self.assertFalse(iso.tier_allowed_for_provider("Untrusted", "local_python"))
		self.assertTrue(iso.tier_allowed_for_provider("Restricted", "local_python"))
		self.assertTrue(iso.tier_allowed_for_provider("Untrusted", "docker_local"))
		self.assertEqual(iso.max_tier_for_provider("local_python"), Tier.RESTRICTED)
		self.assertEqual(iso.max_tier_for_provider("ssh"), Tier.TRUSTED)


class TestAssertTier(unittest.TestCase):
	def setUp(self):
		p = patch.object(iso, "_audit")
		self.audit = p.start()
		self.addCleanup(p.stop)

	def test_ok_no_audit(self):
		r = iso.assert_tier(_p("Trusted"), iso.KIND_SSH, enforce=True)
		self.assertTrue(r["allowed"])
		self.audit.assert_not_called()

	def test_warn_mode_allows_and_audits(self):
		r = iso.assert_tier(_p("Restricted"), iso.KIND_SSH, enforce=False)
		self.assertTrue(r["allowed"])
		self.assertIn("requires Trusted", r["message"])
		self.audit.assert_called_once()

	def test_enforce_raises_and_audits(self):
		with self.assertRaises(iso.IsolationTierError):
			iso.assert_tier(_p("Restricted"), iso.KIND_DOCKER_CLI, enforce=True)
		self.audit.assert_called_once()

	def test_no_profile_is_restricted(self):
		with self.assertRaises(iso.IsolationTierError):
			iso.assert_tier(None, iso.KIND_SSH, enforce=True)

	def test_python_ok_for_restricted(self):
		self.assertTrue(iso.assert_tier(_p("Restricted"), iso.KIND_PYTHON, enforce=True)["allowed"])

	def test_flag_default_off(self):
		with patch("frappe.conf", {}, create=True):
			self.assertFalse(iso.enforcement_enabled())
		with patch("frappe.conf", {"huf_enforce_isolation_tier": 1}, create=True):
			self.assertTrue(iso.enforcement_enabled())


class TestDockerArgs(unittest.TestCase):
	def test_rejects(self):
		bad = [
			["run", "--privileged", "img"],
			["run", "-v", "/var/run/docker.sock:/var/run/docker.sock", "img"],
			["run", "-v", "/:/host", "img"],
			["run", "--pid=host", "img"],
			["run", "--network", "host", "img"],
			["run", "--net=host", "img"],
			["run", "--cap-add", "ALL", "img"],
		]
		for argv in bad:
			self.assertIsNotNone(iso.reject_docker_args(argv), argv)

	def test_allows_safe(self):
		self.assertIsNone(iso.reject_docker_args(["run", "-d", "-v", "/data/app:/app", "--network", "bridge", "img"]))


class TestImportGuard(unittest.TestCase):
	def test_module_import_is_frappe_free(self):
		import pathlib
		import re

		src = pathlib.Path(iso.__file__).read_text()
		top = [l for l in src.splitlines() if re.match(r"^(import|from) frappe", l)]
		self.assertEqual(top, [])


if __name__ == "__main__":
	unittest.main()
