"""Docker tool approval flow: destructive and mounting actions park behind a real Agent Execution Approval."""

import json
import subprocess
import types

import frappe
import pytest

from huf.ai.runtime import isolation as iso
from huf.ai.tools import docker_execution as dx
from huf.ai.tools.execution import docker_approval as da
from huf.huf.doctype.agent_execution_approval import agent_execution_approval as aea

from ._fakes import FakeFrappe, _Doc, agent_doc


@pytest.fixture
def env(monkeypatch):
	fake = FakeFrappe(docs={("Agent", "agent-1"): agent_doc()})
	state = types.SimpleNamespace(frappe=fake, calls=[], jobs=[], run_inline=False)
	for mod in (dx, da):
		monkeypatch.setattr(mod, "frappe", fake)
	monkeypatch.setattr(iso, "wrapper_strict", lambda: True)
	monkeypatch.setattr(iso, "enforcement_enabled", lambda: False)
	monkeypatch.setattr(iso, "assert_tier", lambda *a, **k: {})
	monkeypatch.setattr(da, "now_datetime", lambda: 0)
	monkeypatch.setattr(da, "add_to_date", lambda *a, **k: 1)

	def run(cmd, **kw):
		state.calls.append(cmd)
		return subprocess.CompletedProcess(cmd, 0, "done", "")

	monkeypatch.setattr(dx.subprocess, "run", run)

	def enqueue(kind, method, **kw):
		state.jobs.append((method, kw))
		if state.run_inline:
			kw.pop("timeout", None), kw.pop("now", None)
			da.execute_job(**kw)

	monkeypatch.setattr(da, "enqueue_job", enqueue)
	state.call = lambda **kw: dx.handle_action(agent_doc=agent_doc(), **kw)
	return state


def _rows(env):
	call, approval = env.frappe.created
	return call, approval


