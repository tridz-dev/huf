"""Code-exec broker: capability grants, doctype scoping, read-only rows, user permissions, egress policy."""

import types

import pytest

from huf.ai.tools.execution import broker as br

from ._fakes import FakeFrappe

USER = "acting@example.com"


def _perm(cap, doctype=None, ro=0):
	return {"capability": cap, "reference_doctype": doctype, "is_read_only": ro}


def _rule(host, port="", proto=""):
	return types.SimpleNamespace(host_or_cidr=host, port_range=port, protocol=proto)


@pytest.fixture
def env(monkeypatch):
	fake = FakeFrappe(user="worker@example.com")
	fake.listed = []
	fake.get_list = lambda doctype, **kw: fake.listed.append((doctype, kw)) or [{"name": "a"}]
	monkeypatch.setattr(br, "frappe", fake)
	fake.http = []
	monkeypatch.setattr(br, "_run_http_request", lambda *a, **k: fake.http.append((a, k)) or {"status": 200})
	monkeypatch.setattr(br, "get_report_result", lambda *a, **k: {"rows": []})

	def handler(permissions, policy=None, user=USER):
		return br._make_broker_handler({"permissions": permissions, "network_policy": policy}, user)

	fake.handler = handler
	return fake


class _Resp302:
	"""Scripted response: a redirect when ``location`` is given, else a plain ``status``."""

	def __init__(self, location, status=302):
		self.status_code = status
		self.headers = {"Location": location} if location else {}

	def iter_content(self, chunk_size=0):
		return iter([b"ok"])

	def close(self):
		pass


def _doc(**vals):
	d = types.SimpleNamespace(**vals)
	d.as_dict = lambda: dict(vals)
	d.insert = lambda: setattr(d, "name", "NEW-1")
	d.save = lambda: None
	d.update = lambda values: vals.update(values) or d.__dict__.update(values)
	return d


class TestAuthorization:
	def test_no_acting_user_denied(self, env):
		ok, msg = env.handler([_perm("doc.read")], user=None)("doc.read", {"doctype": "ToDo", "name": "x"})
		assert ok is False and "no acting user" in msg

	@pytest.mark.parametrize("cap", [None, "", 5, "doc.delete", "shell.run"])
	def test_unknown_or_malformed_capability(self, env, cap):
		ok, msg = env.handler([_perm("doc.read")])(cap, {})
		assert ok is False and ("unknown capability" in msg or "malformed" in msg)

	def test_capability_not_in_snapshot(self, env):
		ok, msg = env.handler([_perm("doc.read")])("doc.create", {"doctype": "ToDo", "values": {}})
		assert ok is False and "not granted by profile" in msg

	def test_doctype_scoped_row_does_not_cover_other_doctype(self, env):
		h = env.handler([_perm("doc.read", "ToDo")])
		ok, msg = h("doc.read", {"doctype": "User", "name": "x"})
		assert ok is False and "not granted for doctype" in msg

	@pytest.mark.parametrize("doctype", [None, "", 7, ["ToDo"]])
	def test_doctype_must_be_non_empty_string(self, env, doctype):
		ok, msg = env.handler([_perm("doc.get_list")])("doc.get_list", {"doctype": doctype})
		assert ok is False and "requires a 'doctype' string" in msg

	def test_read_only_row_blocks_write(self, env):
		h = env.handler([_perm("doc.create", "ToDo", ro=1)])
		ok, msg = h("doc.create", {"doctype": "ToDo", "values": {}})
		assert ok is False and "read-only" in msg

	def test_unrelated_writable_row_cannot_rescue_read_only_scoped_row(self, env):
		h = env.handler([_perm("doc.update", "ToDo", ro=1), _perm("doc.update", "Note", ro=0)])
		ok, _ = h("doc.update", {"doctype": "ToDo", "name": "x", "values": {}})
		assert ok is False

	@pytest.mark.parametrize("doctype", ["User", "Server Script", "Has Role", "Agent Settings", "OAuth Client"])
	def test_denylisted_doctype_write_blocked(self, env, doctype):
		ok, msg = env.handler([_perm("doc.create")])("doc.create", {"doctype": doctype, "values": {}})
		assert ok is False and "not permitted" in msg

	def test_user_without_ptype_permission_denied(self, env):
		env.denied_doctypes.add("ToDo")
		ok, msg = env.handler([_perm("doc.read")])("doc.read", {"doctype": "ToDo", "name": "x"})
		assert ok is False and "lacks read permission" in msg
		assert env.permission_calls[-1][3] == USER

	@pytest.mark.parametrize("cap,ptype", [("doc.get_list", "read"), ("doc.create", "create"), ("doc.update", "write")])
	def test_ptype_mapping(self, env, cap, ptype):
		env.docs[("ToDo", "x")] = _doc(name="x")
		env.handler([_perm(cap)])(cap, {"doctype": "ToDo", "name": "x", "values": {}})
		assert env.permission_calls[0][1] == ptype

	def test_doc_read_enforces_record_level_permission(self, env):
		env.docs[("ToDo", "company-b")] = _doc(name="company-b", secret="b-data")
		env.denied_docs.add("company-b")
		ok, res = env.handler([_perm("doc.read")])("doc.read", {"doctype": "ToDo", "name": "company-b"})
		assert ok is False, res

	def test_report_run_requires_report_name_and_scoped_doctype(self, env):
		h = env.handler([_perm("report.run", "Sales Invoice")])
		assert "requires a 'report_name'" in h("report.run", {})[1]
		env.docs[("Report", "R")] = types.SimpleNamespace(ref_doctype="Employee")
		assert "not granted for doctype 'Employee'" in h("report.run", {"report_name": "R"})[1]


