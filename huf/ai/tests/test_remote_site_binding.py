"""Bind rule on every path to a managed MCP Server row (RFS-054). frappe is stubbed; no site, no network."""

import types

import pytest

from huf.ai.remote_site import binding, policy


class _Row(types.SimpleNamespace):
	def get(self, key, default=None):
		return getattr(self, key, default)


class _Agent:
	def __init__(self, bindings=(), servers=()):
		self.remote_bindings = list(bindings)
		self.agent_mcp_server = list(servers)

	def get(self, key):
		return getattr(self, key, None)

	def set(self, key, value):
		setattr(self, key, value)

	def append(self, key, value):
		getattr(self, key).append(_Row(**value))


class Thrown(Exception):
	pass


@pytest.fixture
def world(monkeypatch):
	"""Two credentials on one site (sales/builder), one derived server each, in a fake store."""
	creds = {
		"C-SALES": {"site": "erp", "tier": "data", "escalation_capable": 0, "revoked": 0},
		"C-ACCT": {"site": "erp", "tier": "read-only", "escalation_capable": 0, "revoked": 0},
		"C-ADMIN": {"site": "erp", "tier": "builder", "escalation_capable": 1, "revoked": 0},
		"C-NEW": {"site": "erp", "tier": "", "escalation_capable": 0, "revoked": 0},
	}
	servers = {"erp:sales": "C-SALES", "erp:acct": "C-ACCT", "erp:admin": "C-ADMIN", "plain": None}
	made = []

	def throw(message, title=None):
		raise Thrown(message)

	stub = types.SimpleNamespace(throw=throw, _=lambda s: s, session=types.SimpleNamespace(user="u@x"))
	monkeypatch.setattr(binding, "frappe", stub)
	monkeypatch.setattr(binding, "_", lambda s: s)
	monkeypatch.setattr(binding, "_cred_info", lambda name: creds.get(name))
	monkeypatch.setattr(binding, "managed_credential_of", lambda name: servers.get(name))

	def ensure(credential):
		assert not policy.check_bindable(
			creds[credential]["tier"], creds[credential]["escalation_capable"], creds[credential]["revoked"]
		), "a derived row must never be built for an unbindable credential"
		made.append(credential)
		return {"C-SALES": "erp:sales", "C-ACCT": "erp:acct"}[credential]

	monkeypatch.setattr(binding, "ensure_derived_server", ensure)
	return types.SimpleNamespace(creds=creds, made=made)


def _bind(credential, enabled=1, **kw):
	return _Row(credential=credential, enabled=enabled, tool_mode="read_only", require_write_approval=1, **kw)


@pytest.mark.parametrize("cred", ["C-ADMIN", "C-NEW"])
def test_validate_rejects_builder_and_unclassified(world, cred):
	with pytest.raises(Thrown):
		binding.validate_agent_bindings(_Agent([_bind(cred)]))
	assert world.made == []


def test_validate_rejects_manual_row_to_builder_server_without_binding(world):
	agent = _Agent(servers=[_Row(mcp_server="erp:admin", enabled=1)])
	with pytest.raises(Thrown):
		binding.validate_agent_bindings(agent)


def test_validate_rejects_manual_row_to_other_credentials_server(world):
	agent = _Agent([_bind("C-SALES")], servers=[_Row(mcp_server="erp:acct", enabled=1)])
	with pytest.raises(Thrown):
		binding.validate_agent_bindings(agent)


def test_validate_derives_rows_and_keeps_plain_servers(world):
	agent = _Agent([_bind("C-SALES")], servers=[_Row(mcp_server="plain", enabled=1)])
	binding.validate_agent_bindings(agent)
	names = [(r.mcp_server, r.managed_by_binding if hasattr(r, "managed_by_binding") else 0) for r in agent.agent_mcp_server]
	assert ("plain", 0) in names and ("erp:sales", 1) in names


def test_rebuild_drops_stale_derived_rows(world):
	stale = _Row(mcp_server="erp:acct", enabled=1, managed_by_binding=1)
	agent = _Agent([_bind("C-SALES")], servers=[stale])
	binding.validate_agent_bindings(agent)
	assert [r.mcp_server for r in agent.agent_mcp_server] == ["erp:sales"]


