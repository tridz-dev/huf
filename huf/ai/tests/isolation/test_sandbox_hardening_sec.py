"""Regression tests: non-canonical bind-mount bypasses, compose and exec policy."""

import json
import unittest
from unittest import mock

from huf.ai.runtime import isolation as iso
from huf.ai.tools import docker_execution as de

HOST_ROOT_BYPASS = [
	["run", "-v", "//:/host", "img"],
	["run", "-v", "/./:/host", "img"],
	["run", "-v", "///:/host:ro", "img"],
	["run", "-v", "/etc/..:/host", "img"],
	["run", "-v/:/host", "img"],
	["run", "--volume=//:/host", "img"],
	["run", "--mount", "type=bind,target=/h,src=/", "img"],
	["run", "--mount", "type=bind,target=/h,source=//", "img"],
	["run", "--mount=type=bind,src=/./,dst=/h", "img"],
	["run", "--mount", "src=/,target=/h", "img"],
]
SENSITIVE_BYPASS = [
	["run", "-v", "/var//lib/docker:/d", "img"],
	["run", "-v", "/etc/./:/e", "img"],
	["run", "-v", "//etc:/e", "img"],
	["run", "-v", "/tmp/../etc/shadow:/e", "img"],
	["run", "--mount", "target=/h,type=bind,src=/proc/", "img"],
	["run", "-v", "/var/run//docker.sock:/s", "img"],
	["run", "--mount", "type=bind,target=/s,src=/var/run/./docker.sock", "img"],
]
BENIGN = [
	["run", "-v", "/data/app:/app", "img"],
	["run", "-v", "vol:/data", "img"],
	["run", "--mount", "type=volume,src=myvol,target=/d", "img"],
	["run", "--mount", "type=bind,src=/srv/app,target=/etc", "img"],  # target /etc is fine
	["run", "-v", "/srv/app:/", "img"],  # target root is fine
]


class TestMountNormalization(unittest.TestCase):
	def test_host_root_bypasses_blocked_hard(self):
		for argv in HOST_ROOT_BYPASS:
			with self.subTest(argv):
				reason = iso.reject_docker_args(argv)
				self.assertTrue(reason)
				self.assertTrue(iso.is_hard_block(reason), reason)

	def test_sensitive_bypasses_blocked(self):
		for argv in SENSITIVE_BYPASS:
			with self.subTest(argv):
				self.assertTrue(iso.reject_docker_args(argv))

	def test_benign_mounts_allowed(self):
		for argv in BENIGN:
			with self.subTest(argv):
				self.assertIsNone(iso.reject_docker_args(argv))


class TestExecPolicy(unittest.TestCase):
	def test_rejects(self):
		self.assertTrue(iso.reject_exec_args(["--privileged"]))
		self.assertTrue(iso.reject_exec_args(["--user", "root"]))
		self.assertTrue(iso.reject_exec_args(["-u", "0"]))
		self.assertTrue(iso.reject_exec_args(["--user=0:0"]))
		self.assertIsNone(iso.reject_exec_args(["--user", "1000"]))
		self.assertIsNone(iso.reject_exec_args(["--workdir", "/app"]))


class TestComposePolicy(unittest.TestCase):
	def _svc(self, **kw):
		return {"services": {"ok": {"image": "x"}, "bad": {"image": "y", **kw}}}

	def test_bad_services_rejected(self):
		cases = [
			{"privileged": True},
			{"pid": "host"},
			{"ipc": "host"},
			{"network_mode": "host"},
			{"devices": ["/dev/sda:/dev/sda"]},
			{"cap_add": ["SYS_ADMIN"]},
			{"cap_add": ["ALL"]},
			{"security_opt": ["seccomp=unconfined"]},
			{"volumes": [{"type": "bind", "source": "/", "target": "/h"}]},
			{"volumes": [{"type": "bind", "source": "/var/run/docker.sock", "target": "/s"}]},
			{"volumes": [{"type": "bind", "source": "/etc", "target": "/e"}]},
			{"volumes": ["//:/host"]},
		]
		for kw in cases:
			with self.subTest(kw):
				self.assertTrue(iso.reject_compose_config(self._svc(**kw)))

	def test_good_config_allowed(self):
		cfg = self._svc(
			volumes=[{"type": "bind", "source": "/srv/app", "target": "/app"}, {"type": "volume", "source": "v", "target": "/d"}],
			cap_add=["NET_BIND_SERVICE"],
		)
		self.assertIsNone(iso.reject_compose_config(cfg))

	def test_malformed_fails_closed(self):
		self.assertTrue(iso.reject_compose_config(None))
		self.assertTrue(iso.reject_compose_config({}))
		self.assertTrue(iso.reject_compose_config({"services": {"a": "x"}}))


class TestHandleActionPaths(unittest.TestCase):
	def _call(self, action, config_result, **kw):
		calls = []

		def fake_run(cmd, timeout=60):
			calls.append(cmd)
			if "config" in cmd:
				return config_result
			return {"success": True, "output": "", "stderr": ""}

		with (
			mock.patch("huf.ai.runtime.isolation.enforcement_enabled", return_value=True),
			mock.patch("huf.ai.runtime.isolation.wrapper_strict", return_value=True),
			mock.patch("huf.ai.runtime.isolation.assert_tier", return_value={}),
			mock.patch.object(de, "_run_subprocess", side_effect=fake_run),
			mock.patch.object(de, "_agent_profile", return_value=None),
			mock.patch.object(de, "frappe"),
		):
			res = de.handle_action(action=action, **kw)
		return res, calls

	def test_compose_up_privileged_rejected_and_not_started(self):
		cfg = {"success": True, "output": json.dumps({"services": {"a": {"privileged": True}}})}
		res, calls = self._call("compose_up", cfg, compose_file="/x/c.yml")
		self.assertFalse(res["success"])
		self.assertTrue(all("up" not in c for c in calls))

	def test_compose_up_fails_closed_when_unrenderable(self):
		res, calls = self._call("compose_up", {"success": False, "error": "boom"}, compose_file="/x/c.yml")
		self.assertFalse(res["success"])
		self.assertTrue(all("up" not in c for c in calls))

	def test_compose_up_garbage_json_fails_closed(self):
		res, calls = self._call("compose_up", {"success": True, "output": "not json"}, compose_file="/x/c.yml")
		self.assertFalse(res["success"])

	def test_compose_up_clean_runs(self):
		cfg = {"success": True, "output": json.dumps({"services": {"a": {"image": "x"}}})}
		res, calls = self._call("compose_up", cfg, compose_file="/x/c.yml")
		self.assertTrue(res["success"])
		self.assertTrue(any("up" in c for c in calls))

	def test_exec_privileged_and_root_rejected(self):
		for kw in ({"privileged": True}, {"user": "root"}, {"user": "0"}):
			with self.subTest(kw):
				res, calls = self._call("exec_container", None, container="c", command="ls", **kw)
				self.assertFalse(res["success"])
				self.assertEqual(calls, [])

	def test_exec_container_flag_injection_rejected(self):
		res, calls = self._call("exec_container", None, container="--privileged", command="ls")
		self.assertFalse(res["success"])
		self.assertEqual(calls, [])

	def test_exec_plain_allowed(self):
		res, calls = self._call("exec_container", None, container="c", command="ls -l", user="1000")
		self.assertTrue(res["success"])
