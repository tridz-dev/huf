"""Tier derivation, bind rule, approval flag and error mapping for remote sites. Pure python, no network."""

import ssl

import httpx
import pytest

from huf.ai.remote_site import policy
from huf.ai.remote_site.probe import ProbeError, probe_credential

R = {"read": True}
RW = {"read": True, "write": True, "create": True}


class FakeClient:
	def __init__(self, user="agent@example.com", roles=(), perms=None, fail_on=()):
		self._user, self._roles = user, list(roles)
		self._perms, self._fail = perms or {}, set(fail_on)
		self.writes_attempted = 0

	def whoami(self):
		return self._user

	def roles(self):
		return self._roles

	def permissions(self, doctype):
		if doctype in self._fail:
			raise RuntimeError("boom")
		return self._perms.get(doctype, R)


# -- tier derivation (T4.2 / T4.5) -------------------------------------------------------------------


def test_read_only_tier():
	out = probe_credential(FakeClient(roles=["Sales User"], perms={"Customer": R}))
	assert (out["tier"], out["escalation_capable"]) == ("read-only", False)


def test_data_tier():
	out = probe_credential(FakeClient(roles=["Sales User"], perms={"Customer": RW}), ["Customer"])
	assert out["tier"] == "data"


def test_designer_tier():
	out = probe_credential(FakeClient(perms={"Report": RW, "Dashboard": RW}))
	assert (out["tier"], out["escalation_capable"]) == ("designer", False)


@pytest.mark.parametrize("doctype", [d for d in policy.DESIGNER_EXCLUSIONS if d != "User"])
def test_write_on_any_exclusion_is_builder(doctype):
	out = probe_credential(FakeClient(perms={"Report": RW, doctype: {"write": True}}))
	assert (out["tier"], out["escalation_capable"]) == ("builder", True)


@pytest.mark.parametrize("role", ["System Manager", "Administrator"])
def test_escalation_role_is_builder(role):
	assert probe_credential(FakeClient(roles=[role]))["tier"] == "builder"


def test_failed_permission_lookup_fails_closed_to_builder():
	out = probe_credential(FakeClient(perms={"Customer": RW}, fail_on={"Server Script"}))
	assert out["tier"] == "builder"
	assert any("Server Script" in r for r in out["reasons"])


def test_guest_or_failed_whoami_stays_unclassified():
	with pytest.raises(ProbeError):
		probe_credential(FakeClient(user="Guest"))
	assert policy.derive_tier(None)[0] == ""


def test_probe_never_writes():
	client = FakeClient(perms={"Customer": RW})
	probe_credential(client)
	assert client.writes_attempted == 0
	assert not hasattr(client, "create_document")


# -- bind rule (T4.3) --------------------------------------------------------------------------------


@pytest.mark.parametrize("tier", ["read-only", "data", "designer"])
def test_bindable_tiers(tier):
	assert policy.check_bindable(tier, False) is None


def test_bind_rule_rejects_builder_escalation_unclassified_revoked():
	assert policy.check_bindable("builder", True)
	assert policy.check_bindable("builder", False)
	assert policy.check_bindable("data", True)  # escalation flag wins over a stale tier
	assert policy.check_bindable("", False)
	assert policy.check_bindable("data", False, revoked=True)
	assert policy.check_bindable("nonsense", False)


# -- approval flag (T4.3) ----------------------------------------------------------------------------


def test_reads_do_not_need_approval():
	assert not policy.requires_approval("list_documents", True)
	assert not policy.requires_approval("get_document")


@pytest.mark.parametrize("tool", ["create_document", "update_document", "delete_document", "mystery_tool"])
def test_writes_and_unknown_tools_need_approval(tool):
	assert policy.requires_approval(tool, None)


def test_call_method_is_always_gated_even_if_binding_lowers_gate_or_hint_says_read_only():
	for tool in policy.CALL_METHOD_TOOLS:
		assert policy.requires_approval(tool, True, binding_requires_write_approval=False)


def test_binding_can_lower_gate_for_plain_writes_only():
	assert not policy.requires_approval("update_document", False, binding_requires_write_approval=False)


def test_read_only_mode_hides_writes():
	names = ["list_documents", "create_document", "call_method", "get_document"]
	assert policy.filter_tools_for_binding(names, "read_only") == ["list_documents", "get_document"]
	assert policy.filter_tools_for_binding(names, "read_write") == names


def test_allowed_doctypes():
	assert policy.doctype_allowed("Customer", "")
	assert policy.doctype_allowed("Customer", "Customer, Sales Invoice")
	assert not policy.doctype_allowed("User", "Customer\nSales Invoice")


