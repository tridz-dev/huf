"""The sandbox child must not inherit site_config, DB, Redis or encryption secrets."""

import os
import unittest
from unittest import mock

from .conftest import SandboxCase, needs_posix, needs_restricted_python

POISON = {
	"DB_PASSWORD": "x-db",
	"REDIS_CACHE": "redis://x",
	"REDIS_QUEUE": "redis://y",
	"ENCRYPTION_KEY": "x-enc",
	"FRAPPE_SITE_CONFIG": "{}",
	"OPENAI_API_KEY": "sk-x",
	"AWS_SECRET_ACCESS_KEY": "x-aws",
	"HUF_SECRET": "x-huf",
	"PYTHONSTARTUP": "/tmp/evil.py",
	"LD_PRELOAD": "/tmp/evil.so",
}


class TestSanitizeChildEnv(SandboxCase):
	def test_secrets_are_dropped(self):
		with mock.patch.dict(os.environ, POISON):
			env = self.sandbox._sanitize_child_env("/tmp/h")
		for key in POISON:
			self.assertNotIn(key, env)
		self.assertNotIn("x-db", "".join(env.values()))

	def test_only_allowlist_plus_pinned_keys(self):
		with mock.patch.dict(os.environ, POISON):
			env = self.sandbox._sanitize_child_env("/tmp/h")
		pinned = {
			"HOME",
			"PYTHONNOUSERSITE",
			"PYTHONDONTWRITEBYTECODE",
			"OPENBLAS_NUM_THREADS",
			"OMP_NUM_THREADS",
			"MKL_NUM_THREADS",
			"VECLIB_MAXIMUM_THREADS",
			"NUMEXPR_NUM_THREADS",
		}
		self.assertLessEqual(set(env), set(self.sandbox._CHILD_ENV_ALLOWLIST) | pinned)

	def test_home_is_throwaway(self):
		self.assertEqual(self.sandbox._sanitize_child_env("/tmp/h")["HOME"], "/tmp/h")

	def test_path_always_present(self):
		with mock.patch.dict(os.environ, {}, clear=True):
			self.assertTrue(self.sandbox._sanitize_child_env()["PATH"])

	def test_allowlist_has_no_secret_like_names(self):
		for name in self.sandbox._CHILD_ENV_ALLOWLIST:
			for bad in ("KEY", "SECRET", "PASSWORD", "TOKEN", "REDIS", "DB_"):
				self.assertNotIn(bad, name)

	def test_launched_child_receives_sanitized_env(self):
		captured = {}
		real = self.sandbox.subprocess.Popen

		def spy(cmd, **kw):
			captured["env"] = kw.get("env")
			return real(cmd, **kw)

		with mock.patch.dict(os.environ, POISON), mock.patch.object(self.sandbox.subprocess, "Popen", spy):
			self.run_guarded("print(1)")
		self.assertTrue(captured["env"])
		self.assertFalse(set(POISON) & set(captured["env"]))


@needs_restricted_python
@needs_posix
class TestChildCannotReadSecrets(SandboxCase):
	def test_os_and_environ_unreachable(self):
		with mock.patch.dict(os.environ, POISON):
			res = self.run_guarded("import os\nprint(os.environ)")
		self.assertNotEqual(res.exit_status, "Ok")
		self.assertNotIn("x-db", res.stdout + res.stderr)

	def test_sites_config_not_readable(self):
		ws = self.tenant_dir()
		res = self.run_guarded("print(open('../sites/common_site_config.json').read())", scratch_dir=ws)
		self.assertNotEqual(res.exit_status, "Ok")

	def test_site_config_path_unreachable_absolute(self):
		ws = self.tenant_dir()
		res = self.run_guarded("print(open('/proc/self/environ').read())", scratch_dir=ws)
		self.assertNotEqual(res.exit_status, "Ok")


if __name__ == "__main__":
	unittest.main()
