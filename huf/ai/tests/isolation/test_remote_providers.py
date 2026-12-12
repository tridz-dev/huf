"""Remote Docker + SSH providers and docker wrapper strict mode (T01-PR11).

Unit tests are pure/mocked. ``TestRealSshd`` starts an unprivileged local sshd and
proves with ``ps`` that the remote process group is gone after a timeout.
"""

import os
import shutil
import socket
import subprocess
import tempfile
import unittest
from unittest import mock

import paramiko

from huf.ai.runtime import isolation as iso
from huf.ai.runtime.providers import ProviderError, SandboxRequest, get_provider, list_providers
from huf.ai.runtime.providers import docker_remote as dr
from huf.ai.tools import docker_execution, ssh_execution as ssh

from .conftest import needs_posix, pid_alive, wait_until


class TestHardening(unittest.TestCase):
	def test_new_rejections(self):
		bad = [
			["run", "--security-opt=seccomp=unconfined", "i"],
			["run", "--device", "/dev/sda", "i"],
			["run", "--cap-add=SYS_ADMIN", "i"],
			["run", "--cap-add", "CAP_NET_ADMIN", "i"],
			["run", "-v", "/etc:/e", "i"],
			["run", "--mount", "type=bind,source=/proc,target=/p", "i"],
		]
		for argv in bad:
			with self.subTest(argv):
				self.assertTrue(iso.reject_docker_args(argv))

	def test_benign_still_allowed(self):
		for argv in (["run", "--cap-add", "NET_BIND_SERVICE", "i"], ["run", "-v", "/srv/app:/a", "i"]):
			self.assertIsNone(iso.reject_docker_args(argv))

	def test_hard_blocks(self):
		for argv in (["run", "--privileged", "i"], ["run", "-v", "/:/h", "i"], ["run", "-v", "/var/run/docker.sock:/s", "i"]):
			self.assertTrue(iso.is_hard_block(iso.reject_docker_args(argv)))
		self.assertFalse(iso.is_hard_block(iso.reject_docker_args(["run", "--device=/dev/x", "i"])))


class TestWrapperStrict(unittest.TestCase):
	def _conf(self, **conf):
		fr = mock.MagicMock()
		fr.conf = conf
		return mock.patch.dict("sys.modules", {"frappe": fr})

	def test_default_is_strict(self):
		with self._conf():
			self.assertTrue(iso.wrapper_strict())
		with self._conf(huf_docker_wrapper_strict=0):
			self.assertFalse(iso.wrapper_strict())
		with self._conf(huf_docker_wrapper_strict="garbage"):
			self.assertTrue(iso.wrapper_strict())

	def _run(self, strict, **kw):
		with (
			mock.patch("huf.ai.runtime.isolation.wrapper_strict", return_value=strict),
			mock.patch("huf.ai.runtime.isolation.enforcement_enabled", return_value=False),
			mock.patch("huf.ai.runtime.isolation.assert_tier", return_value={}) as at,
			mock.patch.object(docker_execution, "_agent_profile", return_value=None),
			mock.patch.object(docker_execution, "_run_subprocess", return_value={"success": True, "output": "", "stderr": ""}) as run,
			mock.patch.object(docker_execution, "frappe") as fr,
		):
			fr.conf.get.return_value = kw.pop("allow", None)
			from huf.ai.tools.execution.docker_approval import approved_execution

			with approved_execution():  # network/mounts need an approval; this exercises the argv policy
				res = docker_execution.handle_action(action="run_container", image=kw.pop("image", "img"), **kw)
		return res, run, at

	def test_strict_blocks_soft_escape_and_enforces_tier(self):
		res, run, at = self._run(True, network="host")
		self.assertFalse(res["success"])
		run.assert_not_called()
		self.assertIs(at.call_args.kwargs["enforce"], True)

	def test_relaxed_allows_soft_but_not_hard(self):
		res, run, at = self._run(False, network="host")
		self.assertTrue(res["success"])
		self.assertIsNone(at.call_args.kwargs["enforce"])
		for vol in ("/var/run/docker.sock:/s", "/:/h"):
			res, run, _ = self._run(False, volumes=vol)
			self.assertFalse(res["success"], vol)
			run.assert_not_called()

	def test_image_allowlist_strict_only(self):
		res, run, _ = self._run(True, image="evil", allow=["good"])
		self.assertFalse(res["success"])
		self.assertIn("allowlist", res["error"])
		res, _, _ = self._run(True, image="good", allow=["good"])
		self.assertTrue(res["success"])
		res, _, _ = self._run(False, image="evil", allow=["good"])
		self.assertTrue(res["success"])
		res, _, _ = self._run(True, image="anything", allow=None)  # no allowlist configured
		self.assertTrue(res["success"])


