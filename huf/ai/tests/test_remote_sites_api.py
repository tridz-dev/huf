"""Wizard API: permission, friendly errors, secrets, bind rule. frappe is stubbed; no site, no network."""

import types

import pytest

from huf.api import remote_sites as api


class Thrown(Exception):
	pass


class Denied(Exception):
	pass


class FakeDoc(dict):
	def __getattr__(self, k):
		return self.get(k)

	def update(self, v):
		super().update(v)

	def save(self):
		return self

	def insert(self):
		return self


@pytest.fixture
def fx(monkeypatch):
	state = types.SimpleNamespace(allowed=True, sites={}, creds={}, agent=None, saved=[], roles=["System Manager"], probe=None, applied=[])

	def only_for(roles):
		if not state.allowed:
			raise Denied()

	def throw(msg, exc=None, title=None):
		raise Thrown(msg)

	state.db_calls = []
	db = types.SimpleNamespace(
		savepoint=lambda name: state.db_calls.append(("savepoint", name)),
		rollback=lambda save_point=None: state.db_calls.append(("rollback", save_point)),
		exists=lambda dt, name=None: name in state.sites if dt == "Remote Site" else name in state.creds,
		get_value=lambda dt, flt, fields=None, as_dict=False: _get_value(state, dt, flt, fields, as_dict),
	)
	stub = types.SimpleNamespace(
		only_for=only_for,
		throw=throw,
		whitelist=lambda **k: (lambda f: f),
		db=db,
		DoesNotExistError=KeyError,
		PermissionError=PermissionError,
		has_permission=lambda dt, ptype, name: True,
		get_doc=lambda *a: _get_doc(state, *a),
		get_roles=lambda: state.roles,
	)
	monkeypatch.setattr(api, "frappe", stub)
	monkeypatch.setattr(api, "_", lambda s: s)
	monkeypatch.setattr(api, "_preflight", lambda site, key, secret: state.probe)
	monkeypatch.setattr(api.binding, "apply_probe", lambda doc, result: state.applied.append(result))
	monkeypatch.setattr(api.binding, "sync_derived_server_state", lambda doc: state.applied.append("sync"))
	stub.log_error = lambda **kw: None
	return state


def _get_value(state, dt, flt, fields, as_dict):
	if dt == "Remote Credential":
		if isinstance(flt, dict):
			return next((n for n, c in state.creds.items() if c["site"] == flt["site"] and c["label"] == flt["label"]), None)
		c = state.creds.get(flt)
		if c is None:
			return None
		if isinstance(fields, str):
			return c.get(fields)
		return types.SimpleNamespace(**c) if not as_dict else _AttrDict(c)
	if dt == "Remote Site":
		return next((_AttrDict(s) for s in state.sites.values() if s["site_url"] == flt.get("site_url")), None)


class _AttrDict(dict):
	__getattr__ = dict.get


def _get_doc(state, *a):
	if isinstance(a[0], dict):
		return FakeDoc(a[0])
	return FakeDoc(state.creds[a[1]]) if a[0] == "Remote Credential" else state.agent


def test_every_endpoint_needs_a_manager(fx):
	fx.allowed = False
	for fn, args in [
		(api.add_remote_site, ("https://a.example.com",)),
		(api.save_credential, ("s", "l", "k", "x")),
		(api.probe, ("c",)),
		(api.bind_agent, ("a", "c")),
		(api.list_remote_sites, ()),
	]:
		with pytest.raises(Denied):
			fn(*args)


@pytest.mark.parametrize(
	"code", ["bad_key", "no_mcp_access", "mcp_disabled", "unreachable", "roles_failed", "builder_blocked"]
)
def test_friendly_messages_are_plain(code):
	text = api.friendly_message(code)
	assert text and "401" not in text and "JSON" not in text and "Traceback" not in text
	assert api.friendly_message("zzz") == api.UNKNOWN_MESSAGE


def test_probe_error_maps_to_friendly_message():
	res = api.probe_result({"success": False, "error_code": "mcp_disabled", "error": "raw 404 <html>"})
	assert res["tier"] == "" and res["bindable"] is False and res["error_code"] == "mcp_disabled"
	assert "raw" not in res["friendly_message"] and "Enable MCP" in res["friendly_message"]