class TestDispatch:
	def test_handler_never_raises_and_restores_user(self, env):
		ok, msg = env.handler([_perm("doc.read")])("doc.read", {"doctype": "ToDo", "name": "missing"})
		assert ok is False and "DoesNotExistError" in msg and env.errors
		assert env.session.user == "worker@example.com"
		assert env.user_log == [USER, "worker@example.com"]

	def test_denied_calls_not_counted_and_do_not_impersonate(self, env):
		h = env.handler([_perm("doc.read")])
		h("doc.create", {"doctype": "ToDo", "values": {}})
		assert h.call_counts == {} and env.user_log == []

	def test_authorized_calls_counted(self, env):
		env.docs[("ToDo", "x")] = _doc(name="x", title="t")
		h = env.handler([_perm("doc.read")])
		ok, res = h("doc.read", {"doctype": "ToDo", "name": "x", "fields": ["title"]})
		assert ok and res == {"title": "t"} and h.call_counts == {"doc.read": 1}

	def test_create_cannot_override_authorized_doctype(self, env):
		h = env.handler([_perm("doc.create", "ToDo")])
		h("doc.create", {"doctype": "ToDo", "values": {"doctype": "User", "email": "x"}})
		assert env.created[-1].doctype == "ToDo"

	def test_update_cannot_retarget_name_or_doctype(self, env):
		doc = _doc(name="x", doctype="ToDo", title="a")
		env.docs[("ToDo", "x")] = doc
		h = env.handler([_perm("doc.update", "ToDo")])
		ok, _ = h("doc.update", {"doctype": "ToDo", "name": "x", "values": {"name": "other", "doctype": "User", "title": "b"}})
		assert ok and doc.name == "x" and doc.doctype == "ToDo" and doc.title == "b"

	@pytest.mark.parametrize("limit,expected", [(10**6, 500), (None, 20), ("7", 7)])
	def test_get_list_limit_capped(self, env, limit, expected):
		params = {"doctype": "ToDo"} | ({} if limit is None else {"limit": limit})
		ok, _ = env.handler([_perm("doc.get_list")])("doc.get_list", params)
		assert ok and env.listed[-1][1]["limit_page_length"] == expected

	@pytest.mark.parametrize("bad", [True, "many", [1], {"a": 1}])
	def test_get_list_bad_limit_rejected(self, env, bad):
		ok, msg = env.handler([_perm("doc.get_list")])("doc.get_list", {"doctype": "ToDo", "limit": bad})
		assert ok is False and "limit" in msg

	@pytest.mark.parametrize("params", [{"values": "x"}, {"values": None}, {}])
	def test_create_values_must_be_dict(self, env, params):
		ok, msg = env.handler([_perm("doc.create")])("doc.create", {"doctype": "ToDo", **params})
		assert ok is False and "values" in msg

	def test_non_serializable_result_stringified(self, env):
		import datetime

		env.docs[("ToDo", "x")] = _doc(name="x", due=datetime.datetime(2026, 1, 1))
		ok, res = env.handler([_perm("doc.read")])("doc.read", {"doctype": "ToDo", "name": "x"})
		assert ok and res["due"] == "2026-01-01 00:00:00"

	@pytest.mark.parametrize("recipients", [[], "", [""], [1], None])
	def test_email_recipients_validated(self, env, recipients):
		ok, msg = env.handler([_perm("email.send")])("email.send", {"recipients": recipients, "subject": "s", "message": "m"})
		assert ok is False and "recipients" in msg


