"""SSH policy: connection gating, network policy, approval requester / self-approval, timeout clamp."""

import types

import frappe
import pytest

from huf.ai.tools import ssh_execution as ssh

from ._fakes import FakeFrappe, agent_doc, conn_doc


def _policy(*rules):
	return types.SimpleNamespace(rules=[types.SimpleNamespace(**{"protocol": "", "port_range": "", **r}) for r in rules])


@pytest.fixture
def env(monkeypatch):
	"""Patched ssh_execution namespace; returns the FakeFrappe holding docs and created rows."""
	fake = FakeFrappe(docs={("SSH Connection", "conn-1"): conn_doc()})
	fake.conf["huf_ssh_allow_unrestricted_network"] = 1  # the opt-out; fail-closed tests clear it
	monkeypatch.setattr(ssh, "frappe", fake)
	monkeypatch.setattr(ssh, "has_capability", lambda user, cap: True)
	monkeypatch.setattr(ssh, "now_datetime", lambda: 0)
	monkeypatch.setattr(ssh, "add_to_date", lambda *a, **k: 1)
	monkeypatch.setattr(ssh, "_trace_fields", lambda: {})
	fake.enqueued = []
	monkeypatch.setattr(ssh, "enqueue_job", lambda *a, **k: fake.enqueued.append((a, k)))
	import huf.ai.runtime.isolation as iso

	monkeypatch.setattr(iso, "assert_tier", lambda *a, **k: {})
	return fake


class TestConnectionGating:
	def test_happy_path_returns_connection(self, env):
		_agent, doc = ssh._validate_agent_connection_for_user(agent_doc(), "conn-1", "u")
		assert doc.name == "conn-1"

	def test_missing_capability(self, env, monkeypatch):
		monkeypatch.setattr(ssh, "has_capability", lambda u, c: False)
		with pytest.raises(frappe.PermissionError):
			ssh._validate_agent_connection_for_user(agent_doc(), "conn-1", "u")

	def test_agent_without_allow_ssh(self, env):
		with pytest.raises(frappe.ValidationError, match="not enabled"):
			ssh._validate_agent_connection_for_user(agent_doc(allow_ssh=0), "conn-1", "u")

	@pytest.mark.parametrize("name", ["", None])
	def test_blank_connection_name(self, env, name):
		with pytest.raises(frappe.ValidationError, match="connection is required"):
			ssh._validate_agent_connection_for_user(agent_doc(), name, "u")

	def test_connection_not_allowlisted(self, env):
		with pytest.raises(frappe.PermissionError, match="allowlisted"):
			ssh._validate_agent_connection_for_user(agent_doc(allowed=("other",)), "conn-1", "u")

	def test_missing_connection_doc(self, env):
		with pytest.raises(frappe.DoesNotExistError):
			ssh._validate_agent_connection_for_user(agent_doc(allowed=("ghost",)), "ghost", "u")

	def test_disabled_connection(self, env):
		env.docs[("SSH Connection", "conn-1")] = conn_doc(enabled=0)
		with pytest.raises(frappe.ValidationError, match="disabled"):
			ssh._validate_agent_connection_for_user(agent_doc(), "conn-1", "u")

	@pytest.mark.parametrize("fp", ["", "  ", None])
	def test_unenrolled_host_key(self, env, fp):
		env.docs[("SSH Connection", "conn-1")] = conn_doc(host_key_fingerprint=fp)
		with pytest.raises(frappe.ValidationError, match="no enrolled host key"):
			ssh._validate_agent_connection_for_user(agent_doc(), "conn-1", "u")

	def test_empty_command_rejected(self, env):
		for cmd in ("", "   ", None, 5):
			with pytest.raises(frappe.ValidationError):
				ssh.run_ssh_command("conn-1", cmd, agent_doc())


