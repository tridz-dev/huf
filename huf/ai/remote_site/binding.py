"""Frappe-side glue for remote site credentials: probe, derived MCP Server rows and the bind rule (T4.1-T4.3).

The decisions live in ``policy`` (pure); this module reads and writes documents. Every path that can reach
a managed MCP Server row goes through ``policy.check_server_access``: the Agent validate hook, the
agent tool loader, skill-injected servers and the MCP Server permission hook (RFS-054).
"""

import frappe
from frappe import _
from frappe.utils import now_datetime

from huf.ai.remote_site import adapters, policy
from huf.ai.remote_site.probe import ProbeError, RemoteProbeClient, probe_credential

MANAGER_ROLES = ("System Manager", "Huf Manager")

# Optional tenancy hook: ``hook(agent_tenant, cred) -> error message | None``. None (the default) means no
# tenant restriction, which is correct while v1 assumes one site per tenant. See EXTENDING.md, "Tenancy hooks".
tenant_scope_hook = None


def resolve_tenant_scope():
	"""The tenant-scope hook to pass to ``policy``, or None for no restriction."""
	return tenant_scope_hook


def agent_tenant_of(agent_doc):
	"""The Agent's tenant, read from a ``tenant`` field when the doctype has one, else None."""
	return agent_doc.get("tenant") if agent_doc is not None else None


def _cred_info(name):
	row = frappe.db.get_value(
		"Remote Credential", name, ["site", "tier", "escalation_capable", "revoked"], as_dict=True
	)
	return dict(row) if row else None


def managed_credential_of(server_name):
	return frappe.db.get_value("MCP Server", server_name, "managed_by_credential") if server_name else None


def enabled_bound_credentials(agent_doc):
	return {
		row.credential for row in (agent_doc.get("remote_bindings") or []) if row.credential and row.enabled
	}


# -- derived MCP Server rows -------------------------------------------------------------------------


def ensure_derived_server(credential):
	"""Create or refresh the MCP Server row for a credential. Refuses unless the bind rule passes."""
	cred = credential if hasattr(credential, "get_password") else frappe.get_doc("Remote Credential", credential)
	problem = policy.check_bindable(cred.tier, cred.escalation_capable, cred.revoked)
	if problem:
		frappe.throw(_(problem), title=_("Credential cannot be used by agents"))

	site = frappe.get_doc("Remote Site", cred.site)
	try:
		config = adapters.get_adapter(getattr(site, "adapter", None)).server_config(site, cred)
	except adapters.UnknownAdapter as exc:
		frappe.throw(_(str(exc)), title=_("Credential cannot be used by agents"))
	values = {
		"server_name": f"{site.site_name}:{cred.label}",
		"enabled": 1 if site.enabled else 0,
		**config,
		"managed_by_credential": cred.name,
	}
	if cred.mcp_server and frappe.db.exists("MCP Server", cred.mcp_server):
		server = frappe.get_doc("MCP Server", cred.mcp_server)
		server.update(values)
		server.flags.from_binding = True
		server.save(ignore_permissions=True)
	else:
		server = frappe.get_doc({"doctype": "MCP Server", **values})
		server.flags.from_binding = True
		server.insert(ignore_permissions=True)
		frappe.db.set_value("Remote Credential", cred.name, "mcp_server", server.name, update_modified=False)
	return server.name


def retire_derived_server(credential, delete=False):
	"""Disable (or delete) the derived row, so a credential that stopped being bindable has no live row."""
	name = credential.mcp_server or frappe.db.get_value("Remote Credential", credential.name, "mcp_server")
	if not name or not frappe.db.exists("MCP Server", name):
		return
	if delete:
		frappe.delete_doc("MCP Server", name, ignore_permissions=True, force=True)
	else:
		frappe.db.set_value("MCP Server", name, "enabled", 0, update_modified=False)


# -- probe -------------------------------------------------------------------------------------------


