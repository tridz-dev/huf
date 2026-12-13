"""Tenancy hook on the remote binding paths (T7.C). frappe is stubbed; no site, no network."""

import types

import pytest

from huf.ai.remote_site import binding


class _Row(types.SimpleNamespace):
	def get(self, key, default=None):
		return getattr(self, key, default)


class _Agent:
	def __init__(self, bindings=(), servers=(), tenant=None):
		self.remote_bindings = list(bindings)
		self.agent_mcp_server = list(servers)
		self.tenant = tenant

	def get(self, key):
		return getattr(self, key, None)

	def set(self, key, value):
		setattr(self, key, value)

	def append(self, key, value):
		getattr(self, key).append(_Row(**value))


class Thrown(Exception):
	pass


CREDS = {
	"C-T1": {"site": "s1", "tier": "data", "escalation_capable": 0, "revoked": 0, "tenant": "t1"},
	"C-T2": {"site": "s2", "tier": "data", "escalation_capable": 0, "revoked": 0, "tenant": "t2"},
}
SERVERS = {"s1:t1": "C-T1", "s2:t2": "C-T2", "plain": None}


@pytest.fixture
def stub(monkeypatch):
	"""Replace frappe and the document reads; restore the module-level hook after each test."""

	def throw(message, title=None):
		raise Thrown(message)

	monkeypatch.setattr(
		binding, "frappe", types.SimpleNamespace(throw=throw, _=lambda s: s, get_roles=lambda: ["System Manager"])
	)
	monkeypatch.setattr(binding, "_previous_bindings", lambda doc: {})
	monkeypatch.setattr(binding, "_", lambda s: s)
	monkeypatch.setattr(binding, "_cred_info", lambda name: CREDS.get(name))
	monkeypatch.setattr(binding, "_site_disabled", lambda name: False)
	monkeypatch.setattr(binding, "managed_credential_of", lambda name: SERVERS.get(name))
	monkeypatch.setattr(binding, "ensure_derived_server", lambda cred: {"C-T1": "s1:t1", "C-T2": "s2:t2"}[cred])
	monkeypatch.setattr(binding, "tenant_scope_hook", None)
	return monkeypatch


def _cross_tenant_hook(calls=None):
	def hook(agent_tenant, cred):
		if calls is not None:
			calls.append((agent_tenant, cred))
		return None if cred.get("tenant") == agent_tenant else f"Credential belongs to tenant {cred.get('tenant')}."

	return hook


def _agent(tenant="t1", credentials=("C-T1", "C-T2")):
	return _Agent(
		bindings=[_Row(credential=c, enabled=1) for c in credentials],
		tenant=tenant,
	)


def test_no_hook_is_unchanged(stub):
	"""Without a hook, a credential from another tenant binds exactly as before."""
	assert binding.resolve_tenant_scope() is None
	agent = _agent(credentials=("C-T1",))
	binding.validate_agent_bindings(agent)
	assert [r.mcp_server for r in agent.agent_mcp_server] == ["s1:t1"]

	agent = _agent(tenant="t1", credentials=("C-T2",))
	binding.validate_agent_bindings(agent)
	assert [r.mcp_server for r in agent.agent_mcp_server] == ["s2:t2"]


def test_no_hook_passes_none_to_policy(stub, monkeypatch):
	seen = {}

	def check_agent_bindings(bindings, credentials, tenant_scope=None, agent_tenant=None):
		seen["scope"] = tenant_scope
		return []

	monkeypatch.setattr(binding.policy, "check_agent_bindings", check_agent_bindings)
	binding.validate_agent_bindings(_agent(credentials=("C-T1",)))
	assert seen["scope"] is None


def test_restrictive_hook_denies_cross_tenant_bind(stub):
	stub.setattr(binding, "tenant_scope_hook", _cross_tenant_hook())
	agent = _agent(tenant="t1", credentials=("C-T1", "C-T2"))
	with pytest.raises(Thrown, match="C-T2: Credential belongs to tenant t2."):
		binding.validate_agent_bindings(agent)


def test_restrictive_hook_allows_same_tenant_bind(stub):
	stub.setattr(binding, "tenant_scope_hook", _cross_tenant_hook())
	agent = _agent(tenant="t1", credentials=("C-T1",))
	binding.validate_agent_bindings(agent)
	assert [r.mcp_server for r in agent.agent_mcp_server] == ["s1:t1"]


def test_hook_receives_agent_tenant(stub):
	calls = []
	stub.setattr(binding, "tenant_scope_hook", _cross_tenant_hook(calls))
	binding.validate_agent_bindings(_agent(tenant="t1", credentials=("C-T1",)))
	assert calls and all(tenant == "t1" for tenant, _cred in calls)
	assert calls[0][1]["tenant"] == "t1"


def test_agent_without_tenant_field_passes_none(stub):
	calls = []
	stub.setattr(binding, "tenant_scope_hook", _cross_tenant_hook(calls))
	agent = _Agent(bindings=[_Row(credential="C-T1", enabled=1)])
	# No tenant attribute at all: the hook gets None and refuses every tenant-bound credential.
	with pytest.raises(Thrown):
		binding.validate_agent_bindings(agent)
	assert calls[0][0] is None


def test_runtime_server_access_uses_hook(stub):
	"""The run-time gate (server_allowed_for_agent) also applies the hook with the agent's tenant."""
	calls = []
	stub.setattr(binding, "tenant_scope_hook", _cross_tenant_hook(calls))
	agent = _agent(tenant="t1", credentials=("C-T2",))
	assert binding.server_allowed_for_agent(agent, "s2:t2") is False
	assert calls[0][0] == "t1"

	stub.setattr(binding, "tenant_scope_hook", None)
	assert binding.server_allowed_for_agent(agent, "s2:t2") is True


def test_plain_server_ignores_hook(stub):
	stub.setattr(binding, "tenant_scope_hook", _cross_tenant_hook())
	assert binding.server_allowed_for_agent(_agent(), "plain") is True