# -- visible errors (RFS-050 / 053) ------------------------------------------------------------------


def test_permission_denial_is_mapped_visibly():
	out = policy.map_remote_error("Insufficient Permission for Customer")
	assert out["success"] is False and out["error_code"] == "remote_permission_denied"
	assert policy.map_remote_error("ok") is None


def test_silent_noop_detected():
	assert policy.detect_silent_noop({"roles": ["X"], "city": "A"}, {"roles": [], "city": "A"}) == ["roles"]
	assert policy.detect_silent_noop({"city": "A"}, {"city": "A"}) == []


# -- two agents, one site, different credentials (T4.5) ----------------------------------------------


def test_two_agents_one_site_get_different_outcomes():
	sales = probe_credential(FakeClient("sales@x", ["Sales User"], {"Customer": RW}), ["Customer"])
	acct = probe_credential(FakeClient("acct@x", ["Accounts User"], {"Customer": R, "Sales Invoice": RW}), ["Customer", "Sales Invoice"])
	assert sales["remote_user"] != acct["remote_user"]
	assert sales["tier"] == "data" and acct["tier"] == "data"
	# same tool, same site: the allowlist is per binding, so the same DocType is allowed for one agent only
	assert policy.doctype_allowed("Customer", "Customer")
	assert not policy.doctype_allowed("Customer", "Sales Invoice")


@pytest.mark.parametrize(
	"url,ok",
	[
		("https://Example.com/", True),
		("https://example.com:8443", True),
		("http://example.com", False),
		("https://user:pw@example.com", False),
		("https://example.com/app", False),
		("https://example.com:22", False),
		("", False),
	],
)
def test_site_url_normalisation(url, ok):
	root, error = policy.normalise_site_url(url)
	assert (error is None) == ok
	if ok:
		assert root.startswith("https://") and not root.endswith("/")


# -- permissions parsing: unknown is not denied (G4 must-fix 1) ---------------------------------------


def _schema_client(results):
	from huf.ai.remote_site.probe import RemoteProbeClient

	return RemoteProbeClient(lambda path: {}, lambda name, args: results(args["doctype"]))


def test_missing_permissions_is_unknown_not_denied():
	client = _schema_client(lambda dt: {"fields": []})
	assert client.permissions("DocType") is None


def test_text_block_wrapped_permissions_are_parsed():
	import json

	block = {"content": [{"type": "text", "text": json.dumps({"permissions": {"read": True, "write": 1}})}]}
	assert _schema_client(lambda dt: block).permissions("DocType") == {"read": True, "write": 1}


def test_unparseable_text_block_is_unknown():
	block = {"content": [{"type": "text", "text": "not json"}]}
	assert _schema_client(lambda dt: block).permissions("DocType") is None


def test_explicit_denial_is_empty_dict():
	assert _schema_client(lambda dt: {"error": "Insufficient Permission for DocType"}).permissions("X") == {}


def test_unknown_permissions_fail_closed_to_builder():
	out = probe_credential(_UnknownPermsClient())
	assert out["tier"] == "builder" and out["escalation_capable"] is True
	assert any("unknown" in r for r in out["reasons"])


def test_explicit_denial_does_not_escalate():
	class Denied(_UnknownPermsClient):
		def permissions(self, doctype):
			return {}

	assert probe_credential(Denied())["tier"] == "read-only"


class _UnknownPermsClient:
	def whoami(self):
		return "agent@example.com"

	def roles(self):
		return ["Sales User"]

	def permissions(self, doctype):
		return None


# -- T5.2: RFS-065/066/067/069 ----------------------------------------------------------------------


def test_self_edit_of_user_is_not_escalation():
	out = probe_credential(FakeClient(perms={"User": {"read": True, "write": True, "create": False}, "Customer": RW}))
	assert (out["tier"], out["escalation_capable"]) == ("data", False)


@pytest.mark.parametrize("ptype", ["create", "delete"])
def test_creating_or_deleting_users_is_builder(ptype):
	assert probe_credential(FakeClient(perms={"User": {ptype: True}}))["tier"] == "builder"


def test_unknown_user_permission_still_fails_closed():
	assert probe_credential(FakeClient(fail_on={"User"}))["tier"] == "builder"