class TestEgress:
	def _http(self, env, url, rules, policy="pol"):
		env.docs[("Network Access Policy", "pol")] = types.SimpleNamespace(rules=rules)
		return env.handler([_perm("http.request")], policy=policy)("http.request", {"method": "get", "url": url})

	def test_no_policy_denies_all(self, env):
		ok, msg = env.handler([_perm("http.request")], policy=None)("http.request", {"method": "GET", "url": "https://a.com"})
		assert ok is False and "no network policy" in msg and env.http == []

	def test_missing_policy_doc_denies(self, env):
		ok, msg = env.handler([_perm("http.request")], policy="ghost")("http.request", {"method": "GET", "url": "https://a.com"})
		assert ok is False and "not found" in msg

	@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://a.com/x", "gopher://a.com", "//a.com", "a.com", "http://", "https://a.com:99999/"])
	def test_scheme_and_shape_denied(self, env, url):
		ok, _ = self._http(env, url, [_rule("a.com")])
		assert ok is False and env.http == []

	def test_matching_rule_allows_and_normalizes_method(self, env):
		ok, res = self._http(env, "https://API.example.com/x", [_rule("api.example.com", "443", "https")])
		assert ok and res == {"status": 200} and env.http[0][0][0] == "GET"

	@pytest.mark.parametrize("url", [
		"https://api.example.com:8443/x", "http://api.example.com/x", "https://evil.com/x",
		"https://api.example.com.evil.com/", "https://sub.api.example.com/",
	])
	def test_non_matching_target_denied(self, env, url):
		ok, msg = self._http(env, url, [_rule("api.example.com", "443", "https")])
		assert ok is False and "not allowed by network policy" in msg and env.http == []

	def test_cidr_rule_matches_ip_literal_not_hostname(self, env):
		assert self._http(env, "http://10.1.2.3/x", [_rule("10.0.0.0/8")])[0] is True
		assert self._http(env, "http://intranet.example.com/x", [_rule("10.0.0.0/8")])[0] is False
		assert self._http(env, "http://11.1.2.3/x", [_rule("10.0.0.0/8")])[0] is False

	def test_userinfo_trick_uses_real_host(self, env):
		ok, _ = self._http(env, "https://api.example.com@evil.com/x", [_rule("api.example.com")])
		assert ok is False

	def test_port_range_matcher(self):
		assert br._rule_port_matches("80, 8000-8100", 8050) and not br._rule_port_matches("80", 81)
		assert br._rule_port_matches("", 1) and not br._rule_port_matches("x-y", 1)

	def _redirecting(self, env, monkeypatch, hops):
		"""Run the real HTTP helper (so the redirect loop is exercised) over a scripted redirect chain."""
		from huf.ai import http_handler as hh

		sent = []

		chain = iter(hops)
		monkeypatch.setattr(br, "_run_http_request", hh._run_http_request)
		monkeypatch.setattr(hh, "frappe", types.SimpleNamespace(session=types.SimpleNamespace(user="u"), log_error=lambda **k: None))
		monkeypatch.setattr(hh, "has_capability", lambda *a: True)
		monkeypatch.setattr(hh, "resolve_public_ips", lambda url: (["93.184.216.34"], None))
		monkeypatch.setattr(hh, "_send", lambda method, url, ips, **kw: sent.append(url) or next(chain))
		env.docs[("Network Access Policy", "pol")] = types.SimpleNamespace(rules=[_rule("allowed.example.com")])
		ok, res = env.handler([_perm("http.request")], policy="pol")("http.request", {"method": "GET", "url": "https://allowed.example.com/redir"})
		return ok, res, sent

	def test_redirect_to_host_outside_policy_is_blocked_per_hop(self, env, monkeypatch):
		ok, res, sent = self._redirecting(env, monkeypatch, [_Resp302("https://other.example.org/x"), _Resp302(None, 200)])
		assert ok is True and res["success"] is False
		assert "Redirect blocked" in res["error"] and "not allowed by network policy" in res["error"]
		assert sent == ["https://allowed.example.com/redir"]  # the off-policy hop was never requested

	def test_redirect_within_policy_is_followed(self, env, monkeypatch):
		ok, res, sent = self._redirecting(env, monkeypatch, [_Resp302("/next"), _Resp302(None, 200)])
		assert ok is True and res["success"] is True
		assert sent == ["https://allowed.example.com/redir", "https://allowed.example.com/next"]
