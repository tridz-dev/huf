"""Adapter registry, v16 delegation, tenant hook and two sites on one agent. Mocked; no site, no network."""

import types

import pytest

from huf.ai.remote_site import adapters, binding, policy


class Thrown(Exception):
	pass


def test_registry_lookup_and_default():
	assert adapters.get_adapter("frappe_v16_mcp").name == "frappe_v16_mcp"
	assert adapters.get_adapter(None) is adapters.get_adapter("frappe_v16_mcp")
	assert "frappe_v16_mcp" in adapters.adapter_names()


def test_unknown_adapter_refused():
	with pytest.raises(adapters.UnknownAdapter):
		adapters.get_adapter("frappe_v15_rest")


def test_v16_delegates_to_policy_and_prevalidate():
	a = adapters.get_adapter()
	assert a.is_write_tool("create_document") == policy.is_write_tool("create_document")
	assert a.map_error("nope") == policy.map_remote_error("nope")
	assert a.run_report_tool_def() == policy.run_report_tool_def()
	assert a.schema_tool()[1]("ToDo") == {"doctype": "ToDo"}
	assert a.count_tool()[1]("ToDo", "X") == {"doctype": "ToDo", "filters": {"name": "X"}}
	assert a.remote_version({"remote_version": "16.1"}) == "16.1" and a.remote_version({}) is None
	fake = types.SimpleNamespace(site_url="https://a.example.com")
	cred = types.SimpleNamespace(get_password=lambda f: f)
	cfg = a.server_config(fake, cred)
	assert cfg["server_url"] == policy.mcp_url("https://a.example.com")
	assert cfg["auth_header_value"] == "token api_key:api_secret"


def test_probe_delegates():
	class Client:
		def whoami(self):
			return "Guest"

		def roles(self):
			return []

	with pytest.raises(Exception) as exc:
		adapters.get_adapter().probe(Client())
	assert getattr(exc.value, "code", "") == "whoami_failed"


def test_ensure_derived_server_unknown_adapter_fails_closed(monkeypatch):
	site = {"adapter": "bogus", "site_name": "s", "site_url": "https://a.example.com", "enabled": 1}
	cred = types.SimpleNamespace(
		tier="data", escalation_capable=0, revoked=0, site="s", label="l", name="C", mcp_server=None,
		get_password=lambda f: f,
	)

	def throw(message, title=None):
		raise Thrown(message)

	class Site(types.SimpleNamespace):
		def get(self, k):
			return getattr(self, k, None)

	stub = types.SimpleNamespace(throw=throw, get_doc=lambda *a, **k: Site(**site))
	monkeypatch.setattr(binding, "frappe", stub)
	monkeypatch.setattr(binding, "_", lambda s: s)
	with pytest.raises(Thrown):
		binding.ensure_derived_server(cred)


def test_two_sites_on_one_agent_have_separate_servers():
	creds = {
		"C-A": {"site": "a", "tier": "data", "escalation_capable": 0, "revoked": 0},
		"C-B": {"site": "b", "tier": "read-only", "escalation_capable": 0, "revoked": 0},
	}
	rows = [{"credential": "C-A", "enabled": 1}, {"credential": "C-B", "enabled": 1}]
	assert policy.check_agent_bindings(rows, creds) == []
	adapter = adapters.get_adapter()
	urls = {
		adapter.server_config(types.SimpleNamespace(site_url=u), types.SimpleNamespace(get_password=lambda f: f))["server_url"]
		for u in ("https://a.example.com", "https://b.example.com")
	}
	assert len(urls) == 2
	# access is per credential: each derived server is allowed only through its own binding
	assert policy.check_server_access("C-A", {"C-A", "C-B"}, creds["C-A"]) is None
	assert policy.check_server_access("C-B", {"C-A"}, creds["C-B"])


def test_tenant_hook_default_open_and_restrictive():
	creds = {"C-A": {"site": "a", "tier": "data", "escalation_capable": 0, "revoked": 0, "tenant": "t2"}}
	rows = [{"credential": "C-A", "enabled": 1}]
	assert policy.check_agent_bindings(rows, creds, agent_tenant="t1") == []

	def hook(agent_tenant, cred):
		return None if cred.get("tenant") == agent_tenant else "Different tenant."

	assert policy.check_agent_bindings(rows, creds, tenant_scope=hook, agent_tenant="t1")
	assert policy.check_agent_bindings(rows, creds, tenant_scope=hook, agent_tenant="t2") == []
	assert policy.check_server_access("C-A", {"C-A"}, creds["C-A"], tenant_scope=hook, agent_tenant="t1")
