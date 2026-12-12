"""SSH queued job: revalidation at run time, concurrency slots, result mapping, truncation."""

import sys
import types

import frappe
import pytest

from huf.ai.tools import ssh_execution as ssh

from ._fakes import FakeFrappe, agent_doc, conn_doc


class _Call(types.SimpleNamespace):
	def save(self, **_kw):
		self.saves = getattr(self, "saves", 0) + 1


def _result(**over):
	vals = dict(stdout="out", stderr="", exit_code=0, exit_status="Ok", wall_s=0.5, output_bytes=3,
		limits_hit=False, host_key_fingerprint="fp", host_key_type="ssh-ed25519", timed_out=False,
		idle_timed_out=False, remote_kill=None)
	vals.update(over)
	return ssh.SSHExecutionResult(**vals)


@pytest.fixture
def env(monkeypatch):
	call = _Call(name="call-1", ssh_connection="conn-1", status=None)
	fake = FakeFrappe(docs={
		("Agent Tool Call", "call-1"): call,
		("SSH Connection", "conn-1"): conn_doc(),
		("Agent", "agent-1"): agent_doc(),
	})
	monkeypatch.setattr(ssh, "frappe", fake)
	monkeypatch.setattr(ssh, "has_capability", lambda u, c: True)
	monkeypatch.setitem(sys.modules, "huf.ai.conversation_manager",
		types.SimpleNamespace(sync_tool_status_to_message=lambda name: None))
	fake.call = call
	fake.transport = types.SimpleNamespace(closed=False, close=lambda: setattr(fake.transport, "closed", True))
	fake.runs = []

	def connect(doc, limits):
		return fake.transport, "fp", "ssh-ed25519"

	def run(transport, command, limits, fp, kt):
		fake.runs.append(command)
		return fake.result

	fake.result = _result()
	monkeypatch.setattr(ssh, "_connect_transport", connect)
	monkeypatch.setattr(ssh, "_run_exec_over_transport", run)
	return fake


def _go(env, **over):
	kw = dict(agent_tool_call_name="call-1", command="id", policy_snapshot={"limits": {}},
		acting_user="u@x.com", connection_name="conn-1", agent_name="agent-1")
	kw.update(over)
	ssh._execute_job(**kw)


def test_success_marks_completed(env):
	_go(env)
	assert env.call.status == "Completed" and env.call.exit_status == "Ok"
	assert env.call.tool_result["stdout"] == "out" and env.transport.closed
	assert env.cache_store == {}  # slot released


@pytest.mark.parametrize("code", [1, 5, 255])
def test_nonzero_exit_marks_failed(env, code):
	env.result = _result(exit_code=code, exit_status="Error", stderr="boom")
	_go(env)
	assert env.call.status == "Failed" and "boom" in env.call.error_message
	assert env.call.tool_result["exit_code"] == code


def test_timeout_result_marks_failed_with_flags(env):
	env.result = _result(exit_code=None, exit_status="Timeout", timed_out=True, limits_hit=True)
	_go(env)
	assert env.call.status == "Failed" and env.call.limits_hit == 1
	assert env.call.resource_usage["timed_out"] is True


def test_result_text_truncated_to_limit(env):
	env.result = _result(stdout="A" * 500, stderr="E" * 500)
	ssh._apply_result(env.call, env.result, {"stdout_max_bytes": 100, "stderr_max_bytes": 50})
	assert len(env.call.tool_result["stdout"]) < 200 and "truncated" in env.call.tool_result["stdout"]
	assert "truncated" in env.call.tool_result["stderr"]


@pytest.mark.parametrize("missing", ["acting_user", "agent_name"])
def test_missing_identity_fails_closed_without_connecting(env, missing, monkeypatch):
	monkeypatch.setattr(ssh, "_connect_transport", lambda *a: pytest.fail("must not connect"))
	_go(env, **{missing: None})
	assert env.call.status == "Failed" and "missing the original" in env.call.error_message


def test_revalidates_allowlist_at_run_time(env, monkeypatch):
	env.docs[("Agent", "agent-1")] = agent_doc(allowed=("someone-else",))
	monkeypatch.setattr(ssh, "_connect_transport", lambda *a: pytest.fail("must not connect"))
	_go(env)
	assert env.call.status == "Failed" and "allowlisted" in env.call.error_message


def test_connection_disabled_after_approval_is_refused(env, monkeypatch):
	env.docs[("SSH Connection", "conn-1")] = conn_doc(enabled=0)
	monkeypatch.setattr(ssh, "_connect_transport", lambda *a: pytest.fail("must not connect"))
	_go(env)
	assert env.call.status == "Failed" and "disabled" in env.call.error_message


def test_capability_revoked_after_approval_is_refused(env, monkeypatch):
	monkeypatch.setattr(ssh, "has_capability", lambda u, c: False)
	_go(env)
	assert env.call.status == "Failed" and "permission" in env.call.error_message


def test_host_key_mismatch_recorded_and_slot_released(env, monkeypatch):
	def boom(doc, limits):
		raise frappe.ValidationError("SSH host key mismatch for conn-1")

	monkeypatch.setattr(ssh, "_connect_transport", boom)
	_go(env)
	assert env.call.status == "Failed" and "host key mismatch" in env.call.error_message
	assert env.cache_store == {} and env.errors  # slot freed, error logged


def test_exec_exception_closes_transport(env, monkeypatch):
	def boom(*a):
		raise OSError("connection reset")

	monkeypatch.setattr(ssh, "_run_exec_over_transport", boom)
	_go(env)
	assert env.transport.closed and env.call.status == "Failed" and "OSError" in env.call.error_message


def test_concurrency_limit_blocks_second_command(env, monkeypatch):
	env.cache_store[ssh._connection_counter_key("conn-1")] = 1
	monkeypatch.setattr(ssh, "_connect_transport", lambda *a: pytest.fail("must not connect"))
	_go(env)
	assert env.call.status == "Failed" and "maximum allowed concurrent" in env.call.error_message
	assert env.cache_store[ssh._connection_counter_key("conn-1")] == 1  # not released by the loser


def test_slot_counter_acquire_release_roundtrip(env):
	ssh._acquire_connection_slot("c", 2)
	ssh._acquire_connection_slot("c", 2)
	with pytest.raises(frappe.ValidationError):
		ssh._acquire_connection_slot("c", 2)
	ssh._release_connection_slot("c")
	ssh._release_connection_slot("c")
	assert env.cache_store == {}


def test_load_pending_rejects_tampered_command(env):
	ssh.stash_pending_execution("ap-1", command="ls", policy_snapshot={}, acting_user="u", connection_name="c",
		agent_name="a")
	approval = types.SimpleNamespace(name="ap-1", code_ref=ssh._sha256("rm -rf /"))
	with pytest.raises(frappe.ValidationError, match="integrity"):
		ssh.load_pending_execution(approval)


def test_load_pending_expired_hold(env):
	with pytest.raises(ssh.PendingExecutionExpired):
		ssh.load_pending_execution(types.SimpleNamespace(name="gone", code_ref="x"))


def test_load_pending_roundtrip_and_clear(env):
	ssh.stash_pending_execution("ap-2", command="ls", policy_snapshot={"a": 1}, acting_user="u",
		connection_name="c", agent_name="a")
	payload = ssh.load_pending_execution(types.SimpleNamespace(name="ap-2", code_ref=ssh._sha256("ls")))
	assert payload["command"] == "ls" and payload["policy_snapshot"] == {"a": 1}
	ssh.clear_pending_execution("ap-2")
	assert env.cache_store == {}