def apply_probe(credential, result):
	"""Store a probe result (the only writer of ``tier``) and retire the derived row if it is no longer bindable."""
	credential.flags.from_probe = True
	credential.tier = result["tier"]
	credential.escalation_capable = 1 if result["escalation_capable"] else 0
	credential.remote_user = result["remote_user"]
	credential.remote_roles = "\n".join(result["remote_roles"])
	credential.probe_reasons = "\n".join(result["reasons"])
	credential.probed_at = now_datetime()
	credential.save(ignore_permissions=True)
	sync_derived_server_state(credential)
	_record_site_status(credential.site, "Connected", "")


def apply_probe_error(credential, code):
	"""A failed probe leaves the credential unclassified (never bindable), retires its row and marks the site Error."""
	credential.flags.from_probe = True
	credential.tier = ""
	credential.escalation_capable = 1
	credential.probe_reasons = code
	credential.probed_at = now_datetime()
	credential.save(ignore_permissions=True)
	sync_derived_server_state(credential)
	_record_site_status(credential.site, "Error", code)


def sync_derived_server_state(credential):
	"""The derived row follows bindability on every probe: refreshed when bindable, disabled otherwise (RFS-070)."""
	name = credential.mcp_server or frappe.db.get_value("Remote Credential", credential.name, "mcp_server")
	if not name or not frappe.db.exists("MCP Server", name):
		return
	# ``check_bindable`` returns a refusal message when the credential may NOT be bound, and None when it may.
	not_bindable = policy.check_bindable(credential.tier, credential.escalation_capable, credential.revoked)
	if not_bindable:
		# Not bindable (unprobed, builder-blocked, revoked, ...): keep the row but switch it off.
		frappe.db.set_value("MCP Server", name, "enabled", 0, update_modified=False)
		return
	# Bindable: rebuild the row so server_url, auth header and enabled follow the current site and key.
	ensure_derived_server(credential)


def _record_site_status(site, status, code):
	frappe.db.set_value("Remote Site", site, {"status": status, "last_error_code": code}, update_modified=False)


def _auth_header(credential):
	return f"token {credential.get_password('api_key')}:{credential.get_password('api_secret')}"


def _build_probe_client(credential):
	"""Probe client over the pinned transport. Uses an unsaved MCP Server doc, so no row exists before the tier is known."""
	import json

	from huf.ai.outbound.ssrf import _close_response, _send, effective_tls_verify, resolve_public_ips

	site = frappe.get_doc("Remote Site", credential.site)
	headers = {"Authorization": _auth_header(credential), "Accept": "application/json"}

	def rest_get(path):
		url = site.site_url + path
		ips, error = resolve_public_ips(url)
		if error:
			code = "dns_error" if error.startswith("Cannot resolve hostname") else "ssrf_blocked"
			raise ProbeError(code, error)
		response = _send(
			"GET", url, ips, trust_env=False, headers=headers, timeout=15, allow_redirects=False,
			verify=effective_tls_verify(site.tls_verify),
		)
		try:
			if response.status_code in (401, 403):
				raise ProbeError("bad_key", "The remote site rejected this key.")
			if response.status_code == 404 or "json" not in response.headers.get("content-type", ""):
				raise ProbeError("not_frappe", "This does not look like a Frappe site, or the address is wrong.")
			return json.loads(response.content)
		finally:
			_close_response(response)

	def call_tool(name, args):
		import asyncio

		from huf.ai.mcp_client import _execute_mcp_tool_via_sdk

		server = frappe.new_doc("MCP Server")
		server.update(
			{
				"name": f"probe:{credential.name}",
				"server_name": "probe",
				"transport_type": "http",
				"server_url": policy.mcp_url(site.site_url),
				"auth_type": "custom_header",
				"auth_header_name": "Authorization",
				"managed_by_credential": credential.name,
			}
		)
		header = _auth_header(credential)
		# Unsaved doc: the header cannot come from the Password store, so serve it from memory.
		server.get_password = lambda fieldname=None, *a, **k: header
		return asyncio.run(_execute_mcp_tool_via_sdk(server, name, args))

	return RemoteProbeClient(rest_get, call_tool)


def reject_if_bad_key(credential_name):
	"""After a failed live call: ask the remote who the key is. If it rejects the key, mark the credential and
	site as needing attention and return the plain bad_key text; otherwise None (the failure was something else)."""
	try:
		credential = frappe.get_doc("Remote Credential", credential_name)
		_build_probe_client(credential).whoami()
		return None
	except ProbeError as exc:
		if exc.code != "bad_key":
			return None
	except Exception:
		return None
	apply_probe_error(credential, "bad_key")
	frappe.db.commit()
	from huf.api.remote_sites import friendly_message

	return friendly_message("bad_key")


