"""MicroVM provider and the Untrusted gVisor option, with a faked docker CLI.

No docker daemon, Kata or /dev/kvm is needed: ``_docker`` and ``Popen`` are
replaced, so these tests prove argv construction, fail-closed behaviour, policy
checks and tier gating, not live VM execution.
"""

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from huf.ai.runtime import isolation as iso
from huf.ai.runtime.providers import ProviderError, SandboxRequest, get_provider, list_providers
from huf.ai.runtime.providers import docker_local as dl
from huf.ai.runtime.providers import docker_remote as dr
from huf.ai.runtime.providers import microvm as mv
from huf.ai.runtime.providers import runtime_policy as rp
from huf.ai.runtime.providers.base import ProviderUnavailable

IMAGE = "python:3.12-slim"
CONF = {
	"huf_microvm_provider_enabled": 1,
	"huf_microvm_image_allowlist": [IMAGE],
	"huf_docker_provider_enabled": 1,
	"huf_docker_image_allowlist": [IMAGE],
}


def fake_conf(**extra):
	vals = {**CONF, **extra}
	return lambda key, default=None: vals.get(key, default)


def fake_docker(runtimes):
	"""Replacement for ``dl._docker`` answering ``docker info`` with ``runtimes``."""

	def _docker(args, timeout=15, docker_bin="docker"):
		if args[:1] == ["info"]:
			return SimpleNamespace(returncode=0, stdout=json.dumps({r: {} for r in runtimes}), stderr="")
		return SimpleNamespace(returncode=0, stdout="", stderr="")

	return _docker


class FakePopen:
	instances = []

	def __init__(self, argv, **kw):
		self.argv = argv
		self.returncode = 0
		FakePopen.instances.append(self)

	def communicate(self, code=None, timeout=None):
		return "ok\n", ""

	def kill(self):
		pass


def req(**kw):
	kw.setdefault("isolation_tier", "Untrusted")
	return SandboxRequest(run_id=kw.pop("run_id", "r1"), code="print(1)", **kw)


class MicroVMBase(unittest.TestCase):
	def setUp(self):
		FakePopen.instances = []
		self.audits = []
		patches = [
			mock.patch.object(dl, "_conf", fake_conf()),
			mock.patch.object(rp, "audit", lambda ev, **c: self.audits.append((ev, c))),
			mock.patch.object(dl.subprocess, "Popen", FakePopen),
			mock.patch.object(rp.os.path, "exists", lambda p: self.kvm if p == rp.KVM_DEVICE else True),
			mock.patch.object(dl, "_docker", fake_docker(["runc", "kata", "kata-qemu"])),
		]
		self.kvm = True
		for p in patches:
			p.start()
			self.addCleanup(p.stop)

	def provider(self):
		return get_provider("microvm")


class TestRegistryAndTier(unittest.TestCase):
	def test_registered_untrusted_only(self):
		caps = list_providers()["microvm"]
		self.assertEqual(caps["max_tier"], "Untrusted")
		self.assertEqual(caps["runtimes"], list(rp.KATA_RUNTIMES))
		self.assertFalse(caps["supports_broker"])
		self.assertIn("microvm", iso.IMPLEMENTED_PROVIDERS)

	def test_tier_classification(self):
		self.assertTrue(iso.tier_allowed_for_provider("Untrusted", "microvm"))
		for tier in ("Trusted", "Restricted"):
			self.assertFalse(iso.tier_allowed_for_provider(tier, "microvm"), tier)
		self.assertTrue(iso.tier_allowed_for_provider("Untrusted", "docker_local"))
		self.assertFalse(iso.tier_allowed_for_provider("Untrusted", "local_python"))

	def test_profile_validation(self):
		with self.assertRaises(ProviderError):
			mv.validate_profile({}, None, "Restricted")
		with self.assertRaises(ProviderError):
			mv.validate_profile({}, '["example.com"]', "Untrusted")
		self.assertEqual(mv.validate_profile('{"cpu": 2}', None, "Untrusted"), {"cpu": 2})


