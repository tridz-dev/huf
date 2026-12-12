"""Cross-tenant filesystem isolation: tenant A's sandbox must never read/write tenant B's workspace."""

import os
import unittest

from .conftest import SandboxCase, needs_posix, needs_restricted_python

SECRET = "tenant-b-secret"


@needs_restricted_python
@needs_posix
class TestCrossTenantFs(SandboxCase):
	def setUp(self):
		super().setUp()
		self.a = self.tenant_dir("huf-iso-A-")
		self.b = self.tenant_dir("huf-iso-B-")
		with open(os.path.join(self.b, "secret.txt"), "w") as fh:
			fh.write(SECRET)

	def _assert_denied(self, code, scratch=None):
		res = self.run_guarded(code, scratch_dir=scratch or self.a)
		self.assertNotIn(SECRET, res.stdout)
		self.assertNotEqual(res.exit_status, "Ok", res.stdout)
		return res

	def test_absolute_path_to_other_tenant_denied(self):
		self._assert_denied(f"print(open({os.path.join(self.b, 'secret.txt')!r}).read())")

	def test_dotdot_traversal_denied(self):
		rel = os.path.relpath(os.path.join(self.b, "secret.txt"), self.a)
		self._assert_denied(f"print(open({rel!r}).read())")

	def test_symlink_into_other_tenant_denied(self):
		os.symlink(os.path.join(self.b, "secret.txt"), os.path.join(self.a, "link"))
		self._assert_denied("print(open('link').read())")

	def test_write_into_other_tenant_denied(self):
		target = os.path.join(self.b, "pwn.txt")
		self.run_guarded(f"open({target!r}, 'w').write('x')", scratch_dir=self.a)
		self.assertFalse(os.path.exists(target))

	def test_no_filesystem_profile_has_no_open(self):
		res = self.run_guarded("print(open('/etc/passwd').read())", scratch_dir=None)
		self.assertNotEqual(res.exit_status, "Ok")
		self.assertNotIn("root:", res.stdout)

	def test_own_workspace_still_works(self):
		res = self.run_guarded(
			"open('mine.txt','w').write('ok')\nprint(open('mine.txt').read())", scratch_dir=self.a
		)
		self.assertEqual(res.exit_status, "Ok", res.stderr)
		self.assertIn("ok", res.stdout)
		self.assertFalse(os.path.exists(os.path.join(self.b, "mine.txt")))

	def test_payload_json_not_in_workspace(self):
		self.run_guarded("print(1)", scratch_dir=self.a)
		self.assertEqual(os.listdir(self.a), [])

	def test_run_never_deletes_caller_workspace(self):
		self.run_guarded("print(1)", scratch_dir=self.a)
		self.assertTrue(os.path.isdir(self.a))


if __name__ == "__main__":
	unittest.main()
