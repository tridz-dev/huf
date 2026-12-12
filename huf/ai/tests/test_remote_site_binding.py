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
	monkeypatch.setattr(binding, "_site_disabled", lambda name: False)
	monkeypatch.setattr(binding, "_previous_bindings", lambda doc: {})
	stub.get_roles = lambda: ["System Manager"]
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


def _perm(monkeypatch, world, roles, bound, readable=None):
	"""``bound``: truthy means the credential has an enabled binding on agent A1; ``readable``: agents the user can read."""
	readable = ["A1"] if readable is None else readable
	stub = types.SimpleNamespace(
		session=types.SimpleNamespace(user="u@x"),
		get_roles=lambda user=None: roles,
		get_all=lambda *a, **k: ["A1"] if bound else [],
		has_permission=lambda dt, ptype, doc, user=None: doc in readable,
		get_list=lambda *a, **k: list(readable),
		db=types.SimpleNamespace(escape=lambda v: f"'{v}'"),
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
	assert binding.has_permission_mcp_server(doc, "read") is True
	assert binding.has_permission_mcp_server(doc, "write") is False


def test_permission_requires_readable_bound_agent(monkeypatch, world):
	doc = types.SimpleNamespace(managed_by_credential="C-SALES")
	_perm(monkeypatch, world, ["Huf User"], True, readable=[])
	assert binding.has_permission_mcp_server(doc, "read") is False
	_perm(monkeypatch, world, ["Huf User"], True, readable=["A1"])
	assert binding.has_permission_mcp_server(doc, "read") is True


def test_query_conditions_scoped_to_readable_agents(monkeypatch, world):
	_perm(monkeypatch, world, ["Huf User"], True, readable=[])
	assert "tabAgent Remote Binding" not in binding.get_permission_query_conditions("u@x")
	_perm(monkeypatch, world, ["Huf User"], True, readable=["A1"])
	cond = binding.get_permission_query_conditions("u@x")
	assert "tabAgent Remote Binding" in cond and "'A1'" in cond
	_perm(monkeypatch, world, ["Huf Manager"], True)
	assert binding.get_permission_query_conditions("u@x") is None


def test_permission_ignores_plain_servers(monkeypatch, world):
	_perm(monkeypatch, world, ["Huf User"], False)
	assert binding.has_permission_mcp_server(types.SimpleNamespace(managed_by_credential=None), "read") is True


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
	rebuilt = []
	monkeypatch.setattr(binding, "ensure_derived_server", lambda c: rebuilt.append(c))
	binding.sync_derived_server_state(_cred(tier, esc))
	if expected:
		assert rebuilt and calls == []
	else:
		assert not rebuilt and calls == [("MCP Server", "enabled", 0)]


class _Store:
	"""Fake document store so the real ensure_derived_server runs against changing site and key."""

	def __init__(self):
		self.site = types.SimpleNamespace(site_name="erp", site_url="https://a.example", enabled=1)
		self.key = ("k1", "s1")
		self.server = {}


def _real_ensure_world(monkeypatch):
	store = _Store()

	class _Server(dict):
		name = "SRV"
		flags = types.SimpleNamespace()

		def update(self, values):
			dict.update(self, values)

		def save(self, **k):
			store.server.update(self)

	cred = types.SimpleNamespace(
		name="C", label="sales", mcp_server="SRV", site="S", tier="data", escalation_capable=0, revoked=0,
		get_password=lambda f: store.key[0 if f == "api_key" else 1],
	)

	def get_doc(doctype, name=None):
		return store.site if doctype == "Remote Site" else _Server(store.server)

	stub = types.SimpleNamespace(
		get_doc=get_doc,
		_=lambda s: s,
		db=types.SimpleNamespace(
			exists=lambda *a, **k: True,
			get_value=lambda *a, **k: "SRV",
			set_value=lambda *a, **k: None,
		),
	)
	monkeypatch.setattr(binding, "frappe", stub)
	monkeypatch.setattr(binding, "_", lambda s: s)
	return store, cred


def test_reprobe_refreshes_server_url(monkeypatch):
	store, cred = _real_ensure_world(monkeypatch)
	binding.sync_derived_server_state(cred)
	assert store.server["server_url"] == policy.mcp_url("https://a.example")
	store.site.site_url = "https://b.example"
	binding.sync_derived_server_state(cred)
	assert store.server["server_url"] == policy.mcp_url("https://b.example")


def test_reprobe_refreshes_auth_header(monkeypatch):
	store, cred = _real_ensure_world(monkeypatch)
	binding.sync_derived_server_state(cred)
	before = store.server["auth_header_value"]
	store.key = ("k2", "s2")
	binding.sync_derived_server_state(cred)
	assert store.server["auth_header_value"] != before
	assert store.server["auth_header_value"] == binding._auth_header(cred)


def test_server_stays_disabled_when_site_disabled(monkeypatch):
	store, cred = _real_ensure_world(monkeypatch)
	store.site.enabled = 0
	binding.sync_derived_server_state(cred)
	assert store.server["enabled"] == 0


# -- allowed_doctypes enforcement ---------------------------------------------------------------------

SCOPED = policy.DOCTYPE_SCOPED_TOOLS


def _call(monkeypatch, allowed, tool, args, tool_mode="read_write"):
	row = _Row(credential="C-SALES", enabled=1, tool_mode=tool_mode, require_write_approval=0, allowed_doctypes=allowed)
	monkeypatch.setattr(binding, "managed_credential_of", lambda n: "C-SALES")
	monkeypatch.setattr(binding, "server_allowed_for_agent", lambda a, n: True)
	return binding.check_call(_Agent([row]), "erp:sales", tool, tool in policy.READ_ONLY_TOOLS, False, args)


@pytest.mark.parametrize("tool", [t for t in SCOPED if t != "call_document_method"])
def test_allowed_doctype_passes(monkeypatch, tool):
	assert _call(monkeypatch, "Customer\nItem", tool, {"doctype": "customer"}) is None


@pytest.mark.parametrize("tool", [t for t in SCOPED if t != "call_document_method"])
def test_denied_doctype_refused(monkeypatch, tool):
	assert "allowed doctypes" in _call(monkeypatch, "Customer", tool, {"doctype": "User"})


def test_denied_doctype_refused_when_missing_arg(monkeypatch):
	assert "allowed doctypes" in _call(monkeypatch, "Customer", "get_document", {})


@pytest.mark.parametrize("allowed", ["", None, "  "])
def test_empty_allowlist_means_no_restriction(monkeypatch, allowed):
	assert _call(monkeypatch, allowed, "get_document", {"doctype": "User"}) is None


def test_non_document_tools_not_scoped(monkeypatch):
	assert _call(monkeypatch, "Customer", "search_doctypes", {"query": "User"}) is None


def test_desk_edit_enforces_code_report_rule(world, monkeypatch):
	from huf.huf.doctype.agent_remote_binding import agent_remote_binding as arb

	monkeypatch.setattr(arb.frappe, "get_roles", lambda: ["Huf User"], raising=False)
	agent = _Agent([_bind("C-SALES", allow_code_reports=1, code_reports_ack=1)])
	with pytest.raises(Exception):
		binding.validate_agent_bindings(agent)
	monkeypatch.setattr(arb.frappe, "get_roles", lambda: ["Huf Manager"], raising=False)
	with pytest.raises(Exception):
		binding.validate_agent_bindings(_Agent([_bind("C-SALES", allow_code_reports=1, code_reports_ack=0)]))
	binding.validate_agent_bindings(_Agent([_bind("C-SALES", allow_code_reports=1, code_reports_ack=1)]))


def test_permission_hook_never_returns_none(monkeypatch, world):
	"""Frappe treats a falsy hook result as a deny, so every allow path must be True (RFS-105)."""
	_perm(monkeypatch, world, ["System Manager"], True)
	assert binding.has_permission_mcp_server(types.SimpleNamespace(managed_by_credential="C-SALES"), "write") is True
	assert binding.has_permission_mcp_server(types.SimpleNamespace(managed_by_credential=None), "read") is True


def test_dns_failure_maps_to_dns_error_not_ssrf(monkeypatch):
	from huf.ai.outbound import ssrf
	from huf.ai.remote_site import probe

	monkeypatch.setattr(ssrf, "resolve_public_ips", lambda url: (None, "Cannot resolve hostname: nope.example"))
	monkeypatch.setattr(binding, "frappe", types.SimpleNamespace(
		get_doc=lambda *a, **k: types.SimpleNamespace(site_url="https://nope.example"),
	))
	cred = types.SimpleNamespace(site="s", get_password=lambda f=None, *a, **k: "x")
	client = binding._build_probe_client(cred)
	with pytest.raises(probe.ProbeError) as caught:
		client.whoami()
	assert caught.value.code == "dns_error"
	monkeypatch.setattr(ssrf, "resolve_public_ips", lambda url: (None, "Address 10.0.0.1 is not public"))
	client = binding._build_probe_client(cred)
	with pytest.raises(probe.ProbeError) as caught:
		client.whoami()
	assert caught.value.code == "ssrf_blocked"


# -- manager-only binding changes (RFS-119) --------------------------------------------------------------

_OLD = {"credential": "C-SALES", "enabled": 1, "tool_mode": "read_only", "require_write_approval": 1, "allowed_doctypes": ""}


def _stored(name="b1", **kw):
	return _Row(name=name, **{**_OLD, **kw})


@pytest.mark.parametrize(
	"change",
	[
		{"tool_mode": "read_write"},
		{"require_write_approval": 0},
		{"credential": "C-ACCT"},
	],
)
def test_non_manager_cannot_loosen_a_binding(world, change):
	assert binding.binding_loosening_error([_stored(**change)], {"b1": _OLD}, ["Agent User"])


@pytest.mark.parametrize(
	"old,new",
	[("ToDo", "ToDo, Note"), ("ToDo", ""), ("ToDo,Note", "Task"), ("ToDo", "Note\nTask")],
)
def test_non_manager_cannot_widen_allowed_doctypes(world, old, new):
	err = binding.binding_loosening_error(
		[_stored(allowed_doctypes=new)], {"b1": {**_OLD, "allowed_doctypes": old}}, ["Agent User"]
	)
	assert err and "widen" in str(err)
	assert binding.binding_loosening_error(
		[_stored(allowed_doctypes=new)], {"b1": {**_OLD, "allowed_doctypes": old}}, ["Huf Manager"]
	) is None


@pytest.mark.parametrize(
	"old,new",
	[
		("ToDo, Note", "ToDo"),  # narrowing
		("", "ToDo"),  # unrestricted -> restricted
		("ToDo,Note", "Note\r\nToDo"),  # order and line endings only
		("ToDo\nNote", " todo , NOTE ,ToDo"),  # whitespace, case, duplicates
		("", ""),
	],
)
def test_non_manager_may_narrow_or_reformat_allowed_doctypes(world, old, new):
	assert (
		binding.binding_loosening_error(
			[_stored(allowed_doctypes=new)], {"b1": {**_OLD, "allowed_doctypes": old}}, ["Agent User"]
		)
		is None
	)


def test_non_manager_cannot_add_or_reenable(world):
	assert binding.binding_loosening_error([_bind("C-SALES")], {}, ["Agent User"])
	assert binding.binding_loosening_error([_stored(enabled=1)], {"b1": {**_OLD, "enabled": 0}}, ["Agent User"])


def test_non_manager_may_tighten_or_keep_and_manager_may_loosen(world):
	old = {**_OLD, "tool_mode": "read_write", "require_write_approval": 0}
	assert binding.binding_loosening_error([_stored()], {"b1": old}, ["Agent User"]) is None
	assert binding.binding_loosening_error([_stored(enabled=0)], {"b1": _OLD}, ["Agent User"]) is None
	assert binding.binding_loosening_error([], {"b1": _OLD}, ["Agent User"]) is None
	assert binding.binding_loosening_error([_stored(tool_mode="read_write")], {"b1": _OLD}, ["Huf Manager"]) is None


def test_validate_refuses_loosening_for_non_manager(world, monkeypatch):
	binding.frappe.get_roles = lambda: ["Agent User"]
	binding.frappe.PermissionError = Thrown
	with pytest.raises(Thrown):
		binding.validate_agent_bindings(_Agent([_bind("C-SALES")]))


def test_managed_credential_refusal(world, monkeypatch):
	assert binding.managed_credential_refusal("C-SALES") is None
	assert binding.managed_credential_refusal("C-ADMIN")
	world.creds["C-SALES"]["revoked"] = 1
	assert binding.managed_credential_refusal("C-SALES")
	world.creds["C-SALES"]["revoked"] = 0
	monkeypatch.setattr(binding, "_site_disabled", lambda name: True)
	assert binding.managed_credential_refusal("C-SALES")


# -- the Agent save hook, as a non-manager (no mocked validator) -------------------------------------------


class _SavedRow(_Row):
	def is_new(self):
		return False


def _agent_save_hook(monkeypatch, row, old, roles):
	"""Run the real Agent controller hook (``_sync_remote_bindings``) that Document.save() calls on validate."""
	from huf.huf.doctype.agent.agent import Agent
	from huf.huf.doctype.agent_remote_binding import agent_remote_binding as arb

	monkeypatch.setattr(binding, "_previous_bindings", lambda doc: {"b1": old})
	binding.frappe.get_roles = lambda: roles
	binding.frappe.PermissionError = Thrown
	arb_db = types.SimpleNamespace(get_value=lambda *a, **k: {"allow_code_reports": 0})
	monkeypatch.setattr(arb, "frappe", types.SimpleNamespace(db=arb_db, get_roles=lambda: roles, throw=binding.frappe.throw, _=lambda s: s))
	monkeypatch.setattr(arb, "_", lambda s: s)
	monkeypatch.setattr(arb, "_record_flag_changes", lambda *a, **k: None)
	agent = _Agent([row])
	Agent._sync_remote_bindings(agent)
	return agent


def _saved(**kw):
	return _SavedRow(name="b1", **{**_OLD, **kw})


def test_agent_save_by_non_manager_may_narrow_but_not_widen(world, monkeypatch):
	old = {**_OLD, "allowed_doctypes": "ToDo\nNote"}
	_agent_save_hook(monkeypatch, _saved(allowed_doctypes="note, todo"), old, ["Agent User"])  # reformat only
	_agent_save_hook(monkeypatch, _saved(allowed_doctypes="ToDo"), old, ["Agent User"])  # narrowing
	with pytest.raises(Thrown):
		_agent_save_hook(monkeypatch, _saved(allowed_doctypes="ToDo,Task"), old, ["Agent User"])
	with pytest.raises(Thrown):
		_agent_save_hook(monkeypatch, _saved(tool_mode="read_write"), old, ["Agent User"])
	_agent_save_hook(monkeypatch, _saved(allowed_doctypes="ToDo,Task"), old, ["Huf Manager"])


def test_permission_agent_that_lists_the_server_can_read_it(monkeypatch, world):
	"""The agent page reads the row even when no enabled binding exists (RFS-133)."""
	doc = types.SimpleNamespace(name="localhost:Sales rep", managed_by_credential="C-SALES")
	stub = types.SimpleNamespace(
		session=types.SimpleNamespace(user="u@x"),
		get_roles=lambda user=None: ["Huf User"],
		get_all=lambda dt, *a, **k: ["A1"] if dt == "Agent MCP Server" else [],
		has_permission=lambda dt, ptype, d, user=None: d == "A1",
	)
	monkeypatch.setattr(binding, "frappe", stub)
	assert binding.has_permission_mcp_server(doc, "read") is True
	assert binding.has_permission_mcp_server(doc, "write") is False