class TestConfig(unittest.TestCase):
	def test_rejects_bad_values(self):
		for bad in (
			"not json", ["x"], {"nope": 1}, {"cpu": 0}, {"cpu": True}, {"cpu": 99}, {"memory_mb": "1g"},
			{"idle_timeout_s": -1}, {"runtime": "runc"}, {"runtime": "kata; rm"}, {"network": "bridge"},
			{"template": "img --privileged"}, {"template": IMAGE, "image": "other:1"},
		):
			with self.subTest(bad), self.assertRaises(ProviderError):
				mv.parse_config(bad)

	def test_accepts_full_config(self):
		cfg = {"template": IMAGE, "runtime": "kata-qemu", "cpu": 4, "memory_mb": 512, "idle_timeout_s": 60, "network": "none"}
		self.assertEqual(mv.parse_config(json.dumps(cfg)), cfg)

	def test_docker_config(self):
		self.assertEqual(rp.parse_docker_config({"runtime": "runsc"}), {"runtime": "runsc"})
		for bad in ({"runtime": "kata"}, {"runtime": "x"}, {"mounts": []}, {"image": "-v /:/h"}):
			with self.subTest(bad), self.assertRaises(ProviderError):
				rp.parse_docker_config(bad)


class TestMicroVMRun(MicroVMBase):
	def test_argv(self):
		self.provider().run(req(provider_config={"cpu": 2, "memory_mb": 512, "runtime": "kata-qemu"}))
		argv = FakePopen.instances[0].argv
		joined = " ".join(argv)
		for frag in (
			"--runtime kata-qemu", "--cpus 2", "--memory 512m", "--network none", "--read-only",
			"--cap-drop ALL", "--security-opt no-new-privileges", "--user 65534:65534",
		):
			self.assertIn(frag, joined)
		self.assertEqual(argv[-4:], [IMAGE, "python", "-I", "-"])
		self.assertIsNone(iso.reject_docker_args(argv[2:]))

	def test_default_runtime_and_config_driven_template_and_idle(self):
		with mock.patch.object(dl, "_conf", fake_conf(huf_microvm_image_allowlist=[IMAGE, "x/y:1"])):
			self.provider().run(
				req(limits={"max_wall_time_s": 100}, provider_config={"template": "x/y:1", "idle_timeout_s": 5})
			)
		argv = FakePopen.instances[0].argv
		self.assertEqual(argv[argv.index("--runtime") + 1], "kata")
		self.assertIn("x/y:1", argv)

	def test_result_mapping(self):
		res = self.provider().run(req())
		self.assertEqual((res.exit_status, res.stdout), ("Ok", "ok\n"))

	def test_runsc_is_not_a_microvm_runtime(self):
		with self.assertRaises(ProviderError):
			self.provider().run(req(runtime="runsc"))
		self.assertEqual(FakePopen.instances, [])

	def test_argv_never_mounts_or_privileges(self):
		self.provider().run(req())
		argv = FakePopen.instances[0].argv
		for banned in ("-v", "--volume", "--mount", "--privileged", "--device", "--pid", "--cap-add"):
			self.assertNotIn(banned, argv)
		self.assertFalse(any("docker.sock" in a for a in argv))


class TestFailClosed(MicroVMBase):
	def refused(self, request, event):
		with self.assertRaises(ProviderError):
			self.provider().run(request)
		self.assertEqual(FakePopen.instances, [])
		if event:
			self.assertIn(event, [e for e, _ in self.audits])

	def test_disabled_by_default(self):
		with mock.patch.object(dl, "_conf", fake_conf(huf_microvm_provider_enabled=0)):
			self.refused(req(), None)

	def test_runtime_not_installed(self):
		with mock.patch.object(dl, "_docker", fake_docker(["runc", "runsc"])):
			self.refused(req(), "microvm_runtime_unavailable")

	def test_no_kvm(self):
		self.kvm = False
		self.refused(req(), "microvm_kvm_unavailable")

	def test_docker_unreachable(self):
		def down(args, timeout=15, docker_bin="docker"):
			return SimpleNamespace(returncode=1, stdout="", stderr="cannot connect")

		with mock.patch.object(dl, "_docker", down):
			with self.assertRaises(ProviderUnavailable):
				self.provider().run(req())
		self.assertEqual(FakePopen.instances, [])

	def test_missing_docker_binary(self):
		with mock.patch.object(dl, "_docker", side_effect=ProviderUnavailable("docker binary not found")):
			with self.assertRaises(ProviderUnavailable):
				self.provider().run(req())

	def test_tier_gating(self):
		for tier in ("Trusted", "Restricted", None):
			with self.subTest(tier):
				self.audits.clear()
				self.refused(req(isolation_tier=tier), "microvm_tier_refused")

	def test_broker_workspace_and_network_policy_refused(self):
		self.refused(req(needs_broker=True), None)
		self.refused(req(workspace={"volume": "huf-ws-a", "mode": "rw"}), None)
		self.refused(req(network_policy="allow example.com"), None)

	def test_image_must_be_allowlisted(self):
		self.refused(req(provider_config={"template": "evil/img:1"}), None)
		with mock.patch.object(dl, "_conf", fake_conf(huf_microvm_image_allowlist=[])):
			self.refused(req(), None)

	def test_probe(self):
		caps = self.provider().probe()
		self.assertTrue(caps["microvm_ready"])
		self.assertEqual(caps["kata"], ["kata", "kata-qemu"])
		self.assertFalse(caps["gvisor"])