class TestNetworkPolicy:
	@pytest.mark.parametrize("policy", [None, ""])
	def test_no_policy_fails_closed_by_default(self, env, policy):
		env.conf.clear()
		assert "no network policy" in ssh._authorize_ssh_target("203.0.113.9", 2222, policy)

	@pytest.mark.parametrize("flag", [0, None, ""])
	def test_falsy_opt_out_stays_closed(self, env, flag):
		env.conf["huf_ssh_allow_unrestricted_network"] = flag
		assert "no network policy" in ssh._authorize_ssh_target("h", 22, None)

	def test_opt_out_flag_allows_any_target(self, env):
		assert ssh._authorize_ssh_target("203.0.113.9", 2222, None) is None

	def test_opt_out_does_not_loosen_a_named_policy(self, env):
		env.conf["huf_ssh_allow_unrestricted_network"] = 1
		env.docs[("Network Access Policy", "p")] = _policy({"host_or_cidr": "elsewhere"})
		assert "not allowed" in ssh._authorize_ssh_target("h", 22, "p")

	def test_run_without_policy_denied_before_any_row_is_created(self, env):
		env.conf.clear()
		with pytest.raises(frappe.PermissionError, match="no network policy"):
			ssh.run_ssh_command("conn-1", "id", agent_doc())
		assert env.created == []

	def test_missing_policy_doc_denies(self, env):
		assert "not found" in ssh._authorize_ssh_target("h", 22, "ghost")

	def test_host_and_port_rules(self, env):
		env.docs[("Network Access Policy", "p")] = _policy(
			{"host_or_cidr": "10.0.0.0/24", "port_range": "22,2200-2299"},
			{"host_or_cidr": "bastion.example.com", "port_range": ""},
		)
		assert ssh._authorize_ssh_target("10.0.0.5", 22, "p") is None
		assert ssh._authorize_ssh_target("10.0.0.5", 2250, "p") is None
		assert ssh._authorize_ssh_target("BASTION.example.com", 9, "p") is None
		assert "not allowed" in ssh._authorize_ssh_target("10.0.1.5", 22, "p")
		assert "not allowed" in ssh._authorize_ssh_target("10.0.0.5", 80, "p")
		assert "not allowed" in ssh._authorize_ssh_target("evil.example.com", 22, "p")

	def test_hostname_rule_does_not_match_ip_and_cidr_not_hostname(self, env):
		env.docs[("Network Access Policy", "p")] = _policy({"host_or_cidr": "10.0.0.0/8"})
		assert "not allowed" in ssh._authorize_ssh_target("internal.example.com", 22, "p")

	def test_protocol_filter(self, env):
		pol = _policy({"host_or_cidr": "h"})
		pol.rules[0].protocol = "https"
		env.docs[("Network Access Policy", "p")] = pol
		assert "not allowed" in ssh._authorize_ssh_target("h", 22, "p")
		pol.rules[0].protocol = "SSH"
		assert ssh._authorize_ssh_target("h", 22, "p") is None

	def test_bad_port_range_fails_closed(self, env):
		env.docs[("Network Access Policy", "p")] = _policy({"host_or_cidr": "h", "port_range": "abc"})
		assert "not allowed" in ssh._authorize_ssh_target("h", 22, "p")

	def test_run_denied_by_policy_before_any_row_is_created(self, env):
		env.docs[("Network Access Policy", "p")] = _policy({"host_or_cidr": "elsewhere"})
		profile = types.SimpleNamespace(disabled=0, approval_mode="Auto", isolation_tier="Trusted", network_policy="p")
		env.docs[("Execution Profile", "prof")] = profile
		with pytest.raises(frappe.PermissionError, match="not allowed"):
			ssh.run_ssh_command("conn-1", "id", agent_doc(profile="prof"))
		assert env.created == []

	def test_disabled_profile_means_no_policy(self, env):
		profile = types.SimpleNamespace(disabled=1, approval_mode="Never Allow", network_policy="p")
		env.docs[("Execution Profile", "prof")] = profile
		assert ssh._profile_for_ssh(agent_doc(profile="prof")) is None


class TestApproval:
	def test_default_mode_parks_command_for_approval(self, env):
		res = ssh.run_ssh_command("conn-1", "rm -rf /tmp/x", agent_doc())
		assert res["status"] == "Pending Approval" and env.enqueued == []
		call, approval = env.created
		assert "rm -rf" not in call.tool_args and call.code_ref == ssh._sha256("rm -rf /tmp/x")
		assert approval.status == "Pending" and approval.requested_capability == "ssh.run"
		held = next(iter(env.cache_store.values()))
		assert "rm -rf /tmp/x" in held  # parked in cache only, never on the DB rows

	def test_never_allow_throws_and_marks_call_failed(self, env):
		env.docs[("Execution Profile", "prof")] = types.SimpleNamespace(disabled=0, approval_mode="Never Allow")
		with pytest.raises(frappe.PermissionError):
			ssh.run_ssh_command("conn-1", "id", agent_doc(profile="prof"))
		assert env.created[0].status == "Failed" and env.enqueued == []

	def test_approval_row_records_requester(self, env):
		ssh.run_ssh_command("conn-1", "id", agent_doc())
		approval = env.created[1]
		assert getattr(approval, "requested_by", None) == "agent.user@example.com"

	def test_timeout_is_clamped(self, env):
		ssh.run_ssh_command("conn-1", "id", agent_doc(), timeout_seconds=10**7)
		snap = env.created[0].execution_profile_snapshot
		assert snap["limits"]["execution_timeout_seconds"] <= 3600

	def test_default_timeout_used_when_none(self, env):
		ssh.run_ssh_command("conn-1", "id", agent_doc())
		snap = env.created[0].execution_profile_snapshot
		assert snap["limits"]["execution_timeout_seconds"] == ssh.DEFAULT_EXECUTION_TIMEOUT_S


class TestSelfApprovalGuard:
	@pytest.fixture
	def decide(self, monkeypatch):
		from huf.huf.doctype.agent_execution_approval import agent_execution_approval as mod

		state = {"allow": False, "cap": True}
		monkeypatch.setattr(mod, "_self_approval_permitted", lambda: state["allow"])
		monkeypatch.setattr(mod, "_has_approval_capability", lambda doc, user: state["cap"])
		monkeypatch.setattr(mod.frappe, "get_roles", lambda user: [], raising=False)
		return mod._can_decide, state

	def _doc(self, requested_by):
		return types.SimpleNamespace(requested_by=requested_by, approver_role=None, approver_users=[])

	def test_requester_cannot_approve_own_request(self, decide):
		can, _ = decide
		assert can(self._doc("a@x.com"), "a@x.com") is False

	def test_escape_hatch_allows_self_approval(self, decide):
		can, state = decide
		state["allow"] = True
		assert can(self._doc("a@x.com"), "a@x.com") is True

	def test_other_approver_with_capability_allowed(self, decide):
		can, _ = decide
		assert can(self._doc("a@x.com"), "b@x.com") is True

	def test_no_capability_no_role_denied(self, decide):
		can, state = decide
		state["cap"] = False
		assert can(self._doc("a@x.com"), "b@x.com") is False

	def test_empty_requested_by_skips_guard_documented_root_of_r1_4(self, decide):
		can, _ = decide
		assert can(self._doc(None), "a@x.com") is True
