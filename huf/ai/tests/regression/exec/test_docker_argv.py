"""Docker tool argv policy: endpoint injection, mounts, env inheritance, flag-shaped names, allowlist."""

import subprocess
import types

import pytest

from huf.ai.runtime import isolation as iso
from huf.ai.tools import docker_execution as dx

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
		return dx._handle_action(**kw)

	state.call = call
	return state


def _argv(docker):
	return docker.calls[-1][0]


class TestEndpointInjection:
	@pytest.mark.xfail(strict=True, reason="BUG R1#2: model-supplied connection_string goes straight to docker -H")
	@pytest.mark.parametrize("endpoint", ["tcp://127.0.0.1:2375", "ssh://root@attacker", "unix:///var/run/docker.sock"])
	def test_connection_string_not_forwarded(self, docker, endpoint):
		docker.call(action="list_containers", connection_string=endpoint)
		assert not docker.calls or "-H" not in _argv(docker)

	@pytest.mark.xfail(strict=True, reason="BUG R1#2: model-supplied context_name goes straight to docker --context")
	def test_context_name_not_forwarded(self, docker):
		docker.call(action="list_containers", context_name="prod-remote")
		assert not docker.calls or "--context" not in _argv(docker)

	@pytest.mark.xfail(strict=True, reason="BUG R1#2: model-supplied tls_* paths are forwarded to the docker CLI")
	def test_tls_paths_not_forwarded(self, docker):
		docker.call(action="list_containers", connection_string="tcp://h:2376", tls_verify=True,
			tls_ca_cert="/etc/ssl/ca.pem", tls_cert="/home/u/cert.pem", tls_key="/home/u/key.pem")
		assert not docker.calls or not {"--tlscacert", "--tlscert", "--tlskey"} & set(_argv(docker))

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

	@pytest.mark.xfail(strict=True, reason="BUG R1#8: mount policy is a deny-list; /home, /opt, /srv, /usr and ~/.ssh binds allowed")
	@pytest.mark.parametrize("spec", ["/home/ubuntu:/h", "/opt/bench:/b", "/srv/data:/d", "/usr:/u", "/home/ubuntu/.ssh:/s"])
	def test_non_allowlisted_host_dirs_rejected(self, docker, spec):
		res = docker.call(action=RUN, image="alpine", volumes=spec)
		assert res["success"] is False and docker.calls == []

	@pytest.mark.xfail(strict=True, reason="BUG R1#8: --volumes-from / --network container: / --pid container: share another container's namespace")
	@pytest.mark.parametrize("args", [["--volumes-from", "victim"], ["--network", "container:victim"], ["--pid", "container:victim"]])
	def test_container_sharing_flags_rejected(self, args):
		assert iso.reject_docker_args(["run", *args, "img"]) is not None

	@pytest.mark.xfail(strict=True, reason="BUG R1#8: --user root is allowed for run_container")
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
	@pytest.mark.xfail(strict=True, reason="BUG R1#7: '-e NAME' without '=value' copies the worker's own env var into the container")
	def test_valueless_env_rejected(self, docker):
		res = docker.call(action=RUN, image="alpine", environment="AWS_SECRET_ACCESS_KEY")
		assert res["success"] is False

	def test_valued_env_passed_through(self, docker):
		docker.call(action=RUN, image="alpine", environment="A=1,B=2")
		argv = _argv(docker)
		assert argv.count("-e") == 2 and "A=1" in argv and "B=2" in argv

	@pytest.mark.xfail(strict=True, reason="BUG R1#7: docker subprocess inherits the full worker environment (no sanitized env=)")
	def test_subprocess_gets_sanitized_env(self, docker):
		docker.call(action="list_containers")
		env = docker.calls[-1][1].get("env")
		assert env is not None and "AWS_SECRET_ACCESS_KEY" not in env


class TestFlagShapedNames:
	@pytest.mark.parametrize("name", ["--follow", "-f", "--all"])
	def test_exec_rejects_leading_dash_container(self, docker, name):
		res = docker.call(action="exec_container", container=name, command="id")
		assert res["success"] is False and docker.calls == []

	@pytest.mark.xfail(strict=True, reason="BUG R1#9: leading-dash guard only covers exec_container; other actions accept flag-shaped names")
	@pytest.mark.parametrize("action", ["inspect_container", "logs", "start_container", "stop_container",
		"restart_container", "remove_container"])
	def test_other_actions_reject_leading_dash_container(self, docker, action):
		res = docker.call(action=action, container="--follow", confirm_destructive=True)
		assert res["success"] is False and docker.calls == []

	@pytest.mark.xfail(strict=True, reason="BUG R1#9: leading-dash image names accepted by pull_image/run_container")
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
