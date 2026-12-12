"""Docker tool argv hardening.

Rejections are pinned as passing tests. The PR5 gaps (security-opt, devices, dangerous caps,
sensitive host dirs) were closed by T01-PR11, which also made ``huf_docker_wrapper_strict`` default on.
"""

import unittest
from unittest import mock

from huf.ai.runtime.isolation import reject_docker_args
from huf.ai.tools import docker_execution

from .conftest import needs_docker

REJECTED = {
	"--privileged": ["run", "--privileged", "img"],
	"--privileged=true": ["run", "--privileged=true", "img"],
	"docker.sock short": ["run", "-v", "/var/run/docker.sock:/var/run/docker.sock", "img"],
	"docker.sock ro": ["run", "-v", "/var/run/docker.sock:/s:ro", "img"],
	"docker.sock --volume=": ["run", "--volume=/var/run/docker.sock:/s", "img"],
	"docker.sock --mount": ["run", "--mount", "type=bind,source=/var/run/docker.sock,target=/s", "img"],
	"host root -v": ["run", "-v", "/:/host", "img"],
	"host root --volume=": ["run", "--volume=/:/host", "img"],
	"host root --mount": ["run", "--mount", "type=bind,source=/,target=/h", "img"],
	"--pid=host": ["run", "--pid=host", "img"],
	"--pid host": ["run", "--pid", "host", "img"],
	"--network=host": ["run", "--network=host", "img"],
	"--net host": ["run", "--net", "host", "img"],
	"--ipc=host": ["run", "--ipc=host", "img"],
	"--cap-add=ALL": ["run", "--cap-add=ALL", "img"],
	"case-insensitive": ["run", "--PRIVILEGED", "img"],
}

ALLOWED = {
	"plain": ["run", "-d", "img"],
	"app volume": ["run", "-v", "/data/app:/app", "img"],
	"bridge network": ["run", "--network", "bridge", "img"],
	"privileged=false": ["run", "--privileged=false", "img"],
	"named volume": ["run", "-v", "vol:/data", "img"],
}


class TestArgvRejection(unittest.TestCase):
	def test_dangerous_argv_rejected(self):
		for label, argv in REJECTED.items():
			with self.subTest(label):
				self.assertIsNotNone(reject_docker_args(argv))

	def test_benign_argv_allowed(self):
		for label, argv in ALLOWED.items():
			with self.subTest(label):
				self.assertIsNone(reject_docker_args(argv))

	def test_every_rejection_has_a_reason_string(self):
		for argv in REJECTED.values():
			self.assertTrue(reject_docker_args(argv))


class TestPreviouslyGaps(unittest.TestCase):
	"""PR5 xfails, flipped to passing by T01-PR11 argv hardening."""

	def test_security_opt_unconfined_rejected(self):
		self.assertIsNotNone(reject_docker_args(["run", "--security-opt", "seccomp=unconfined", "img"]))

	def test_host_device_passthrough_rejected(self):
		self.assertIsNotNone(reject_docker_args(["run", "--device=/dev/sda", "img"]))

	def test_cap_sys_admin_rejected(self):
		self.assertIsNotNone(reject_docker_args(["run", "--cap-add", "SYS_ADMIN", "img"]))

	def test_sensitive_host_dirs_rejected(self):
		for path in ("/etc:/etc", "/proc:/p", "/root:/r"):
			self.assertIsNotNone(reject_docker_args(["run", "-v", path, "img"]), path)


class TestHandleActionEnforcement(unittest.TestCase):
	def _run(self, enforce, strict=False, **kw):
		with (
			mock.patch("huf.ai.runtime.isolation.enforcement_enabled", return_value=enforce),
			mock.patch("huf.ai.runtime.isolation.wrapper_strict", return_value=strict),
			mock.patch.object(
				docker_execution,
				"_run_subprocess",
				return_value={"success": True, "output": "", "stderr": ""},
			) as run,
			mock.patch.object(docker_execution, "assert_tier", create=True),
			mock.patch("huf.ai.runtime.isolation.assert_tier", return_value={}),
			mock.patch.object(docker_execution, "_agent_profile", return_value=None),
			mock.patch.object(docker_execution, "frappe"),
		):
			from huf.ai.tools.execution.docker_approval import approved_execution

			with approved_execution():  # mounts/network need an approval; this exercises the argv policy
				res = docker_execution.handle_action(action="run_container", image="img", **kw)
		return res, run

	def test_enforced_privileged_blocked_before_subprocess(self):
		res, run = self._run(True, volumes="/var/run/docker.sock:/s")
		self.assertFalse(res["success"])
		self.assertIn("isolation policy", res["error"])
		run.assert_not_called()

	def test_enforced_host_network_blocked(self):
		res, run = self._run(True, network="host")
		self.assertFalse(res["success"])
		run.assert_not_called()

	def test_enforced_benign_run_passes_through(self):
		res, run = self._run(True, volumes="/data/app:/app")
		self.assertTrue(res["success"])
		run.assert_called_once()

	def test_warn_only_mode_still_runs(self):
		res, run = self._run(False, network="host")
		self.assertTrue(res["success"])
		run.assert_called_once()

	def test_tier_denial_blocks_docker_tool(self):
		from huf.ai.runtime.isolation import IsolationTierError

		with (
			mock.patch(
				"huf.ai.runtime.isolation.assert_tier", side_effect=IsolationTierError("tier too low")
			),
			mock.patch.object(docker_execution, "_agent_profile", return_value=None),
			mock.patch.object(docker_execution, "_run_subprocess") as run,
		):
			res = docker_execution.handle_action(action="list_containers")
		self.assertFalse(res["success"])
		run.assert_not_called()

	def test_destructive_requires_confirmation(self):
		with (
			mock.patch("huf.ai.runtime.isolation.assert_tier", return_value={}),
			mock.patch.object(docker_execution, "_agent_profile", return_value=None),
		):
			res = docker_execution.handle_action(action="remove_container", container="x")
		self.assertFalse(res["success"])


@needs_docker
class TestLiveDaemon(unittest.TestCase):
	def test_privileged_never_reaches_daemon_when_enforced(self):
		with (
			mock.patch("huf.ai.runtime.isolation.enforcement_enabled", return_value=True),
			mock.patch("huf.ai.runtime.isolation.wrapper_strict", return_value=True),
			mock.patch("huf.ai.runtime.isolation.assert_tier", return_value={}),
			mock.patch.object(docker_execution, "_agent_profile", return_value=None),
		):
			res = docker_execution.handle_action(action="run_container", image="hello-world", network="host")
		self.assertFalse(res["success"])


if __name__ == "__main__":
	unittest.main()