def bad_key_message_for(agent_doc, server_name):
	"""The plain bad_key text when this agent is bound to a managed server whose credential the remote rejected
	(Needs attention). The server stays unusable; this only keeps the message the same on every call in a run."""
	managed = managed_credential_of(server_name)
	if not managed or agent_doc is None or managed not in enabled_bound_credentials(agent_doc):
		return None
	probe = frappe.db.get_value("Remote Credential", managed, ["probe_reasons", "revoked"], as_dict=True)
	if not probe or probe.get("revoked") or probe.get("probe_reasons") != "bad_key":
		return None
	from huf.api.remote_sites import friendly_message

	return friendly_message("bad_key")


def run_probe_for(credential, extra_doctypes=()):
	"""Probe, store and return ``{tier, escalation_capable, reasons, remote_user}`` or a visible error."""
	try:
		site_adapter = frappe.db.get_value("Remote Site", credential.site, "adapter")
		adapter = adapters.get_adapter(site_adapter)
		result = adapter.probe(_build_probe_client(credential), extra_doctypes)
	except adapters.UnknownAdapter:
		apply_probe_error(credential, "unknown_adapter")
		return {"success": False, "error_code": "unknown_adapter", "error": "This site uses an unsupported adapter."}
	except ProbeError as exc:
		apply_probe_error(credential, exc.code)
		return {"success": False, "error_code": exc.code, "error": str(exc)}
	apply_probe(credential, result)
	version = adapter.remote_version(result)
	if version:
		frappe.db.set_value("Remote Site", credential.site, "remote_version", version, update_modified=False)
	return {"success": True, **result}


# -- agent binding -----------------------------------------------------------------------------------


_SAFETY_FIELDS = ("credential", "enabled", "tool_mode", "require_write_approval", "allowed_doctypes")


def _doctype_set(text):
	"""Normalized allowlist: split on lines and commas, strip, lower-case (matching is case-insensitive), dedupe."""
	return frozenset(d.strip().lower() for d in (text or "").replace("\n", ",").replace("\r", ",").split(",") if d.strip())


def _widens_doctypes(new, old) -> bool:
	"""True when the new allowlist permits more than the old one. An empty list means no Huf-side limit."""
	new_set, old_set = _doctype_set(new), _doctype_set(old)
	if not old_set:
		return False  # already unrestricted: nothing left to widen
	return not new_set or not new_set <= old_set


def binding_loosening_error(rows, previous, roles):
	"""Error text when a non-manager adds a binding or loosens a safety field; removing or tightening is allowed.

	``previous`` maps a stored row name to its old safety fields. Managers (System Manager / Huf Manager) may do all.
	"""
	if set(roles or ()) & set(MANAGER_ROLES):
		return None
	for row in rows:
		old = previous.get(row.get("name")) if row.get("name") else None
		if old is None:
			return _("Only a System Manager or Huf Manager can bind a remote site to an agent.")
		if row.get("credential") != old.get("credential"):
			return _("Only a System Manager or Huf Manager can change a bound key.")
		if int(row.get("enabled") or 0) and not int(old.get("enabled") or 0):
			return _("Only a System Manager or Huf Manager can turn a remote site binding on.")
		if row.get("tool_mode") == "read_write" and old.get("tool_mode") != "read_write":
			return _("Only a System Manager or Huf Manager can allow writes on a remote site.")
		if int(old.get("require_write_approval") or 0) and not int(row.get("require_write_approval") or 0):
			return _("Only a System Manager or Huf Manager can turn off write approval.")
		if _widens_doctypes(row.get("allowed_doctypes"), old.get("allowed_doctypes")):
			return _("Only a System Manager or Huf Manager can widen the allowed doctypes.")
	return None