def test_probe_builder_is_blocked_with_reason():
	res = api.probe_result({"success": True, "tier": "builder", "escalation_capable": True, "reasons": ["has role System Manager"]})
	assert res["bindable"] is False and res["error_code"] == "builder_blocked"
	assert res["reasons"] == ["has role System Manager"]


@pytest.mark.parametrize("tier", ["read-only", "data", "designer"])
def test_probe_bindable_tiers(tier):
	res = api.probe_result({"success": True, "tier": tier, "escalation_capable": False, "reasons": []})
	assert res["bindable"] is True and res["error_code"] == "" and res["tier_label"]


def test_credential_status_never_exposes_secrets():
	row = {"name": "c", "site": "s", "label": "l", "tier": "data", "api_key": "K", "api_secret": "SECRET", "escalation_capable": 0}
	out = api._credential_status(row)
	assert "SECRET" not in str(out) and "api_secret" not in out and "api_key" not in out


def test_untested_and_revoked_are_not_bindable():
	assert api._credential_status({"tier": ""})["error_code"] == "not_tested"
	assert api._credential_status({"tier": "data", "revoked": 1})["error_code"] == "revoked"


def test_save_credential_rejects_blank_and_hides_secret(fx):
	fx.sites["s"] = {"site_url": "https://a.example.com"}
	with pytest.raises(Thrown):
		api.save_credential("s", "l", "k", "  ")
	fx.probe = ({"tier": "data", "escalation_capable": False, "reasons": []}, None)
	out = api.save_credential("s", "sales", "KEY", "SECRET")
	assert "SECRET" not in str(out) and out["stored"] == 1 and fx.applied


def test_add_remote_site_rejects_http_and_paths(fx):
	for bad in ("http://example.com", "https://example.com/app/home", "https://u:p@example.com"):
		with pytest.raises(Thrown):
			api.add_remote_site(bad)


def test_bind_refuses_builder_and_unknown_tool_mode(fx):
	fx.creds["c"] = {"site": "s", "tier": "builder", "escalation_capable": 1, "revoked": 0}
	with pytest.raises(Thrown):
		api.bind_agent("a", "c")
	with pytest.raises(Thrown):
		api.bind_agent("a", "c", tool_mode="admin")


def test_bind_defaults_read_only_with_approval_and_replaces_site_row(fx):
	fx.creds["c"] = {"site": "s", "tier": "data", "escalation_capable": 0, "revoked": 0}
	fx.creds["old"] = {"site": "s", "tier": "data", "escalation_capable": 0, "revoked": 0}

	class Agent(FakeDoc):
		def set(self, k, v):
			self[k] = v

		def append(self, k, v):
			self.setdefault(k, []).append(types.SimpleNamespace(**v))

		def get(self, k, d=None):
			return dict.get(self, k, d)

	fx.agent = Agent(remote_bindings=[types.SimpleNamespace(credential="old")])
	out = api.bind_agent("a", "c")
	rows = fx.agent["remote_bindings"]
	assert [r.credential for r in rows] == ["c"]
	assert rows[0].tool_mode == "read_only" and rows[0].require_write_approval == 1
	assert out["tool_mode"] == "read_only"


@pytest.mark.parametrize("code", ["builder_blocked", "bad_key", "mcp_disabled", "no_mcp_access"])
def test_unbindable_key_is_not_stored(fx, code):
	fx.sites["s"] = {"site_url": "https://a.example.com"}
	fx.probe = (None, {"error_code": code})
	inserted = []
	FakeDoc.insert = lambda self: inserted.append(self) or self
	out = api.save_credential("s", "sales", "KEY", "SECRET")
	assert out["stored"] == 0 and out["error_code"] == code and out["friendly_message"]
	assert not inserted and not fx.applied and "SECRET" not in str(out)


def test_failed_resave_leaves_existing_credential_alone(fx):
	fx.sites["s"] = {"site_url": "https://a.example.com"}
	fx.creds["c"] = {"site": "s", "label": "sales", "tier": "data"}
	fx.probe = (None, {"error_code": "bad_key"})
	saved = []
	FakeDoc.save = lambda self: saved.append(self) or self
	assert api.save_credential("s", "sales", "NEW", "NEW")["stored"] == 0
	assert not saved