def test_runtime_filter_blocks_skill_injected_servers(world):
	agent = _Agent([_bind("C-SALES")])
	assert binding.filter_server_names(agent, ["plain", "erp:sales", "erp:acct", "erp:admin"]) == [
		"plain",
		"erp:sales",
	]


def test_runtime_blocks_server_whose_credential_became_builder(world):
	agent = _Agent([_bind("C-SALES")])
	world.creds["C-SALES"].update(tier="builder", escalation_capable=1)  # re-probe found escalation
	assert not binding.server_allowed_for_agent(agent, "erp:sales")


def test_two_agents_one_site_different_credentials(world):
	a = _Agent([_bind("C-SALES", allowed_doctypes="Customer")])
	b = _Agent([_bind("C-ACCT", allowed_doctypes="Sales Invoice")])
	assert binding.server_allowed_for_agent(a, "erp:sales") and not binding.server_allowed_for_agent(a, "erp:acct")
	assert binding.server_allowed_for_agent(b, "erp:acct") and not binding.server_allowed_for_agent(b, "erp:sales")
	assert binding.get_binding(a, "erp:sales").credential == "C-SALES"
	assert binding.get_binding(b, "erp:sales") is None


def test_one_credential_per_site(world):
	with pytest.raises(Thrown):
		binding.validate_agent_bindings(_Agent([_bind("C-SALES"), _bind("C-ACCT")]))


# -- MCP Server permission path ----------------------------------------------------------------------


def _perm(monkeypatch, world, roles, bound):
	import frappe  # noqa: F401  (stubbed below)

	stub = types.SimpleNamespace(
		session=types.SimpleNamespace(user="u@x"),
		get_roles=lambda user=None: roles,
		db=types.SimpleNamespace(exists=lambda *a, **k: bound),
	)
	monkeypatch.setattr(binding, "frappe", stub)


def test_permission_denied_for_builder_row_even_for_system_manager(monkeypatch, world):
	_perm(monkeypatch, world, ["System Manager"], True)
	doc = types.SimpleNamespace(managed_by_credential="C-ADMIN")
	assert binding.has_permission_mcp_server(doc, "read") is False


def test_permission_non_manager_needs_binding_and_is_read_only(monkeypatch, world):
	doc = types.SimpleNamespace(managed_by_credential="C-SALES")
	_perm(monkeypatch, world, ["Huf User"], False)
	assert binding.has_permission_mcp_server(doc, "read") is False
	_perm(monkeypatch, world, ["Huf User"], True)
	assert binding.has_permission_mcp_server(doc, "read") is None
	assert binding.has_permission_mcp_server(doc, "write") is False


def test_permission_ignores_plain_servers(monkeypatch, world):
	_perm(monkeypatch, world, ["Huf User"], False)
	assert binding.has_permission_mcp_server(types.SimpleNamespace(managed_by_credential=None), "read") is None


# -- T5.2 RFS-068/070: probe outcome recording and derived server state --------------------------------


def _state_stub(monkeypatch, server_enabled=0, site_enabled=1):
	calls = []

	def get_value(doctype, name, field=None, *a, **k):
		return {"Remote Credential": "SRV", "Remote Site": site_enabled}[doctype]

	stub = types.SimpleNamespace(
		db=types.SimpleNamespace(
			exists=lambda *a, **k: True,
			get_value=get_value,
			set_value=lambda dt, name, field, value=None, **k: calls.append((dt, field, value)),
		)
	)
	monkeypatch.setattr(binding, "frappe", stub)
	return calls


def _cred(tier, esc=0):
	return types.SimpleNamespace(name="C", mcp_server="SRV", site="S", tier=tier, escalation_capable=esc, revoked=0)


@pytest.mark.parametrize("tier,esc,expected", [("data", 0, 1), ("designer", 0, 1), ("builder", 1, 0), ("", 1, 0)])
def test_server_enabled_state_follows_bindability(monkeypatch, tier, esc, expected):
	calls = _state_stub(monkeypatch)
	binding.sync_derived_server_state(_cred(tier, esc))
	assert calls == [("MCP Server", "enabled", expected)]


def test_server_stays_disabled_when_site_disabled(monkeypatch):
	calls = _state_stub(monkeypatch, site_enabled=0)
	binding.sync_derived_server_state(_cred("data"))
	assert calls == [("MCP Server", "enabled", 0)]
