"""Pure tests for the capabilities payload and the author/admin/run permission matrix."""

import unittest
from unittest import mock

from huf.ai.decision.api import read

MATRIX = {
	"run_user": {"decision.run"},
	"author_user": {"decision.run", "decision.author"},
	"admin_user": {"decision.run", "decision.author", "decision.admin"},
	"nobody": set(),
}


def _fake_has_capability(user, capability):
	return capability in MATRIX.get(user, set())


class TestCapabilitiesPayload(unittest.TestCase):
	def _build(self, user, enabled=True):
		with mock.patch("huf.permissions.has_capability", _fake_has_capability):
			return read.capabilities_for(user, enabled)

	def test_run_only(self):
		out = self._build("run_user")
		self.assertEqual((out["can_run"], out["can_author"], out["can_admin"]), (True, False, False))

	def test_author_is_not_admin(self):
		out = self._build("author_user")
		self.assertTrue(out["can_author"])
		self.assertFalse(out["can_admin"])

	def test_admin_holds_all(self):
		out = self._build("admin_user")
		self.assertTrue(all(out["capabilities"].values()))

	def test_none_is_all_false_and_runtime_flag_passes_through(self):
		out = self._build("nobody", enabled=False)
		self.assertFalse(any(out["capabilities"].values()))
		self.assertFalse(out["runtime_enabled"])


class TestGatedEndpointsMatrix(unittest.TestCase):
	"""author is denied admin-only endpoints; admin and author pass their own gates."""

	def _call(self, user, fn, *args):
		def _throw(msg, exc=Exception):
			raise exc(msg)

		with mock.patch("huf.ai.decision.api.common.has_capability", _fake_has_capability), mock.patch(
			"frappe.session", mock.Mock(user=user)
		), mock.patch("frappe.throw", _throw), mock.patch("huf.ai.decision.api.common._", lambda m: m):
			return fn(*args)

	def test_set_api_access_denied_for_author(self):
		import frappe

		from huf.ai.decision.api import policy

		with self.assertRaises(frappe.PermissionError):
			self._call("author_user", policy.set_api_access, "p", 1)

	def test_save_model_denied_for_run(self):
		import frappe

		with self.assertRaises(frappe.PermissionError):
			self._call("run_user", read.save_decision_model, "m", "{}")


if __name__ == "__main__":
	unittest.main()