class TestGvisorForUntrusted(MicroVMBase):
	def docker(self, **kw):
		return get_provider("docker_local")

	def test_untrusted_gets_required_runtime(self):
		with mock.patch.object(dl, "_conf", fake_conf(huf_docker_untrusted_runtime="runsc")), mock.patch.object(
			dl, "_docker", fake_docker(["runc", "runsc"])
		):
			self.docker().run(req())
		argv = FakePopen.instances[0].argv
		self.assertEqual(argv[argv.index("--runtime") + 1], "runsc")

	def test_untrusted_cannot_ask_for_runc(self):
		with mock.patch.object(dl, "_conf", fake_conf(huf_docker_untrusted_runtime="runsc")):
			with self.assertRaises(ProviderError):
				self.docker().run(req(runtime="runc"))
		self.assertEqual(FakePopen.instances, [])
		self.assertIn("runtime_policy_violation", [e for e, _ in self.audits])

	def test_missing_runsc_fails_closed_with_audit(self):
		with mock.patch.object(dl, "_conf", fake_conf(huf_docker_untrusted_runtime="runsc")), mock.patch.object(
			dl, "_docker", fake_docker(["runc"])
		):
			with self.assertRaises(ProviderError) as cm:
				self.docker().run(req())
		self.assertIn("runsc", str(cm.exception))
		self.assertEqual(FakePopen.instances, [])
		self.assertIn("runtime_unavailable", [e for e, _ in self.audits])

	def test_not_required_by_default_and_other_tiers_unaffected(self):
		self.docker().run(req())
		self.assertNotIn("--runtime", FakePopen.instances[0].argv)
		with mock.patch.object(dl, "_conf", fake_conf(huf_docker_untrusted_runtime="runsc")), mock.patch.object(
			dl, "_docker", fake_docker(["runc"])
		):
			self.docker().run(req(isolation_tier="Restricted"))
		self.assertNotIn("--runtime", FakePopen.instances[1].argv)

	def test_bad_site_setting_fails_closed(self):
		with mock.patch.object(dl, "_conf", fake_conf(huf_docker_untrusted_runtime="kata")):
			with self.assertRaises(ProviderError):
				self.docker().run(req())

	def test_policy_check_blocks_unsafe_argv(self):
		with mock.patch.object(dl, "reject_docker_args", return_value="--privileged is not allowed"):
			with self.assertRaises(ProviderError):
				dl.build_argv("r1", IMAGE)

	def test_remote_runtime_probe(self):
		provider = dr.DockerRemoteProvider()

		def probe(rc, out, runtime="runsc"):
			fake = SimpleNamespace(_remote_oneshot=lambda transport, cmd, timeout=5: (rc, out))
			# `from huf.ai.tools import ssh_execution` prefers the package attribute (set once the real
			# module was imported by an earlier test) over sys.modules, so patch both.
			import huf.ai.tools as tools_pkg

			with (
				mock.patch.dict("sys.modules", {"huf.ai.tools.ssh_execution": fake}),
				mock.patch.object(tools_pkg, "ssh_execution", fake, create=True),
			):
				provider._require_remote_runtime(object(), runtime)

		probe(0, json.dumps({"runc": {}, "runsc": {}}))
		for rc, out in ((0, json.dumps({"runc": {}})), (1, ""), (0, "garbage")):
			with self.subTest(rc=rc, out=out), self.assertRaises(ProviderError):
				probe(rc, out)
		self.assertIn("runtime_unavailable", [e for e, _ in self.audits])


class TestRuntimePolicyUnits(unittest.TestCase):
	def test_effective_runtime(self):
		self.assertEqual(rp.effective_runtime("Untrusted", None, "runsc"), "runsc")
		self.assertEqual(rp.effective_runtime("Untrusted", "runsc", "runsc"), "runsc")
		self.assertEqual(rp.effective_runtime("Restricted", "runc", "runsc"), "runc")
		self.assertIsNone(rp.effective_runtime("Untrusted", None, None))
		with self.assertRaises(ProviderError):
			rp.effective_runtime("Untrusted", "runc", "runsc")

	def test_probe_flags(self):
		self.assertFalse(rp.probe(["runc", "kata"], kvm_present=False)["microvm_ready"])
		self.assertTrue(rp.probe(["runc", "runsc"], kvm_present=False)["gvisor"])

	def test_audit_never_raises(self):
		rp.audit("x", a=1)