class TestParking:
	@pytest.mark.parametrize("kw", [
		{"action": "list_containers"}, {"action": "list_images"}, {"action": "inspect_container", "container": "c1"},
		{"action": "logs", "container": "c1"}, {"action": "start_container", "container": "c1"},
		{"action": "compose_ps", "compose_file": "f.yml"},
	])
	def test_read_only_actions_run_without_approval(self, env, kw):
		res = env.call(**kw)
		assert res["success"] is True and len(env.calls) == 1 and env.frappe.created == []

	@pytest.mark.parametrize("kw", [
		{"action": "stop_container", "container": "c1"}, {"action": "restart_container", "container": "c1"},
		{"action": "remove_container", "container": "c1"}, {"action": "compose_down", "compose_file": "f.yml"},
		{"action": "run_container", "image": "alpine", "volumes": "data:/d"},
		{"action": "run_container", "image": "alpine", "network": "bridge"},
		{"action": "run_container", "image": "alpine", "user": "1000"},
		{"action": "run_container", "image": "alpine", "ports": "8080:80"},
	])
	def test_confirmed_action_still_parks_and_runs_nothing(self, env, kw):
		res = env.call(confirm_destructive=True, **kw)
		assert res["status"] == "Pending Approval" and env.calls == []
		call, approval = _rows(env)
		assert approval.status == "Pending" and approval.execution_kind == "docker_exec"
		assert approval.requested_by == "agent.user@example.com" and approval.agent_tool_call == call.name
		assert env.frappe.cache_store  # payload held for the approver, not on the rows

	def test_confirm_flag_alone_is_not_enough_even_with_a_false_agent_context(self, env):
		assert env.call(action="remove_container", container="c1")["success"] is False
		assert env.frappe.created == []

	def test_privileged_exec_is_hard_blocked_and_the_gate_would_also_cover_it(self, env):
		res = env.call(action="exec_container", container="c1", command="id", privileged=True)
		assert res["success"] is False and env.frappe.created == []
		assert da.needs_approval("exec_container", {"privileged": True}) is True

	def test_root_exec_is_hard_blocked_before_any_approval(self, env):
		res = env.call(action="exec_container", container="c1", command="id", user="root")
		assert res["success"] is False and env.frappe.created == [] and env.calls == []

	def test_non_root_exec_user_needs_no_approval_but_root_does(self, env):
		assert env.call(action="exec_container", container="c1", command="ls", user="1000")["success"] is True
		assert da.needs_approval("exec_container", {"user": "0"}) is True
		assert da.needs_approval("exec_container", {"user": "root:root"}) is True
		assert da.needs_approval("exec_container", {"user": "1000"}) is False
		assert da.needs_approval("exec_container", {"user": "app:app"}) is False
		assert da.needs_approval("exec_container", {"user": "00"}) is True

	def test_exec_without_user_parks_for_approval_and_runs_nothing(self, env):
		assert da.needs_approval("exec_container", {}) is True
		assert da.needs_approval("exec_container", {"user": "  "}) is True
		res = env.call(action="exec_container", container="c1", command="ls", confirm_destructive=True)
		assert res["status"] == "Pending Approval" and env.calls == []
		assert _rows(env)[1].execution_kind == "docker_exec"

	def test_start_needs_no_approval(self, env):
		assert env.call(action="start_container", container="c1")["success"] is True
		assert env.frappe.created == []

	@pytest.mark.parametrize("svc", [
		{"volumes": [{"type": "volume", "source": "data", "target": "/d"}]}, {"network_mode": "bridge"},
		{"user": "1000"}, {"ports": [{"target": 80, "published": "8080"}]},
	])
	def test_compose_up_with_reaching_options_parks(self, env, monkeypatch, svc):
		cfg = json.dumps({"services": {"a": {"image": "x", **svc}}})
		monkeypatch.setattr(dx.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(
			cmd, 0, cfg if "config" in cmd else "up", ""))
		res = env.call(action="compose_up", compose_file="c.yml")
		assert res["status"] == "Pending Approval" and not any("up" in c for c in env.calls)

	def test_clean_compose_up_needs_no_approval(self, env, monkeypatch):
		cfg = json.dumps({"services": {"a": {"image": "x"}}})
		monkeypatch.setattr(dx.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(
			cmd, 0, cfg if "config" in cmd else "up", ""))
		assert env.call(action="compose_up", compose_file="c.yml")["success"] is True and env.frappe.created == []

	def test_plain_run_container_needs_no_approval(self, env):
		assert env.call(action="run_container", image="alpine")["success"] is True and len(env.calls) == 1

	def test_secrets_in_arguments_stay_off_the_rows(self, env):
		env.call(action="run_container", image="alpine", volumes="data:/d", environment="TOKEN=hunter2")
		call, approval = _rows(env)
		assert "hunter2" not in json.dumps(call.tool_args) and "hunter2" not in str(approval.code_ref)
		assert "hunter2" in next(iter(env.frappe.cache_store.values()))

	@pytest.mark.parametrize("flag", ["_approved", "approved", "is_approved", "approval"])
	def test_model_cannot_bypass_with_an_argument(self, env, flag):
		res = env.call(action="remove_container", container="c1", confirm_destructive=True, **{flag: True})
		assert res["status"] == "Pending Approval" and env.calls == []

	def test_invalid_argv_is_refused_before_any_approval_is_created(self, env):
		res = env.call(action="remove_container", container="--force", confirm_destructive=True)
		assert res["success"] is False and env.frappe.created == []

	def test_policy_refusal_beats_approval(self, env):
		res = env.call(action="run_container", image="alpine", volumes="/var/run/docker.sock:/s")
		assert res["success"] is False and env.frappe.created == []

	def test_no_agent_context_cannot_park(self, env):
		res = dx.handle_action(action="remove_container", container="c1", confirm_destructive=True)
		assert res["success"] is False and env.frappe.created == []