def _agent_fx(fx):
	fx.creds["c"] = {"site": "s", "tier": "data", "escalation_capable": 0, "revoked": 0}

	class Agent(FakeDoc):
		def set(self, k, v):
			self[k] = v

		def append(self, k, v):
			self.setdefault(k, []).append(types.SimpleNamespace(**v))

		def get(self, k, d=None):
			return dict.get(self, k, d)

	fx.agent = Agent(remote_bindings=[])


def test_code_reports_need_ack(fx):
	_agent_fx(fx)
	with pytest.raises(Thrown):
		api.bind_agent("a", "c", allow_code_reports=1)
	api.bind_agent("a", "c", allow_code_reports=1, code_reports_ack=1)
	row = fx.agent["remote_bindings"][0]
	assert row.allow_code_reports == 1 and row.code_reports_ack == 1


def test_code_reports_refused_for_non_admin(fx):
	_agent_fx(fx)
	fx.roles = ["Agent User"]
	with pytest.raises(Thrown):
		api.bind_agent("a", "c", allow_code_reports=1, code_reports_ack=1)


def test_ack_dropped_when_code_reports_off(fx):
	_agent_fx(fx)
	api.bind_agent("a", "c", code_reports_ack=1)
	assert fx.agent["remote_bindings"][0].code_reports_ack == 0


def test_probe_result_carries_doctype_lists_capped():
	res = api.probe_result(
		{
			"success": True,
			"tier": "data",
			"escalation_capable": False,
			"readable_doctypes": [f"D{i}" for i in range(80)],
			"writable_doctypes": ["Customer"],
		}
	)
	assert len(res["readable_doctypes"]) == 50 and res["writable_doctypes"] == ["Customer"]
	assert api.probe_result({"success": True, "tier": "data"})["readable_doctypes"] == []


def test_ensure_tools_synced_only_when_server_has_no_tools(monkeypatch):
	"""RFS-098: a freshly derived server is synced once; a server that already has tools is left alone."""
	from huf.ai import mcp_client

	synced = []
	monkeypatch.setattr(mcp_client, "sync_mcp_server_tools", lambda name: synced.append(name) or {"success": True})
	counts = {"empty-srv": 0, "full-srv": 13}
	db = types.SimpleNamespace(
		get_value=lambda dt, name, field=None: {"c1": "empty-srv", "c2": "full-srv"}.get(name),
		count=lambda dt, flt: counts[flt["parent"]],
	)
	monkeypatch.setattr(api, "frappe", types.SimpleNamespace(db=db, log_error=lambda **k: None, get_traceback=lambda: ""))
	api._ensure_tools_synced("c1")
	api._ensure_tools_synced("c2")
	assert synced == ["empty-srv"]


def test_ensure_tools_synced_failure_is_surfaced(monkeypatch):
	"""RFS-105: a failed sync (exception or success False) must not leave a bound agent with zero tools silently."""
	from huf.ai import mcp_client

	logged, thrown = [], []

	def throw(msg, exc=None, title=None):
		thrown.append(msg)
		raise Thrown(msg)

	db = types.SimpleNamespace(get_value=lambda *a, **k: "srv", count=lambda *a, **k: 0)
	monkeypatch.setattr(
		api, "frappe",
		types.SimpleNamespace(db=db, log_error=lambda **k: logged.append(k), get_traceback=lambda: "tb", throw=throw),
	)
	monkeypatch.setattr(api, "_", lambda s: s)
	for behaviour in (RuntimeError("remote down"), {"success": False, "error": "x"}):
		def sync(name, b=behaviour):
			if isinstance(b, Exception):
				raise b
			return b

		monkeypatch.setattr(mcp_client, "sync_mcp_server_tools", sync)
		with pytest.raises(Thrown):
			api._ensure_tools_synced("c1")
	monkeypatch.setattr(mcp_client, "sync_mcp_server_tools", lambda name: {"success": True, "tool_count": 3})
	api._ensure_tools_synced("c1")
	assert len(thrown) == 2


def test_dns_error_has_its_own_plain_message():
	assert "cannot find" in api.friendly_message("dns_error").lower()
	assert api.friendly_message("dns_error") != api.friendly_message("ssrf_blocked")