def _previous_bindings(agent_doc):
	if not agent_doc.get("name") or agent_doc.is_new():
		return {}
	rows = frappe.get_all(
		"Agent Remote Binding",
		filters={"parent": agent_doc.name, "parenttype": "Agent"},
		fields=["name", *_SAFETY_FIELDS],
		limit_page_length=0,
	)
	return {r["name"]: r for r in rows}


def validate_agent_bindings(agent_doc):
	"""Agent validate hook: enforce the bind rule, derive Agent MCP Server rows, reject hand-added managed rows."""
	from huf.huf.doctype.agent_remote_binding.agent_remote_binding import validate_rows

	validate_rows(agent_doc)
	loosened = binding_loosening_error(
		list(agent_doc.get("remote_bindings") or []), _previous_bindings(agent_doc), frappe.get_roles()
	)
	if loosened:
		frappe.throw(loosened, frappe.PermissionError)
	bindings = list(agent_doc.get("remote_bindings") or [])
	creds = {r.credential: _cred_info(r.credential) for r in bindings if r.credential}
	errors = policy.check_agent_bindings(
		[{"credential": r.credential, "enabled": r.enabled} for r in bindings],
		{k: v for k, v in creds.items() if v},
		tenant_scope=resolve_tenant_scope(),
		agent_tenant=agent_tenant_of(agent_doc),
	)
	# Manually added Agent MCP Server rows pointing at a managed server must match an enabled, bindable binding.
	bound = enabled_bound_credentials(agent_doc)
	for row in agent_doc.get("agent_mcp_server") or []:
		if row.get("managed_by_binding"):
			continue
		managed = managed_credential_of(row.mcp_server)
		error = policy.check_server_access(
			managed,
			bound,
			_cred_info(managed) if managed else None,
			tenant_scope=resolve_tenant_scope(),
			agent_tenant=agent_tenant_of(agent_doc),
		)
		if error:
			errors.append(f"{row.mcp_server}: {error}")
	if errors:
		frappe.throw("<br>".join(_(e) for e in errors), title=_("Remote site binding refused"))

	# Rebuild the derived rows from the bindings (source of truth).
	agent_doc.set(
		"agent_mcp_server", [r for r in agent_doc.get("agent_mcp_server") or [] if not r.get("managed_by_binding")]
	)
	for row in bindings:
		if row.enabled:
			agent_doc.append(
				"agent_mcp_server",
				{"mcp_server": ensure_derived_server(row.credential), "enabled": 1, "managed_by_binding": 1},
			)


def get_binding(agent_doc, server_name):
	managed = managed_credential_of(server_name)
	for row in agent_doc.get("remote_bindings") or []:
		if row.enabled and row.credential == managed:
			return row
	return None


def check_call(agent_doc, server_name, tool_name, read_only_hint=None, approved=False, arguments=None):
	"""Run-time gate for one tool call on a managed server; returns an error message or None."""
	if agent_doc is None:
		return policy.check_managed_call(None, tool_name, read_only_hint, approved)
	if not server_allowed_for_agent(agent_doc, server_name):
		return "This server is not available to this agent."
	row = get_binding(agent_doc, server_name)
	binding = (
		{
			"tool_mode": row.tool_mode,
			"require_write_approval": row.require_write_approval,
			"allow_code_reports": getattr(row, "allow_code_reports", 0),
		}
		if row
		else None
	)
	refusal = policy.check_managed_call(binding, tool_name, read_only_hint, approved)
	if refusal or row is None:
		return refusal
	return policy.check_doctype_scope(tool_name, arguments, getattr(row, "allowed_doctypes", None))


def _site_disabled(credential_name):
	"""True when the Remote Site behind a credential is switched off: live calls stop at once (RFS)."""
	site = frappe.db.get_value("Remote Credential", credential_name, "site")
	return bool(site) and frappe.db.get_value("Remote Site", site, "enabled") in (0, "0", False)


def managed_credential_refusal(managed):
	"""Why a managed server may not be used right now (site off, key revoked or not bindable), or None."""
	if _site_disabled(managed):
		return "This remote site is switched off."
	info = _cred_info(managed)
	if not info:
		return "This remote key no longer exists."
	if policy.check_bindable(info.get("tier"), info.get("escalation_capable"), info.get("revoked")):
		return "This remote key cannot be used."
	return None


