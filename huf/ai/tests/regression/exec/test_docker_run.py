"""Docker tool execution paths: local subprocess results, output size, SSH-routed docker, compose rendering."""

import json
import subprocess
import types

import pytest

from huf.ai.runtime import isolation as iso
from huf.ai.tools import docker_execution as dx

from ._fakes import FakeFrappe, agent_doc, conn_doc


@pytest.fixture
def base(monkeypatch):
	fake = FakeFrappe(docs={("SSH Connection", "conn-1"): conn_doc(), ("SSH Connection", "off"): conn_doc("off", enabled=0)})
	monkeypatch.setattr(dx, "frappe", fake)
	monkeypatch.setattr(iso, "wrapper_strict", lambda: True)
	monkeypatch.setattr(iso, "enforcement_enabled", lambda: False)
	monkeypatch.setattr(iso, "assert_tier", lambda *a, **k: {})
	return fake


class TestRunSubprocess:
	def _patch(self, monkeypatch, exc=None, result=None):
		def run(cmd, **kw):
			if exc:
				raise exc
			return result

		monkeypatch.setattr(dx.subprocess, "run", run)

	def test_success_shape(self, monkeypatch):
		self._patch(monkeypatch, result=subprocess.CompletedProcess(["d"], 0, "ok", "warn"))
		assert dx._run_subprocess(["d"]) == {"success": True, "output": "ok", "stderr": "warn", "exit_code": 0}

	def test_nonzero_exit(self, monkeypatch):
		self._patch(monkeypatch, exc=subprocess.CalledProcessError(125, ["d"], output="o", stderr="no such container"))
		res = dx._run_subprocess(["d"])
		assert res["success"] is False and res["exit_code"] == 125 and res["error"] == "no such container"

	def test_nonzero_exit_without_stderr_uses_stdout(self, monkeypatch):
		self._patch(monkeypatch, exc=subprocess.CalledProcessError(1, ["d"], output="only stdout", stderr=""))
		assert dx._run_subprocess(["d"])["error"] == "only stdout"

	def test_timeout_message_and_empty_output(self, monkeypatch):
		self._patch(monkeypatch, exc=subprocess.TimeoutExpired(["d"], 5))
		res = dx._run_subprocess(["d"], timeout=5)
		assert res["success"] is False and "timed out after 5 seconds" in res["error"] and res["output"] == ""

	def test_docker_cli_missing(self, monkeypatch):
		self._patch(monkeypatch, exc=FileNotFoundError("docker"))
		res = dx._run_subprocess(["docker"])
		assert res["success"] is False and "not installed" in res["error"]

	def test_timeout_result_is_json_serializable(self, monkeypatch):
		self._patch(monkeypatch, exc=subprocess.TimeoutExpired(["d"], 5, output=b"partial", stderr=b"err"))
		json.dumps(dx._run_subprocess(["d"], timeout=5))

	def test_local_output_is_capped(self, monkeypatch):
		big = "x" * (8 * 1024 * 1024)
		self._patch(monkeypatch, result=subprocess.CompletedProcess(["d"], 0, big, ""))
		assert len(dx._run_subprocess(["docker", "logs", "c"])["output"]) <= 2 * 1024 * 1024

	def test_logs_default_tail(self, base, monkeypatch):
		seen = []
		monkeypatch.setattr(dx.subprocess, "run", lambda cmd, **kw: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
		dx._handle_action(action="logs", container="c1")
		assert "--tail" in seen[0]


class TestResultParsing:
	def _run(self, base, monkeypatch, stdout, action, stderr=""):
		monkeypatch.setattr(dx.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout, stderr))
		return dx._handle_action(action=action, container="c1")

	def test_list_containers_parses_json_lines_and_keeps_garbage(self, base, monkeypatch):
		res = self._run(base, monkeypatch, '{"ID":"a"}\n\nnot json\n{"ID":"b"}\n', "list_containers")
		assert res["output"] == [{"ID": "a"}, "not json", {"ID": "b"}]

	def test_inspect_parses_json(self, base, monkeypatch):
		res = self._run(base, monkeypatch, '[{"Id": "abc"}]', "inspect_container")
		assert res["output"] == [{"Id": "abc"}]

	def test_inspect_non_json_left_as_text(self, base, monkeypatch):
		assert self._run(base, monkeypatch, "Error: nope", "inspect_container")["output"] == "Error: nope"

	def test_stderr_appended_to_output_on_success(self, base, monkeypatch):
		assert self._run(base, monkeypatch, "line\n", "logs", stderr="note\n")["output"] == "line\nnote\n"