class TestRegistryAndRemoteUnit(unittest.TestCase):
	def test_registry_lists_remote(self):
		caps = list_providers()["docker_remote"]
		self.assertEqual(caps["max_tier"], "Untrusted")
		self.assertTrue(caps["supports_cancel"])
		self.assertIn("docker_remote", iso.IMPLEMENTED_PROVIDERS)

	def test_disabled_by_default(self):
		with mock.patch.object(dr.dl, "provider_enabled", return_value=False):
			with self.assertRaises(ProviderError):
				get_provider("docker_remote").run(SandboxRequest(run_id="r1", code="x"))

	def test_needs_connection_and_refuses_broker(self):
		p = get_provider("docker_remote")
		with self.assertRaises(ProviderError):
			p._connection_name(None)
		with self.assertRaises(ProviderError):
			p.run(SandboxRequest(run_id="r1", code="x", needs_broker=True))

	def test_image_not_allowlisted_refused_before_connect(self):
		p = get_provider("docker_remote")
		with (
			mock.patch.object(dr.dl, "provider_enabled", return_value=True),
			mock.patch.object(dr.dl, "_conf", return_value=[]),
			mock.patch.object(p, "_transport") as tr,
		):
			with self.assertRaises(ProviderError):
				p.run(SandboxRequest(run_id="r1", code="x", target="c"))
		tr.assert_not_called()

	def test_run_sends_hardened_argv_and_stdin(self):
		p = get_provider("docker_remote")
		res = ssh.SSHExecutionResult("hi", "", 0, "Ok", 0.1, 2, False, "fp", "k")
		conf = {"huf_docker_image_allowlist": [dr.dl.DEFAULT_IMAGE]}
		with (
			mock.patch.object(dr.dl, "provider_enabled", return_value=True),
			mock.patch.object(dr.dl, "_conf", side_effect=lambda k, d=None: conf.get(k, d)),
			mock.patch.object(p, "_transport", return_value=(mock.MagicMock(), "fp", "k")),
			mock.patch.object(ssh, "_run_exec_over_transport", return_value=res) as ex,
			mock.patch.object(p, "_label_cleanup", return_value=True),
		):
			out = p.run(SandboxRequest(run_id="r1", code="print(1)", target="c"))
		cmd = ex.call_args.args[1]
		for flag in ("--network none", "--read-only", "--cap-drop ALL", "no-new-privileges"):
			self.assertIn(flag, cmd)
		self.assertEqual(ex.call_args.kwargs["stdin_data"], b"print(1)")
		self.assertEqual(out.exit_status, "Ok")

	def test_label_cmd_rejects_injection(self):
		with self.assertRaises(ProviderError):
			dr.DockerRemoteProvider._label_cmds("x; rm -rf /", True)

	def test_ssh_provider_cancel_unknown_run(self):
		self.assertFalse(get_provider("ssh").cancel("nope"))
		self.assertTrue(list_providers()["ssh"]["supports_cancel"])


class TestPgidHelpers(unittest.TestCase):
	def test_extract_marker(self):
		pgid, rest = ssh._extract_pgid(bytearray(b"HUF_PGID:123\nreal err"))
		self.assertEqual((pgid, bytes(rest)), (123, b"real err"))
		self.assertEqual(ssh._extract_pgid(bytearray(b"plain"))[0], None)
		self.assertEqual(ssh._extract_pgid(bytearray(b"HUF_PGID:abc\n"))[0], None)

	def test_wrapped_command_keeps_original(self):
		self.assertTrue(ssh._wrap_with_pgid("ls -l").endswith("; ls -l"))

	def test_never_signal_pid_1(self):
		self.assertFalse(ssh.terminate_remote_group(mock.MagicMock(), 1)["attempted"])


def _free_port():
	with socket.socket() as s:
		s.bind(("127.0.0.1", 0))
		return s.getsockname()[1]


