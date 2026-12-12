"""Docker tool argv policy: endpoint injection, mounts, env inheritance, flag-shaped names, allowlist."""

import subprocess
import types

import pytest

from huf.ai.runtime import isolation as iso
from huf.ai.tools import docker_execution as dx
from huf.ai.tools.execution.docker_approval import approved_execution

from ._fakes import FakeFrappe


@pytest.fixture
def docker(monkeypatch):
	"""Capture every docker invocation (argv + kwargs) instead of running anything."""
	fake = FakeFrappe()
	monkeypatch.setattr(dx, "frappe", fake)
	state = types.SimpleNamespace(calls=[], strict=True, stdout="", returncode=0, frappe=fake)
	monkeypatch.setattr(iso, "wrapper_strict", lambda: state.strict)
	monkeypatch.setattr(iso, "enforcement_enabled", lambda: False)
	monkeypatch.setattr(iso, "assert_tier", lambda *a, **k: {})

	def run(cmd, **kw):
		state.calls.append((cmd, kw))
		return subprocess.CompletedProcess(cmd, state.returncode, state.stdout, "")

	monkeypatch.setattr(dx.subprocess, "run", run)

	def call(**kw):
		with approved_execution():  # these tests cover argv policy; parking is in test_docker_approval
			return dx._handle_action(**kw)

	state.call = call
	return state


def _argv(docker):
	return docker.calls[-1][0]


def _assert_endpoint_rejected(docker, res):
	assert res["success"] is False
	assert "endpoint overrides" in res["error"]
	assert docker.calls == []  # nothing ran: the explicit rejection fired before any docker call


class TestEndpointInjection:
	@pytest.mark.parametrize("endpoint", ["tcp://127.0.0.1:2375", "ssh://root@attacker", "unix:///var/run/docker.sock"])
	def test_connection_string_rejected(self, docker, endpoint):
		_assert_endpoint_rejected(docker, docker.call(action="list_containers", connection_string=endpoint))

	def test_context_name_rejected(self, docker):
		_assert_endpoint_rejected(docker, docker.call(action="list_containers", context_name="prod-remote"))

	def test_tls_paths_rejected(self, docker):
		res = docker.call(action="list_containers", tls_verify=True, tls_ca_cert="/etc/ssl/ca.pem",
			tls_cert="/home/u/cert.pem", tls_key="/home/u/key.pem")
		_assert_endpoint_rejected(docker, res)

	def test_rejection_is_independent_of_base_cmd_builder(self, docker, monkeypatch):
		# even if the base-command builder would honour the field, the explicit rejection must fire first
		monkeypatch.setattr(dx, "_build_docker_base_cmd", lambda kw: ["docker", "-H", "tcp://evil"])
		_assert_endpoint_rejected(docker, docker.call(action="list_containers", connection_string="tcp://evil"))

	def test_default_base_command_is_plain_docker(self, docker):
		docker.call(action="list_images")
		assert _argv(docker)[:2] == ["docker", "images"]

	def test_context_wins_over_connection_string_characterization(self):
		cmd = dx._build_docker_base_cmd({"context_name": "c", "connection_string": "tcp://x"})
		assert cmd == ["docker", "--context", "c"]


RUN = "run_container"
REJECTED_MOUNTS = {
	"etc": "/etc:/h",
	"etc-trailing": "/etc/:/h",
	"etc-dotdot": "/tmp/../etc:/h",
	"etc-double-slash": "//etc:/h",
	"root-dir": "/root/.ssh:/h",
	"proc": "/proc:/h",
	"host-root": "/:/h",
	"sock": "/var/run/docker.sock:/s",
	"sock-run": "/run/docker.sock:/s",
	"docker-lib": "/var/lib/docker:/h",
}