def test_failed_probe_code_shown_instead_of_not_checked():
	row = {"name": "c", "site": "s", "label": "l", "tier": "", "probed_at": "2026-12-12 10:00:00.123456", "probe_reasons": "bad_key"}
	out = api._credential_status(row)
	assert out["error_code"] == "bad_key" and out["probed_at"] == "2026-12-12 10:00:00"
	assert api._credential_status({**row, "probed_at": None, "probe_reasons": ""})["error_code"] == "not_tested"


def test_save_credential_refuses_to_replace_a_live_label_without_replace(fx):
	fx.sites["s"] = {"site_url": "https://a.example.com"}
	fx.creds["c"] = {"site": "s", "label": "sales", "tier": "data", "revoked": 0}
	fx.probe = ({"tier": "data", "escalation_capable": False, "reasons": []}, None)
	saved = []
	FakeDoc.save = lambda self: saved.append(self) or self
	out = api.save_credential("s", "sales", "NEW", "NEW")
	assert out["stored"] == 0 and out["error_code"] == "label_exists" and out["friendly_message"]
	assert not saved and not fx.applied


def test_save_credential_replaces_with_explicit_replace_or_revoked(fx):
	fx.sites["s"] = {"site_url": "https://a.example.com"}
	fx.creds["c"] = {"site": "s", "label": "sales", "tier": "data", "revoked": 0}
	fx.probe = ({"tier": "data", "escalation_capable": False, "reasons": []}, None)
	assert api.save_credential("s", "sales", "NEW", "NEW", replace=1)["stored"] == 1
	fx.creds["c"]["revoked"] = 1
	assert api.save_credential("s", "sales", "NEW2", "NEW2")["stored"] == 1


def test_a_different_label_adds_a_second_key(fx):
	fx.sites["s"] = {"site_url": "https://a.example.com"}
	fx.creds["c"] = {"site": "s", "label": "sales", "tier": "data", "revoked": 0}
	fx.probe = ({"tier": "data", "escalation_capable": False, "reasons": []}, None)
	assert api.save_credential("s", "support", "K2", "S2")["stored"] == 1


def test_new_endpoints_need_the_right_permission(fx):
	fx.allowed = False
	for fn, args in [(api.recheck, ("c",)), (api.revoke_credential, ("c",)), (api.remove_remote_site, ("s",))]:
		with pytest.raises(Denied):
			fn(*args)


def test_tls_and_timeout_have_plain_messages():
	assert "certificate" in api.friendly_message("tls_error")
	assert "too long" in api.friendly_message("timeout")


def test_revoke_credential_unbinds_agents_then_revokes(fx, monkeypatch):
	fx.creds["c"] = {"site": "s", "tier": "data", "revoked": 0}
	monkeypatch.setattr(api, "_bindings_for", lambda credentials=None, agent=None: [{"agent": "a1", "credential": "c"}])
	removed = []
	monkeypatch.setattr(api, "_remove_bindings", lambda agent, cred, skip_validation=False: removed.append((agent, cred)) or 1)
	saved = []
	FakeDoc.save = lambda self: saved.append({"revoked": self.__dict__.get("revoked")}) or self
	out = api.revoke_credential("c")
	assert removed == [("a1", "c")] and out["unbound_agents"] == ["a1"]
	assert saved and saved[0]["revoked"] == 1


def test_revoke_sets_revoked_first_and_survives_a_failing_agent(fx, monkeypatch):
	fx.creds["c"] = {"site": "s", "tier": "data", "revoked": 0}
	monkeypatch.setattr(
		api, "_bindings_for", lambda credentials=None, agent=None: [{"agent": "bad", "credential": "c"}, {"agent": "ok", "credential": "c"}]
	)
	order = []

	def remove(agent, cred, skip_validation=False):
		order.append(("remove", agent, skip_validation))
		if agent == "bad":
			raise Thrown("other invalid binding")
		return 1

	monkeypatch.setattr(api, "_remove_bindings", remove)
	FakeDoc.save = lambda self: order.append(("revoked", self.__dict__.get("revoked"))) or self
	out = api.revoke_credential("c")
	assert order[0] == ("revoked", 1)
	assert out["unbound_agents"] == ["ok"] and out["unbind_failed"] == ["bad"] and out["revoked"] == 1
	assert ("remove", "ok", True) in order
	# the failing agent is rolled back to its own savepoint; the revoke (saved before any savepoint) is not
	assert fx.db_calls == [("savepoint", "revoke_unbind_0"), ("rollback", "revoke_unbind_0"), ("savepoint", "revoke_unbind_1")]