class TestSshRoutedDocker:
	@pytest.fixture
	def transport(self, base, monkeypatch):
		from huf.ai.tools import ssh_execution as ssh

		state = types.SimpleNamespace(connected=[], closed=False, cmds=[], limits=[], exit_code=0, stdout="ok", stderr="")
		tr = types.SimpleNamespace(close=lambda: setattr(state, "closed", True))

		def connect(doc, limits):
			state.connected.append(doc.name)
			state.limits.append(limits)
			return tr, "fp", "ssh-ed25519"

		def run(transport, cmd, limits, fp, kt):
			state.cmds.append(cmd)
			return types.SimpleNamespace(exit_code=state.exit_code, stdout=state.stdout, stderr=state.stderr)

		monkeypatch.setattr(ssh, "frappe", base)
		monkeypatch.setattr(ssh, "has_capability", lambda user, cap: True)
		monkeypatch.setattr(ssh, "_connect_transport", connect)
		monkeypatch.setattr(ssh, "_run_exec_over_transport", run)
		return state

	def test_command_is_shell_quoted(self, base, transport):
		dx._handle_action(action="exec_container", container="c1", command="echo 'a; b'", user="1000", ssh_connection="conn-1", agent_doc=agent_doc())
		assert transport.cmds == ["docker exec --user 1000 c1 echo 'a; b'"]

	def test_argument_with_shell_metacharacters_quoted(self, base, transport):
		dx._handle_action(action="inspect_container", container="c1; reboot", ssh_connection="conn-1", agent_doc=agent_doc())
		assert transport.cmds == ["docker inspect 'c1; reboot'"]

	def test_nonzero_exit_maps_to_failure_and_closes_transport(self, base, transport):
		transport.exit_code, transport.stderr = 1, "denied"
		res = dx._handle_action(action="start_container", container="c1", ssh_connection="conn-1", agent_doc=agent_doc())
		assert res["success"] is False and res["error"] == "denied" and res["exit_code"] == 1 and transport.closed

	def test_limits_use_one_megabyte_caps_and_clamped_timeout(self, base, transport):
		dx._handle_action(action="list_images", ssh_connection="conn-1", timeout_seconds=10**6, agent_doc=agent_doc())
		lim = transport.limits[0]
		assert lim["execution_timeout_seconds"] == 300 and lim["stdout_max_bytes"] == 1048576
		assert lim["combined_output_max_bytes"] == 2097152

	def test_missing_connection_raises(self, base, transport):
		res = dx._handle_action(action="list_images", ssh_connection="ghost", agent_doc=agent_doc(allowed=("ghost",)))
		assert res["success"] is False and transport.connected == []

	def test_no_agent_context_rejected(self, base, transport):
		res = dx._handle_action(action="list_images", ssh_connection="conn-1")
		assert res["success"] is False and transport.connected == []

	def test_disabled_connection_rejected(self, base, transport):
		res = dx._handle_action(action="list_containers", ssh_connection="off", agent_doc=agent_doc(allowed=("off",)))
		assert transport.connected == [] and res["success"] is False

	def test_connection_outside_agent_allowlist_rejected(self, base, transport):
		agent = agent_doc(allowed=("other",), allow_ssh=0)
		res = dx._handle_action(action="list_containers", ssh_connection="conn-1", agent_doc=agent)
		assert transport.connected == [] and res["success"] is False


class TestComposeRendering:
	def _up(self, base, monkeypatch, rendered):
		def run(cmd, **kw):
			return subprocess.CompletedProcess(cmd, 0, rendered if "config" in cmd else "up", "")

		monkeypatch.setattr(dx.subprocess, "run", run)
		return dx._handle_action(action="compose_up", compose_file="c.yml")

	def test_privileged_service_rejected(self, base, monkeypatch):
		res = self._up(base, monkeypatch, json.dumps({"services": {"a": {"privileged": True}}}))
		assert res["success"] is False and "privileged" in res["error"]

	def test_docker_sock_bind_rejected(self, base, monkeypatch):
		cfg = {"services": {"a": {"volumes": [{"type": "bind", "source": "/var/run/docker.sock", "target": "/s"}]}}}
		assert self._up(base, monkeypatch, json.dumps(cfg))["success"] is False

	@pytest.mark.parametrize("rendered", ["", "not json", "[]", json.dumps({"services": []})])
	def test_unrenderable_config_fails_closed(self, base, monkeypatch, rendered):
		assert self._up(base, monkeypatch, rendered)["success"] is False

	def test_clean_config_runs_up(self, base, monkeypatch):
		assert self._up(base, monkeypatch, json.dumps({"services": {"a": {"image": "x"}}}))["success"] is True

	@pytest.mark.parametrize("section", ["secrets", "configs"])
	@pytest.mark.parametrize("src", ["/etc/shadow", "/root/.ssh/id_rsa", "/var/run/docker.sock", "/"])
	def test_secrets_and_configs_sources_outside_policy_rejected(self, section, src):
		cfg = {"services": {"a": {"image": "x"}}, section: {"s": {"file": src}}}
		err = iso.reject_compose_config(cfg)
		assert err is not None and "sensitive host file source" in err

	@pytest.mark.parametrize("section", ["secrets", "configs"])
	def test_secrets_and_configs_benign_sources_allowed(self, section):
		cfg = {"services": {"a": {"image": "x"}}, section: {"s": {"file": "./app/secret.txt"}, "e": {"environment": "X"}}}
		assert iso.reject_compose_config(cfg) is None