def server_allowed_for_agent(agent_doc, server_name):
	"""True for ordinary servers; for managed ones only when an enabled, bindable binding exists (run time)."""
	managed = managed_credential_of(server_name)
	if managed and _site_disabled(managed):
		return False
	return not policy.check_server_access(
		managed,
		enabled_bound_credentials(agent_doc),
		_cred_info(managed) if managed else None,
		tenant_scope=resolve_tenant_scope(),
		agent_tenant=agent_tenant_of(agent_doc),
	)


def filter_server_names(agent_doc, names):
	"""Drop managed servers the agent has no valid binding for (skill-injected servers, RFS-054)."""
	return [n for n in names if server_allowed_for_agent(agent_doc, n)]


# -- MCP Server permission path ----------------------------------------------------------------------


def has_permission_mcp_server(doc, ptype=None, user=None):
	"""Frappe treats a falsy hook result as a denial, so "no opinion" must be True. Managed rows: never usable when the credential is not bindable; non-managers need an enabled binding."""
	managed = getattr(doc, "managed_by_credential", None)
	if not managed:
		return True
	user = user or frappe.session.user
	cred = _cred_info(managed)
	if not cred or policy.check_bindable(cred.get("tier"), cred.get("escalation_capable"), cred.get("revoked")):
		return False
	if set(frappe.get_roles(user)) & set(MANAGER_ROLES):
		return True
	if ptype not in (None, "read"):
		return False
	for agent in _bound_agents(managed):
		if frappe.has_permission("Agent", "read", agent, user=user):
			return True
	# The agent page also reads the row of a server the agent lists (e.g. its binding is switched off):
	# whoever may read that Agent may read this server row (read-only; secrets are not part of it).
	name = getattr(doc, "name", None)
	if name:
		for agent in _linked_agents(name):
			if frappe.has_permission("Agent", "read", agent, user=user):
				return True
	return False


def _linked_agents(server_name, limit=200):
	return frappe.get_all(
		"Agent MCP Server",
		filters={"mcp_server": server_name, "parenttype": "Agent"},
		pluck="parent",
		limit_page_length=limit,
	)


def _bound_agents(credential, limit=200):
	"""Names of agents with an enabled binding for ``credential`` (indexed on parent/credential, capped)."""
	return frappe.get_all(
		"Agent Remote Binding",
		filters={"credential": credential, "enabled": 1, "parenttype": "Agent"},
		pluck="parent",
		limit_page_length=limit,
	)


def get_permission_query_conditions(user=None):
	"""Hide managed rows from the generic MCP Server list for everyone except managers."""
	if set(frappe.get_roles(user or frappe.session.user)) & set(MANAGER_ROLES):
		return None
	user = user or frappe.session.user
	unmanaged = "ifnull(`tabMCP Server`.`managed_by_credential`, '') = ''"
	readable = frappe.get_list("Agent", pluck="name", user=user, limit_page_length=1000)
	if not readable:
		return unmanaged
	names = ", ".join(frappe.db.escape(n) for n in readable)
	return (
		f"({unmanaged} or `tabMCP Server`.`managed_by_credential` in (select `credential` from "
		f"`tabAgent Remote Binding` where `enabled` = 1 and `parenttype` = 'Agent' and `parent` in ({names})))"
	)


# -- approved-write resume (RFS-082) -------------------------------------------------------------------


def current_binding_fingerprint(agent_doc, server_name):
	"""``(credential, fingerprint)`` of the agent's enabled binding for a managed server, or ``(None, None)``.

	Covers the credential's remote user, tier, revoked flag and a digest of its key and secret, plus the Remote
	Site's URL and enabled flag, so rotation or a re-probe to another identity voids a pending approval.
	"""
	row = get_binding(agent_doc, server_name)
	if row is None:
		return None, None
	url = frappe.db.get_value("MCP Server", server_name, "server_url")
	cred = frappe.db.get_value(
		"Remote Credential", row.credential, ["site", "tier", "remote_user", "revoked"], as_dict=True
	)
	if not cred:
		return None, None
	site = frappe.db.get_value("Remote Site", cred.site, ["site_url", "enabled"], as_dict=True) or {}
	cred_doc = frappe.get_doc("Remote Credential", row.credential)
	digest = policy.secret_digest(cred_doc.get_password("api_key"), cred_doc.get_password("api_secret"))
	return row.credential, policy.binding_fingerprint(
		row.credential,
		f"{url}|{site.get('site_url') or ''}",
		row.tool_mode,
		row.require_write_approval,
		getattr(row, "allowed_doctypes", None),
		remote_user=cred.remote_user,
		tier=cred.tier,
		key_digest=digest,
		revoked=cred.revoked,
		site_enabled=site.get("enabled"),
		allow_code_reports=getattr(row, "allow_code_reports", 0),
	)