def test_unbind_agent_removes_only_that_credential(fx):
	class Row(types.SimpleNamespace):
		pass

	class Agent(FakeDoc):
		def set(self, k, v):
			self[k] = v

		def get(self, k, d=None):
			return dict.get(self, k, d)

	fx.agent = Agent(remote_bindings=[Row(credential="c"), Row(credential="other")])
	fx.agent.flags = types.SimpleNamespace()
	fx.sites["a"] = {}
	api.frappe.db.exists = lambda dt, name=None: True
	out = api.unbind_agent("a", "c")
	assert out["removed"] == 1 and [r.credential for r in fx.agent["remote_bindings"]] == ["other"]


def test_unbind_skips_agent_validation_so_another_invalid_binding_cannot_block_it(fx, monkeypatch):
	calls = []
	monkeypatch.setattr(api, "_remove_bindings", lambda agent, cred, skip_validation=False: calls.append(skip_validation) or 1)
	api.frappe.db.exists = lambda dt, name=None: True
	assert api.unbind_agent("a", "c")["removed"] == 1
	assert calls == [True]


def test_unbind_needs_write_on_the_agent(fx):
	api.frappe.db.exists = lambda dt, name=None: True
	api.frappe.has_permission = lambda dt, ptype, name: False
	with pytest.raises(Thrown):
		api.unbind_agent("a", "c")


def test_agent_card_needs_read_on_the_agent(fx):
	api.frappe.has_permission = lambda dt, ptype, name: False
	with pytest.raises(Thrown):
		api.get_agent_remote_sites("a")


def _wire_remove(fx, monkeypatch, creds):
	fx.sites["s"] = {"site_url": "https://s.example.com"}
	deleted = []
	rows = [{"name": n, "revoked": r} for n, r in creds]
	api.frappe.get_all = lambda dt, **kw: rows
	api.frappe.delete_doc = lambda dt, name, **kw: deleted.append((dt, name))
	return deleted


def test_remove_remote_site_refuses_while_a_key_is_live(fx, monkeypatch):
	deleted = _wire_remove(fx, monkeypatch, [("old", 1), ("live", 0)])
	with pytest.raises(Thrown, match="not revoked"):
		api.remove_remote_site("s")
	assert deleted == []


def test_remove_remote_site_deletes_revoked_keys_then_site(fx, monkeypatch):
	deleted = _wire_remove(fx, monkeypatch, [("a", 1), ("b", 1)])
	out = api.remove_remote_site("s")
	assert deleted == [("Remote Credential", "a"), ("Remote Credential", "b"), ("Remote Site", "s")]
	assert out == {"site": "s", "removed_credentials": 2}


def test_remove_remote_site_unknown_site(fx):
	with pytest.raises(Thrown, match="Site not found"):
		api.remove_remote_site("nope")


def test_remove_site_link_error_names_the_agents_still_bound(fx, monkeypatch):
	deleted = _wire_remove(fx, monkeypatch, [("a", 1)])

	class Linked(Exception):
		pass

	def boom(dt, name, **kw):
		raise Linked()

	api.frappe.LinkExistsError = Linked
	api.frappe.delete_doc = boom
	monkeypatch.setattr(api, "_bindings_for", lambda credentials=None, agent=None: [{"agent": "sales", "credential": "a"}])
	with pytest.raises(Thrown, match="sales"):
		api.remove_remote_site("s")
	assert deleted == []


def test_remove_site_writes_an_audit_comment_without_secrets(fx, monkeypatch):
	_wire_remove(fx, monkeypatch, [("a", 1)])
	api.frappe.LinkExistsError = type("L", (Exception,), {})
	api.frappe.session = types.SimpleNamespace(user="boss@x.com")
	api.frappe.utils = types.SimpleNamespace(now=lambda: "2026-12-12 10:00:00")
	inserted = []
	FakeDoc.insert = lambda self, **kw: inserted.append(dict(self)) or self
	api.remove_remote_site("s")
	assert len(inserted) == 1 and inserted[0]["doctype"] == "Comment"
	assert "s" in inserted[0]["content"] and "boss@x.com" in inserted[0]["content"]