@needs_posix
@unittest.skipUnless(shutil.which("sshd") and shutil.which("ssh-keygen"), "sshd not installed")
class TestRealSshd(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.dir = tempfile.mkdtemp(prefix="huf-sshd-")
		for name in ("host", "client"):
			subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", f"{cls.dir}/{name}"], check=True)
		os.chmod(cls.dir, 0o700)
		with open(f"{cls.dir}/client.pub") as fh, open(f"{cls.dir}/authorized_keys", "w") as out:
			out.write(fh.read())
		os.chmod(f"{cls.dir}/authorized_keys", 0o600)
		cls.port = _free_port()
		cfg = f"""Port {cls.port}
ListenAddress 127.0.0.1
HostKey {cls.dir}/host
AuthorizedKeysFile {cls.dir}/authorized_keys
PidFile {cls.dir}/sshd.pid
UsePAM no
StrictModes no
PasswordAuthentication no
"""
		with open(f"{cls.dir}/sshd_config", "w") as fh:
			fh.write(cfg)
		cls.proc = subprocess.Popen(["/usr/sbin/sshd", "-D", "-e", "-f", f"{cls.dir}/sshd_config"], stderr=subprocess.PIPE)
		try:
			wait_until(lambda: _can_connect(cls.port), timeout=5)
			if not _can_connect(cls.port) or cls.proc.poll() is not None:
				raise unittest.SkipTest("could not start unprivileged sshd")
		except BaseException:
			cls.tearDownClass()
			raise

	@classmethod
	def tearDownClass(cls):
		cls.proc.terminate()
		cls.proc.wait(timeout=5)
		shutil.rmtree(cls.dir, ignore_errors=True)

	def _transport(self):
		sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
		t = paramiko.Transport(sock)
		t.start_client(timeout=10)
		t.auth_publickey(os.environ.get("USER") or "ubuntu", paramiko.Ed25519Key.from_private_key_file(f"{self.dir}/client"))
		self.assertTrue(t.is_authenticated())
		return t

	def _ps_pids(self, tag):
		out = subprocess.run(["pgrep", "-f", tag], capture_output=True, text=True).stdout.split()
		return [int(p) for p in out if int(p) != os.getpid()]

	def test_timeout_kills_remote_process_group(self):
		n = f"9{os.getpid()}1"; tag = f"sleep {n}"
		t = self._transport()
		try:
			res = ssh._run_exec_over_transport(
				t, f"sleep {n} & sleep {n} & wait",
				{"execution_timeout_seconds": 2, "idle_timeout_seconds": 60}, "fp", "k",
			)
		finally:
			t.close()
		self.assertTrue(res.timed_out)
		self.assertTrue(res.remote_kill and res.remote_kill["verified_dead"], res.remote_kill)
		self.assertTrue(wait_until(lambda: not [p for p in self._ps_pids(tag) if pid_alive(p)], timeout=5))

	def test_without_remote_kill_flag_children_survive_then_cleanup(self):
		n = f"9{os.getpid()}2"; tag = f"sleep {n}"
		t = self._transport()
		try:
			res = ssh._run_exec_over_transport(
				t, f"sleep {n}", {"execution_timeout_seconds": 1, "remote_kill": False}, "fp", "k"
			)
		finally:
			t.close()
		self.assertIsNone(res.remote_kill)
		for p in self._ps_pids(tag):
			os.kill(p, 9)

	def test_clean_run_returns_output_without_marker(self):
		t = self._transport()
		try:
			res = ssh._run_exec_over_transport(t, "echo out; echo err >&2", {"execution_timeout_seconds": 10}, "fp", "k")
		finally:
			t.close()
		self.assertEqual((res.exit_status, res.stdout.strip(), res.stderr.strip()), ("Ok", "out", "err"))
		self.assertIsNone(res.remote_kill)

	def test_stdin_is_delivered(self):
		t = self._transport()
		try:
			res = ssh._run_exec_over_transport(t, "cat", {"execution_timeout_seconds": 10}, "fp", "k", stdin_data=b"hello")
		finally:
			t.close()
		self.assertEqual(res.stdout, "hello")

	@unittest.skipUnless(shutil.which("docker") and os.path.exists("/var/run/docker.sock"), "docker not available")
	def test_remote_docker_roundtrip_and_timeout_cleanup(self):
		from .conftest import _docker_available

		if not _docker_available():
			self.skipTest("docker daemon not available")
		img = dr.dl.DEFAULT_IMAGE
		have = subprocess.run(["docker", "image", "inspect", img], capture_output=True).returncode == 0
		if not have:
			self.skipTest("python:3.12-slim not pulled")
		p = get_provider("docker_remote")
		conf = {"huf_docker_image_allowlist": [img], "huf_docker_provider_enabled": 1}
		with (
			mock.patch.object(dr.dl, "_conf", side_effect=lambda k, d=None: conf.get(k, d)),
			mock.patch.object(p, "_transport", side_effect=lambda *a, **k: (self._transport(), "fp", "k")),
		):
			ok = p.run(SandboxRequest(run_id="rt-ok", code="print(6*7)", target="c", limits={"max_wall_time_s": 60}))
			self.assertEqual((ok.exit_status, ok.stdout.strip()), ("Ok", "42"))
			slow = p.run(
				SandboxRequest(run_id="rt-slow", code="import time; time.sleep(60)", target="c", limits={"max_wall_time_s": 3})
			)
			self.assertEqual(slow.exit_status, "Timeout")
		left = subprocess.run(["docker", "ps", "-aq", "--filter", "label=huf.run=rt-slow"], capture_output=True, text=True)
		self.assertEqual(left.stdout.strip(), "")


def _can_connect(port):
	try:
		socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
		return True
	except OSError:
		return False


if __name__ == "__main__":
	unittest.main()