# -- unmanaged servers must not carry a non-bindable credential's key ---------------------------------


def _key_digests(api_key, api_secret):
	"""sha256 digests of the forms a key shows up in as an auth header value (never stored or logged)."""
	import hashlib

	pair = f"{api_key}:{api_secret}"
	return {hashlib.sha256(v.encode()).hexdigest() for v in (pair, f"token {pair}", f"Bearer {pair}")}


def _header_digest(value):
	import hashlib

	return hashlib.sha256((value or "").strip().encode()).hexdigest()


def _plain_secret(doc, fieldname):
	"""A Password field's value: the typed text on an unsaved edit, the stored secret once saved."""
	value = doc.get(fieldname)
	if value and set(value) != {"*"}:
		return value
	try:
		return doc.get_password(fieldname, raise_exception=False)
	except Exception:
		return None


def assert_no_non_bindable_key(server_doc):
	"""Refuse an unmanaged MCP Server whose auth header carries the key of a credential that may not be bound
	(builder, escalation-capable, unclassified or revoked). Compared by digest; nothing is printed."""
	if server_doc.get("managed_by_credential"):
		return
	values = [_plain_secret(server_doc, "auth_header_value")]
	values += [_plain_secret(row, "header_value") for row in (server_doc.get("custom_headers") or [])]
	digests = {_header_digest(v) for v in values if v}
	if not digests:
		return
	for row in frappe.get_all("Remote Credential", fields=["name", "tier", "escalation_capable", "revoked"]):
		if not policy.check_bindable(row.tier, row.escalation_capable, row.revoked):
			continue
		cred = frappe.get_doc("Remote Credential", row.name)
		key = cred.get_password("api_key", raise_exception=False)
		secret = cred.get_password("api_secret", raise_exception=False)
		if key and secret and digests & _key_digests(key, secret):
			frappe.throw(
				_("This server uses the key of a Remote Credential that cannot be used by agents."),
				title=_("Credential cannot be used by agents"),
			)


# -- a managed row is only ever written by the binding code ---------------------------------------------

MANAGED_LOCKED_FIELDS = (
	"managed_by_credential", "server_url", "transport_type", "auth_type", "auth_header_name", "auth_header_value",
)


def assert_managed_row_untouched(server_doc):
	"""Hand edits to a managed row's address or auth are refused, and its address must still be its site's root
	(``normalise_site_url``), so a stored key can never be sent to another host (RFS)."""
	if not server_doc.get("managed_by_credential") or server_doc.flags.from_binding:
		return
	before = None if server_doc.is_new() else server_doc.get_doc_before_save()
	changed = before is None or any(
		server_doc.has_value_changed(f) for f in MANAGED_LOCKED_FIELDS
	) or bool(server_doc.get("custom_headers")) != bool(before.get("custom_headers"))
	if changed:
		frappe.throw(
			_("This server is managed by a Remote Credential. Change the credential or site instead."),
			title=_("Managed server"),
		)
	_assert_url_matches_site(server_doc)


def _assert_url_matches_site(server_doc):
	from urllib.parse import urlparse

	site = frappe.db.get_value(
		"Remote Site", frappe.db.get_value("Remote Credential", server_doc.managed_by_credential, "site"), "site_url"
	)
	parsed = urlparse(server_doc.server_url or "")
	origin = f"{parsed.scheme}://{parsed.netloc}"
	root, error = policy.normalise_site_url(origin)
	if error or not site or root != site:
		frappe.throw(_("The address of a managed server must be its remote site."), title=_("Managed server"))