def test_tier_split_designer_data_readonly():
	assert probe_credential(FakeClient(perms={"Report": RW}))["tier"] == "designer"
	assert probe_credential(FakeClient(perms={"Dashboard": RW}))["tier"] == "designer"
	# private workspaces are writable by every desk user
	assert probe_credential(FakeClient(perms={"Workspace": RW, "Customer": RW}))["tier"] == "data"
	assert probe_credential(FakeClient(perms={"Web Page": RW}))["tier"] == "designer"
	assert probe_credential(FakeClient(perms={"Customer": RW}))["tier"] == "data"
	# self-service doctypes every desk user may write do not make a designer or data credential
	assert probe_credential(FakeClient(perms={"Dashboard Chart": RW, "Number Card": RW}))["tier"] == "read-only"
	assert probe_credential(FakeClient(perms={"Customer": R}))["tier"] == "read-only"


def _client(results, rest=None):
	from huf.ai.remote_site.probe import RemoteProbeClient

	return RemoteProbeClient(rest or (lambda path: {"message": "u@x"}), lambda name, args: results)


def test_mcp_access_denied_raises_no_mcp_access():
	err = {"error": "Users with role X do not allow MCP access", "success": False}
	with pytest.raises(ProbeError) as exc:
		_client(err).permissions("User")
	assert exc.value.code == "no_mcp_access"


def test_mcp_disabled_html_404_raises_mcp_disabled():
	err = {"error": "Client error '404 NOT FOUND' for url ... <!DOCTYPE html>", "success": False}
	with pytest.raises(ProbeError) as exc:
		_client(err).permissions("User")
	assert exc.value.code == "mcp_disabled"


def test_probe_propagates_mcp_disabled():
	class Off(FakeClient):
		def permissions(self, doctype):
			raise ProbeError("mcp_disabled", "off")

	with pytest.raises(ProbeError) as exc:
		probe_credential(Off())
	assert exc.value.code == "mcp_disabled"


def test_roles_come_from_user_record_and_error_body_fails():
	body = {"message": {"roles": [{"role": "Sales User"}, {"role": "System Manager"}]}}
	seen = []

	def rest(path):
		seen.append(path)
		return {"message": "u@x"} if "get_logged_user" in path else body

	client = _client({}, rest)
	assert client.roles() == ["Sales User", "System Manager"]
	assert "frappe.client.get?doctype=User&name=u%40x" in seen[-1]
	with pytest.raises(ProbeError) as exc:
		_client({}, lambda p: {"message": "u@x"} if "logged" in p else {"exc_type": "ValidationError", "exception": "x"}).roles()
	assert exc.value.code == "roles_failed"


def test_unreachable_error_has_no_transport_text():
	class Boom(FakeClient):
		def whoami(self):
			raise RuntimeError("_HTTPPool(host='127.0.0.1', port=1)")

	with pytest.raises(ProbeError) as exc:
		probe_credential(Boom())
	assert exc.value.code == "unreachable" and "127.0.0.1" not in str(exc.value)


def test_probe_lists_readable_and_writable_names_only_and_capped():
	extra = [f"Biz{i:03d}" for i in range(80)]
	out = probe_credential(FakeClient(roles=["Sales User"], perms={"Customer": RW, "Item": R}), ["Customer", "Item", *extra])
	assert "Customer" in out["writable_doctypes"] and "Item" not in out["writable_doctypes"]
	assert len(out["readable_doctypes"]) == 50
	assert out["readable_doctypes"] == sorted(out["readable_doctypes"])
	assert all(isinstance(n, str) for n in out["readable_doctypes"])


def _boom_client(exc):
	class Boom(FakeClient):
		def whoami(self):
			raise exc

	return Boom()


def _chained(outer, inner):
	outer.__cause__ = inner
	return outer


@pytest.mark.parametrize(
	"exc,code",
	[
		(_chained(httpx.ConnectError("https://u:pw@h.internal:8443 failed"), ssl.SSLCertVerificationError("bad cert pw")), "tls_error"),
		(ssl.SSLError("handshake failure"), "tls_error"),
		(httpx.ConnectTimeout("https://u:pw@h.internal timed out"), "timeout"),
		(httpx.ReadTimeout("slow"), "timeout"),
		(httpx.ConnectError("refused"), "unreachable"),
	],
)
def test_transport_errors_get_distinct_codes_without_leaks(exc, code):
	with pytest.raises(ProbeError) as e:
		probe_credential(_boom_client(exc))
	assert e.value.code == code
	assert "pw" not in str(e.value) and "internal" not in str(e.value)


def test_mcp_failure_text_maps_tls_and_timeout():
	from huf.ai.remote_site.probe import _classify_mcp_failure

	assert _classify_mcp_failure("[SSL: CERTIFICATE_VERIFY_FAILED]")[0] == "tls_error"
	assert _classify_mcp_failure("Read timed out")[0] == "timeout"
