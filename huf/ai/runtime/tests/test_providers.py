"""Sandbox providers + hardened Docker provider (T01-PR10).

Unit tests are pure. ``TestDockerReal`` needs a Docker daemon and the
``python:3.12-slim`` image (skipped otherwise). ``TestDispatchIntegration`` needs a bench.
"""

import shutil
import subprocess
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai.runtime.providers import (
	ProviderError,
	SandboxRequest,
	get_provider,
	list_providers,
)
from huf.ai.runtime.providers import docker_local as dl
from huf.ai.runtime.providers.docker_local import DockerLocalProvider, build_argv

IMAGE = "python:3.12-slim"


class TestRegistry(unittest.TestCase):
	def test_lists_capabilities(self):
		caps = list_providers()
		self.assertEqual(set(caps), {"local_python", "ssh", "docker_local", "docker_remote", "e2b", "microvm"})
		self.assertEqual(caps["docker_local"]["max_tier"], "Untrusted")
		self.assertTrue(caps["docker_local"]["network_isolation"])
		self.assertEqual(caps["local_python"]["max_tier"], "Restricted")
		self.assertEqual(caps["ssh"]["max_tier"], "Trusted")

	def test_default_and_unknown(self):
		self.assertEqual(get_provider(None).name, "local_python")
		for bad in ("desktop", "nope"):
			with self.assertRaises(ProviderError):
				get_provider(bad)

	def test_ssh_run_needs_a_connection(self):
		with self.assertRaises(ProviderError):
			get_provider("ssh").run(SandboxRequest(run_id="r1", code="x"))

	def test_local_python_forwards_to_run_sandboxed(self):
		with patch("huf.ai.tools.execution_sandbox.run_sandboxed", return_value="RES") as m:
			handler = SimpleNamespace(thread_start=1, thread_end=2)
			req = SandboxRequest(run_id="r1", code="print(1)", limits={"a": 1}, broker_handler=handler)
			self.assertEqual(get_provider("local_python").run(req), "RES")
		kw = m.call_args.kwargs
		self.assertEqual(kw["limits"], {"a": 1})
		self.assertEqual(kw["broker_thread_start"], 1)
		self.assertEqual(kw["broker_thread_end"], 2)


class TestArgv(unittest.TestCase):
	def argv(self, **kw):
		return build_argv("run-1", IMAGE, kw.pop("limits", {"max_memory_mb": 128, "max_cpu_seconds": 5}), **kw)

	def test_golden_hardening_flags(self):
		a = self.argv()
		joined = " ".join(a)
		for frag in (
			"--network none",
			"--read-only",
			"--cap-drop ALL",
			"--security-opt no-new-privileges",
			"--pids-limit 64",
			"--memory 128m",
			"--memory-swap 128m",
			"--user 65534:65534",
			"--label huf.run=run-1",
			"--ulimit cpu=5",
			"--rm",
		):
			self.assertIn(frag, joined)
		self.assertEqual(a[-4:], [IMAGE, "python", "-I", "-"])

	def test_never_mounts_or_privileges(self):
		a = self.argv()
		for banned in ("-v", "--volume", "--mount", "--privileged", "--device", "--pid", "--cap-add"):
			self.assertNotIn(banned, a)
		self.assertFalse(any("docker.sock" in x for x in a))

	def test_deterministic(self):
		self.assertEqual(self.argv(), self.argv())

	def test_runtime_allowlist(self):
		self.assertIn("runsc", self.argv(runtime="runsc"))
		with self.assertRaises(ProviderError):
			self.argv(runtime="nvidia; rm -rf /")

	def test_injection_in_run_id_and_image(self):
		for bad in ("a b", "a;b", "--privileged", "x\n", "$(id)", "", "-x"):
			with self.assertRaises(ProviderError, msg=bad):
				build_argv(bad, IMAGE)
		for bad in ("img --privileged", "img;id", "-v /:/h", "IMG", ""):
			with self.assertRaises(ProviderError, msg=bad):
				build_argv("r", bad)

	def test_limits_cannot_inject(self):
		a = self.argv(limits={"max_memory_mb": "1; --privileged", "max_cpu_seconds": "x"})
		self.assertIn("256m", " ".join(a))
		self.assertNotIn("--privileged", a)
		self.assertNotIn("--ulimit", a)


class TestImageAllowlist(unittest.TestCase):
	def test_allowlist(self):
		self.assertEqual(dl.validate_image(IMAGE, [IMAGE]), IMAGE)
		with self.assertRaises(ProviderError):
			dl.validate_image("alpine:3", [IMAGE])
		with self.assertRaises(ProviderError):
			dl.validate_image(IMAGE, [])  # empty allowlist denies all
		with self.assertRaises(ProviderError):
			dl.validate_image(IMAGE, None)

	def test_default_image_must_be_allowlisted(self):
		with self.assertRaises(ProviderError):
			dl.validate_image(None, ["other:1"], default=IMAGE)
		self.assertEqual(dl.validate_image(None, [IMAGE], default=IMAGE), IMAGE)


class TestProviderGates(unittest.TestCase):
	def test_disabled_by_default(self):
		with patch.object(dl, "_conf", return_value=0):
			with self.assertRaises(ProviderError):
				DockerLocalProvider().prepare()

	def test_broker_requests_refused(self):
		with self.assertRaises(ProviderError):
			DockerLocalProvider().run(SandboxRequest(run_id="r", code="x", needs_broker=True))

	def test_unavailable_runtime_rejected(self):
		p = DockerLocalProvider()
		with patch.object(dl, "provider_enabled", return_value=True), patch.object(
			p, "_installed_runtimes", return_value=["runc"]
		):
			p.prepare("runc")
			with self.assertRaises(ProviderError):
				p.prepare("runsc")

	def test_missing_docker_binary(self):
		p = DockerLocalProvider(docker_bin="/nonexistent/docker")
		with patch.object(dl, "provider_enabled", return_value=True):
			with self.assertRaises(dl.ProviderUnavailable):
				p.prepare()