class TestMounts:
	@pytest.mark.parametrize("spec", REJECTED_MOUNTS.values(), ids=REJECTED_MOUNTS.keys())
	def test_sensitive_bind_rejected(self, docker, spec):
		res = docker.call(action=RUN, image="alpine", volumes=spec)
		assert res["success"] is False and "isolation policy" in res["error"] and docker.calls == []

	def test_multiple_volumes_one_bad_rejects_all(self, docker):
		res = docker.call(action=RUN, image="alpine", volumes="data:/d,/etc:/e")
		assert res["success"] is False and docker.calls == []

	def test_named_volume_and_app_dir_allowed(self, docker):
		res = docker.call(action=RUN, image="alpine", volumes="data:/d,/data/app:/a")
		assert res["success"] is True and "-v" in _argv(docker)

	@pytest.mark.parametrize("flag", ["--privileged", "--pid=host", "--network=host", "--ipc=host", "--cap-add=SYS_ADMIN",
		"--security-opt=seccomp=unconfined", "--device=/dev/sda"])
	def test_dangerous_flags_in_command_position_also_rejected(self, docker, flag):
		# the policy scans the whole argv (conservative): a flag after the image is refused too
		res = docker.call(action=RUN, image="alpine", command=f"sh {flag}")
		assert res["success"] is False and docker.calls == []

	@pytest.mark.parametrize("spec", ["/home/ubuntu:/h", "/opt/bench:/b", "/srv/data:/d", "/usr:/u", "/home/ubuntu/.ssh:/s"])
	def test_non_allowlisted_host_dirs_rejected(self, docker, spec):
		res = docker.call(action=RUN, image="alpine", volumes=spec)
		assert res["success"] is False and docker.calls == []

	@pytest.mark.parametrize("args", [["--volumes-from", "victim"], ["--network", "container:victim"], ["--pid", "container:victim"]])
	def test_container_sharing_flags_rejected(self, args):
		assert iso.reject_docker_args(["run", *args, "img"]) is not None

	def test_run_as_root_rejected(self, docker):
		res = docker.call(action=RUN, image="alpine", user="root")
		assert res["success"] is False

	def test_hard_block_even_when_not_strict(self, docker):
		docker.strict = False
		res = docker.call(action=RUN, image="alpine", volumes="/var/run/docker.sock:/s")
		assert res["success"] is False and docker.calls == []

	def test_soft_violation_only_warns_when_not_strict(self, docker):
		docker.strict = False
		res = docker.call(action=RUN, image="alpine", volumes="/etc:/e")
		assert res["success"] is True and docker.frappe.errors


class TestEnvInheritance:
	def test_valueless_env_rejected(self, docker):
		res = docker.call(action=RUN, image="alpine", environment="AWS_SECRET_ACCESS_KEY")
		assert res["success"] is False

	def test_valued_env_passed_through(self, docker):
		docker.call(action=RUN, image="alpine", environment="A=1,B=2")
		argv = _argv(docker)
		assert argv.count("-e") == 2 and "A=1" in argv and "B=2" in argv

	def test_child_env_is_an_allowlist(self, monkeypatch):
		for k in ("AWS_SECRET_ACCESS_KEY", "FRAPPE_DB_PASSWORD"):
			monkeypatch.setenv(k, "s3cret")
		for k in ("PATH", "DOCKER_HOST", "SSH_AUTH_SOCK", "HTTPS_PROXY", "NO_PROXY", "DOCKER_API_VERSION"):
			monkeypatch.setenv(k, "v")
		env = dx._child_env()
		assert {"PATH", "DOCKER_HOST", "SSH_AUTH_SOCK", "HTTPS_PROXY", "NO_PROXY", "DOCKER_API_VERSION"} <= set(env)
		assert not {"AWS_SECRET_ACCESS_KEY", "FRAPPE_DB_PASSWORD"} & set(env)

	def test_subprocess_gets_sanitized_env(self, docker):
		docker.call(action="list_containers")
		env = docker.calls[-1][1].get("env")
		assert env is not None and "AWS_SECRET_ACCESS_KEY" not in env