class TestApprovedExecution:
	def _park(self, env, **kw):
		kw = {"action": "remove_container", "container": "c1", "confirm_destructive": True, **kw}
		res = env.call(**kw)
		call, approval = _rows(env)
		approval.name = res["approval"]
		env.frappe.docs[("Agent Tool Call", call.name)] = call
		return res, call, approval

	def test_executes_only_after_approval_as_the_requester(self, env):
		env.run_inline = True
		_res, call, approval = self._park(env)
		assert env.calls == [] and env.jobs == []
		payload = da.load_pending_execution(approval)
		env.frappe.session.user = "approver@example.com"
		da.enqueue_approved_execution(approval, payload)
		assert env.calls == [["docker", "rm", "-f", "c1"]]
		assert call.status == "Completed" and call.tool_result["success"] is True
		assert payload["acting_user"] == "agent.user@example.com"
		assert env.frappe.cache_store == {}  # hold cleared

	def test_failed_run_is_recorded(self, env, monkeypatch):
		env.run_inline = True
		_res, call, approval = self._park(env)
		def _fail(cmd, **kw):
			raise subprocess.CalledProcessError(1, cmd, output="", stderr="no such container")

		monkeypatch.setattr(dx.subprocess, "run", _fail)
		da.enqueue_approved_execution(approval, da.load_pending_execution(approval))
		assert call.status == "Failed" and "no such container" in call.error_message

	def test_approved_run_still_applies_the_isolation_policy(self, env):
		env.run_inline = True
		_res, call, approval = self._park(env, action="run_container", image="alpine", volumes="data:/d",
			container=None, confirm_destructive=False)
		payload = da.load_pending_execution(approval)
		payload["kwargs"]["volumes"] = "/var/run/docker.sock:/s"
		da.enqueue_approved_execution(approval, payload)
		assert env.calls == [] and call.status == "Failed"

	def test_tampered_hold_fails_integrity(self, env):
		_res, _call, approval = self._park(env)
		key = next(iter(env.frappe.cache_store))
		held = json.loads(env.frappe.cache_store[key])
		held["kwargs"]["container"] = "other"
		env.frappe.cache_store[key] = json.dumps(held)
		with pytest.raises(frappe.ValidationError, match="integrity"):
			da.load_pending_execution(approval)

	def test_missing_hold_raises_expired(self, env):
		_res, _call, approval = self._park(env)
		env.frappe.cache_store.clear()
		with pytest.raises(da.PendingExecutionExpired):
			da.load_pending_execution(approval)

	def test_hold_without_requester_is_refused(self, env):
		_res, _call, approval = self._park(env)
		key = next(iter(env.frappe.cache_store))
		held = json.loads(env.frappe.cache_store[key])
		held["acting_user"] = ""
		env.frappe.cache_store[key] = json.dumps(held)
		with pytest.raises(frappe.ValidationError, match="acting user"):
			da.load_pending_execution(approval)

	def test_context_does_not_leak_after_a_job(self, env):
		env.run_inline = True
		_res, _call, approval = self._park(env)
		da.enqueue_approved_execution(approval, da.load_pending_execution(approval))
		assert da.is_approved() is False


class TestApprovalDoctypeWiring:
	def test_kind_resolves_to_the_docker_module_and_capability(self):
		assert aea._execution_module("docker_exec") is da
		assert aea._approval_capability(types.SimpleNamespace(execution_kind="docker_exec")) == "execution.approve"

	def test_doctype_lists_the_kind(self):
		import json as _json
		import pathlib

		path = pathlib.Path(aea.__file__).with_suffix(".json")
		field = next(f for f in _json.loads(path.read_text())["fields"] if f["fieldname"] == "execution_kind")
		assert "docker_exec" in field["options"].split("\n")

	def test_requester_cannot_approve_their_own_docker_action(self, monkeypatch):
		fake = FakeFrappe()
		fake.db = types.SimpleNamespace(get_single_value=lambda *a: 0)
		fake.get_roles = lambda user: []
		monkeypatch.setattr(aea, "frappe", fake)
		monkeypatch.setattr(aea, "_has_approval_capability", lambda doc, user: True)
		doc = _Doc(requested_by="agent.user@example.com", execution_kind="docker_exec", approver_role=None, approver_users=[])
		assert aea._can_decide(doc, "agent.user@example.com") is False
		assert aea._can_decide(doc, "approver@example.com") is True