def _docker_ready() -> bool:
	if not shutil.which("docker"):
		return False
	try:
		r = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, timeout=15)
	except Exception:  # noqa: BLE001
		return False
	return r.returncode == 0


def _conf_for(allow=(IMAGE,)):
	vals = {"huf_docker_provider_enabled": 1, "huf_docker_image_allowlist": list(allow)}
	return lambda key, default=None: vals.get(key, default)


@unittest.skipUnless(_docker_ready(), "docker daemon or python:3.12-slim image unavailable")
class TestDockerReal(unittest.TestCase):
	def run_code(self, code, limits=None, **kw):
		rid = "t-" + uuid.uuid4().hex[:10]
		with patch.object(dl, "_conf", _conf_for()):
			res = DockerLocalProvider().run(
				SandboxRequest(run_id=rid, code=code, limits=limits or {"max_wall_time_s": 20}, **kw)
			)
		ps = subprocess.run(["docker", "ps", "-aq", "--filter", f"label=huf.run={rid}"], capture_output=True, text=True)
		self.assertEqual(ps.stdout.strip(), "", "container leaked")
		return res

	def test_ok(self):
		r = self.run_code("print('hi')")
		self.assertEqual((r.exit_status, r.stdout.strip()), ("Ok", "hi"))

	def test_no_network(self):
		r = self.run_code("import socket\ns=socket.socket();s.settimeout(3)\ns.connect(('1.1.1.1',53))")
		self.assertEqual(r.exit_status, "Error")

	def test_read_only_root_and_non_root(self):
		r = self.run_code(
			"import os\nprint(os.getuid())\n"
			"try:\n open('/etc/x','w')\nexcept OSError as e: print('ro')\n"
		)
		self.assertIn("65534", r.stdout)
		self.assertIn("ro", r.stdout)

	def test_no_host_filesystem_or_docker_sock(self):
		r = self.run_code("import os\nprint(os.path.exists('/var/run/docker.sock'), os.path.exists('/home/ubuntu'))")
		self.assertEqual(r.stdout.strip(), "False False")

	def test_no_capabilities(self):
		r = self.run_code("print(open('/proc/self/status').read())")
		self.assertIn("CapEff:\t0000000000000000", r.stdout)

	def test_timeout_kills_by_label(self):
		r = self.run_code("import time\ntime.sleep(60)", limits={"max_wall_time_s": 2})
		self.assertEqual(r.exit_status, "Timeout")
		self.assertTrue(r.limits_hit)

	def test_oom(self):
		r = self.run_code("x=bytearray(600*1024*1024)\nprint(len(x))", limits={"max_memory_mb": 64, "max_wall_time_s": 20})
		self.assertEqual(r.exit_status, "OOM")

	def test_output_truncated(self):
		r = self.run_code("print('a'*5000)", limits={"max_wall_time_s": 20, "max_output_bytes": 100})
		self.assertTrue(r.output_truncated)
		self.assertLessEqual(r.output_bytes, 100)

	def test_image_not_allowlisted(self):
		with patch.object(dl, "_conf", _conf_for(allow=("other:1",))):
			with self.assertRaises(ProviderError):
				DockerLocalProvider().run(SandboxRequest(run_id="x1", code="print(1)", image=IMAGE))


class TestDispatchIntegration(unittest.TestCase):
	"""Needs a bench: dispatcher gate + provider routing."""

	def test_dispatch_denied_when_provider_disabled(self):
		import frappe

		from huf.ai.tools.code_execution import _dispatch

		profile = SimpleNamespace(name="P", provider="docker_local", isolation_tier="Untrusted")
		with patch.object(dl, "_conf", return_value=0):
			with self.assertRaises(frappe.PermissionError):
				_dispatch("print(1)", profile, "Administrator", {})

	def test_run_in_provider_routes_and_fails_closed(self):
		from huf.ai.tools.code_execution import _run_in_provider

		with self.assertRaises(ProviderError):  # permissions => needs broker => refused
			_run_in_provider("docker_local", "c1", "x", {"permissions": [{"capability": "a"}]}, {}, [])
		with self.assertRaises(ProviderError):
			_run_in_provider("bogus", "c1", "x", {}, {}, [])

	def test_snapshot_default_provider_unchanged(self):
		from huf.ai.runtime import isolation as iso

		self.assertIn("docker_local", iso.IMPLEMENTED_PROVIDERS)
		self.assertEqual(iso.DEFAULT_PROVIDER, "local_python")


class TestFlowRefusedForContainer(unittest.TestCase):
	def test_run_job_refuses_flow_inputs_for_docker_local(self):
		from unittest.mock import MagicMock

		from huf.ai.tools import code_execution as ce

		call = MagicMock(status="Queued")
		call.name = "c1"
		with (
			patch.object(ce.frappe, "get_doc", return_value=call),
			patch.object(ce, "_approval_blocks", return_value=None),
			patch.object(ce, "_make_broker_handler", return_value=MagicMock()),
			patch.object(ce, "_stamp_ended", create=True),  # defined once _run_job stamps ended_at
			patch.object(ce, "_run_in_provider") as run,
			patch.object(ce.frappe, "log_error"),
		):
			ce._run_job("c1", "x", {"provider": "docker_local"}, "Administrator", {"a": 1}, {"flow": "f"})
		run.assert_not_called()
		self.assertEqual(call.status, "Failed")