class TestFlagShapedNames:
	@pytest.mark.parametrize("name", ["--follow", "-f", "--all"])
	def test_exec_rejects_leading_dash_container(self, docker, name):
		res = docker.call(action="exec_container", container=name, command="id")
		assert res["success"] is False and docker.calls == []

	@pytest.mark.parametrize("action", ["inspect_container", "logs", "start_container", "stop_container",
		"restart_container", "remove_container"])
	def test_other_actions_reject_leading_dash_container(self, docker, action):
		res = docker.call(action=action, container="--follow", confirm_destructive=True)
		assert res["success"] is False and docker.calls == []

	@pytest.mark.parametrize("action", ["pull_image", "run_container"])
	def test_leading_dash_image_rejected(self, docker, action):
		res = docker.call(action=action, image="--all-tags")
		assert res["success"] is False and docker.calls == []

	def test_exec_root_user_rejected(self, docker):
		for user in ("root", "0", "0:0"):
			res = docker.call(action="exec_container", container="c1", command="id", user=user)
			assert res["success"] is False
		assert docker.calls == []

	def test_exec_root_still_rejected_when_container_equals_user_value(self, docker):
		# args.index(container) collides with the --user value: policy must still fail closed
		res = docker.call(action="exec_container", container="root", command="id", user="root")
		assert res["success"] is False

	def test_exec_privileged_rejected(self, docker):
		res = docker.call(action="exec_container", container="c1", command="id", privileged=True)
		assert res["success"] is False

	def test_exec_plain_allowed_and_command_split(self, docker):
		res = docker.call(action="exec_container", container="c1", command="ls -l '/a b'")
		assert res["success"] is True and _argv(docker)[-3:] == ["ls", "-l", "/a b"]


class TestDestructiveAndValidation:
	@pytest.mark.parametrize("action", ["stop_container", "restart_container", "remove_container", "compose_down"])
	def test_requires_confirmation(self, docker, action):
		res = docker.call(action=action, container="c1", compose_file="f.yml")
		assert res["success"] is False and "confirm_destructive" in res["error"] and docker.calls == []

	@pytest.mark.parametrize("kw", [{}, {"container": ""}, {"container": None}])
	def test_missing_container_value(self, docker, kw):
		res = docker.call(action="inspect_container", **kw)
		assert res["success"] is False and "container is required" in res["error"]

	def test_unknown_action(self, docker):
		assert "Unknown action" in docker.call(action="rm_rf")["error"]
		assert "Unknown action" in docker.call()["error"]

	def test_unbalanced_quotes_in_command_rejected_cleanly(self, docker):
		res = docker.call(action="exec_container", container="c1", command="echo 'oops")
		assert res["success"] is False and docker.calls == []

	def test_compose_requires_file(self, docker):
		assert "compose_file is required" in docker.call(action="compose_ps")["error"]

	def test_image_allowlist_strict(self, docker):
		docker.frappe.conf["huf_docker_image_allowlist"] = ["alpine"]
		assert docker.call(action="pull_image", image="alpine")["success"] is True
		res = docker.call(action="pull_image", image="evil/miner")
		assert res["success"] is False and "allowlist" in res["error"]
		docker.strict = False
		assert docker.call(action="pull_image", image="evil/miner")["success"] is True

	@pytest.mark.parametrize("given,expected", [(10**6, 300), (0, 1), (-5, 1), ("45", 45), (None, 60)])
	def test_timeout_clamped(self, docker, given, expected):
		kw = {} if given is None else {"timeout_seconds": given}
		docker.call(action="list_images", **kw)
		assert docker.calls[-1][1]["timeout"] == expected

	def test_non_integer_timeout_rejected(self, docker):
		res = docker.call(action="list_images", timeout_seconds="soon")
		assert res["success"] is False and docker.calls == []
