"""Whitelisted API behind the "Connect a Frappe site" wizard (T4.4).

Thin and permission-checked: the decisions live in ``huf.ai.remote_site.policy`` and the document work in
``huf.ai.remote_site.binding``. The API never returns a stored secret, and the tier is only ever set by
``probe`` (the user cannot type it).
"""

import frappe
from frappe import _

from huf.ai.remote_site import binding, policy

MANAGER_ROLES = ("System Manager", "Huf Manager")
TOOL_MODES = ("read_only", "read_write")

# Plain-language text per probe/binding error code (UX.md section 4). No jargon, always a next step.
FRIENDLY_MESSAGES = {
	"bad_key": "The site did not accept this key and secret. Check for extra spaces. If you regenerated the keys, the old secret stops working: generate new keys and paste both.",
	"whoami_failed": "The site did not accept this key and secret. Check for extra spaces, or generate new keys and paste both.",
	"no_mcp_access": "This user is not allowed to use MCP. On your site, give the user the 'Desk User' role (or an MCP role your admin allowed), then check again.",
	"mcp_disabled": "Your site is there, but MCP seems to be switched off (or the site is older than version 16). Open System Settings on your site, tick 'Enable MCP', save, then check again.",
	"unreachable": "We cannot reach this site. Check the address for typos and that the site is running, then try again.",
	"roles_failed": "We could not read this user's roles from your site, so we cannot tell what the key can do. Make sure the user can open its own User record, then check again.",
	"not_frappe": "We reached a server but could not find the connection point. Use only the site address, without anything after .com.",
	"dns_error": "We cannot find this site. The address may have a typo, or its DNS record is missing. Check the address and try again.",
	"ssrf_blocked": "Huf is not allowed to connect to that address. Use the public https address of your site.",
	"mcp_failed": "Your site's MCP connection did not answer correctly. Check that MCP is enabled and the site is on version 16 or later.",
	"builder_blocked": "This key can change your site's structure or permissions (for example it belongs to an administrator or can edit DocTypes, roles or scripts). Agents cannot use it. Create a limited user on your site and use that key instead.",
	"not_tested": "This key has not been checked yet. Run the check first.",
	"revoked": "This key was revoked. Add a new key.",
	"tls_error": "The site's security certificate cannot be trusted (it may be expired, for another name, or self-signed). Ask the site owner to renew or fix the certificate, then try again.",
	"timeout": "Your site took too long to answer. It may be busy or asleep. Try again in a minute.",
	"label_exists": "This site already has a key with that name. Choose another name, or choose Replace key to swap the old key for this one.",
}
UNKNOWN_MESSAGE = "Something unexpected happened. Check your site address and key, then try again."

TIER_LABELS = {
	policy.TIER_READ_ONLY: "Read only: can look at data, cannot change anything.",
	policy.TIER_DATA: "Data: can read and change documents the user's roles allow.",
	policy.TIER_DESIGNER: "Designer: can also build reports, dashboards and pages, but not change the site's structure.",
	policy.TIER_BUILDER: "Builder: can change the site's structure or permissions. Blocked for agents.",
}


def friendly_message(code):
	"""Plain-language text for an error code (never the raw remote text)."""
	return FRIENDLY_MESSAGES.get(code, UNKNOWN_MESSAGE)


def _require_manager():
	frappe.only_for(MANAGER_ROLES)


def _credential_status(row):
	"""Public view of a credential row: tier badge and bindability, no key or secret."""
	problem = policy.check_bindable(row.get("tier"), row.get("escalation_capable"), row.get("revoked"))
	if not row.get("tier"):
		# A failed probe stores its error code in probe_reasons: show that, not "not checked yet".
		last = (row.get("probe_reasons") or "").strip()
		code = last if row.get("probed_at") and last in FRIENDLY_MESSAGES else "not_tested"
	elif row.get("revoked"):
		code = "revoked"
	elif problem:
		code = "builder_blocked"
	else:
		code = ""
	return {
		"name": row.get("name"),
		"site": row.get("site"),
		"label": row.get("label"),
		"tier": row.get("tier") or "",
		"tier_label": TIER_LABELS.get(row.get("tier") or "", ""),
		"bindable": not problem,
		"error_code": code,
		"friendly_message": friendly_message(code) if code else "",
		"remote_user": row.get("remote_user") or "",
		"remote_roles": [r for r in (row.get("remote_roles") or "").split("\n") if r],
		"probed_at": str(row.get("probed_at") or "").split(".")[0],
		"revoked": 1 if row.get("revoked") else 0,
	}


def probe_result(probe):
	"""Map a ``binding.run_probe_for`` result to the wizard's ``{tier, bindable, error_code, friendly_message, ...}``."""
	if not probe.get("success"):
		code = probe.get("error_code") or "unknown"
		return {
			"tier": "",
			"bindable": False,
			"error_code": code,
			"friendly_message": friendly_message(code),
			"reasons": [],
		}
	tier = probe.get("tier") or ""
	problem = policy.check_bindable(tier, probe.get("escalation_capable"))
	code = "builder_blocked" if problem else ""
	return {
		"tier": tier,
		"tier_label": TIER_LABELS.get(tier, ""),
		"bindable": not problem,
		"error_code": code,
		"friendly_message": friendly_message(code) if code else "",
		"remote_user": probe.get("remote_user") or "",
		"remote_roles": list(probe.get("remote_roles") or []),
		"reasons": list(probe.get("reasons") or []),
		"readable_doctypes": list(probe.get("readable_doctypes") or [])[:50],
		"writable_doctypes": list(probe.get("writable_doctypes") or [])[:50],
	}


@frappe.whitelist(methods=["POST"])
def add_remote_site(url: str, site_name: str | None = None) -> dict:
	"""Normalise and save a site address (step 1). Returns the existing site when the address is already known."""
	_require_manager()
	root, error = policy.normalise_site_url(url)
	if error:
		frappe.throw(_(error), title=_("Site address"))
	existing = frappe.db.get_value("Remote Site", {"site_url": root}, ["name", "site_name", "site_url"], as_dict=True)
	if existing:
		return {"name": existing.name, "site_name": existing.site_name, "site_url": existing.site_url, "created": 0}
	host = root.split("://", 1)[1]
	name = (site_name or "").strip() or host.split(":", 1)[0]
	if not (site_name or "").strip() and frappe.db.exists("Remote Site", name) and ":" in host:
		name = host  # a second port on the same host keeps its port in the default name
	if frappe.db.exists("Remote Site", name):
		frappe.throw(_("A site named {0} already exists. Choose another friendly name.").format(name))
	doc = frappe.get_doc({"doctype": "Remote Site", "site_name": name, "site_url": root, "enabled": 1}).insert()
	return {"name": doc.name, "site_name": doc.site_name, "site_url": doc.site_url, "created": 1}


class _UnsavedCredential:
	"""Just enough of a Remote Credential for the probe client, held in memory so nothing is stored yet."""

	def __init__(self, site, key, secret):
		self.site, self.name = site, "unsaved"
		self._pw = {"api_key": key, "api_secret": secret}

	def get_password(self, fieldname=None, *a, **k):
		return self._pw[fieldname]


def _preflight(site, key, secret):
	"""Probe an unsaved key. Returns ``(result, error_dict)``; exactly one is None."""
	from huf.ai.remote_site import adapters
	from huf.ai.remote_site.probe import ProbeError

	cred = _UnsavedCredential(site, key, secret)
	try:
		adapter = adapters.get_adapter(frappe.db.get_value("Remote Site", site, "adapter"))
		result = adapter.probe(binding._build_probe_client(cred), ())
	except adapters.UnknownAdapter:
		return None, {"error_code": "unknown_adapter"}
	except ProbeError as exc:
		return None, {"error_code": exc.code}
	problem = policy.check_bindable(result.get("tier"), result.get("escalation_capable"))
	if problem:
		return None, {"error_code": "builder_blocked", "reasons": list(result.get("reasons") or [])}
	return result, None


@frappe.whitelist(methods=["POST"])
def save_credential(site: str, label: str, key: str, secret: str, replace: int | bool = 0) -> dict:
	"""Check a key, then store it (step 3). The key is stored only if it is bindable: a builder, escalation-capable,
	rejected or MCP-less key is NOT stored (``stored: 0`` plus the friendly error). The secret is never returned.
	An existing live key with the same label is never overwritten unless ``replace`` is 1 (the wizard's explicit
	"Replace key"); the new key must still pass, and a failed re-save leaves the old key untouched.
	"""
	_require_manager()
	key, secret, label = (key or "").strip(), (secret or "").strip(), (label or "").strip()
	if not (key and secret and label):
		frappe.throw(_("Enter a label, the API key and the API secret."))
	if not frappe.db.exists("Remote Site", site):
		frappe.throw(_("Site not found."), frappe.DoesNotExistError)
	name = frappe.db.get_value("Remote Credential", {"site": site, "label": label})
	if name and not _truthy(replace) and not frappe.db.get_value("Remote Credential", name, "revoked"):
		return {
			"stored": 0,
			"site": site,
			"label": label,
			"tier": "",
			"bindable": False,
			"error_code": "label_exists",
			"friendly_message": friendly_message("label_exists"),
			"reasons": [],
		}
	result, failure = _preflight(site, key, secret)
	if failure:
		code = failure["error_code"]
		return {
			"stored": 0,
			"site": site,
			"label": label,
			"tier": "",
			"bindable": False,
			"error_code": code,
			"friendly_message": friendly_message(code),
			"reasons": failure.get("reasons", []),
		}
	if name:
		doc = frappe.get_doc("Remote Credential", name)
		doc.update({"api_key": key, "api_secret": secret, "revoked": 0})
		doc.save()
	else:
		doc = frappe.get_doc(
			{"doctype": "Remote Credential", "site": site, "label": label, "api_key": key, "api_secret": secret}
		).insert()
	binding.apply_probe(doc, result)
	return {
		**_credential_status(doc),
		"stored": 1,
		"reasons": list(result.get("reasons") or []),
		"readable_doctypes": list(result.get("readable_doctypes") or [])[:50],
		"writable_doctypes": list(result.get("writable_doctypes") or [])[:50],
	}


@frappe.whitelist(methods=["POST"])
def probe(credential: str) -> dict:
	"""Ask the remote site what this key can do (step 4). The tier is derived here, never typed."""
	_require_manager()
	if not frappe.db.exists("Remote Credential", credential):
		frappe.throw(_("Credential not found."), frappe.DoesNotExistError)
	doc = frappe.get_doc("Remote Credential", credential)
	return probe_result(binding.run_probe_for(doc))


@frappe.whitelist(methods=["POST"])
def bind_agent(
	agent: str,
	credential: str,
	tool_mode: str = "read_only",
	require_write_approval: int | bool = 1,
	allowed_doctypes: str = "",
	allow_code_reports: int | bool = 0,
	code_reports_ack: int | bool = 0,
) -> dict:
	"""Bind one credential to an agent (step 5). Read-only and approval on by default; builder keys are refused."""
	_require_manager()
	if tool_mode not in TOOL_MODES:
		frappe.throw(_("Choose read only or read and write."))
	cred = frappe.db.get_value(
		"Remote Credential", credential, ["site", "tier", "escalation_capable", "revoked"], as_dict=True
	)
	if not cred:
		frappe.throw(_("Credential not found."), frappe.DoesNotExistError)
	status = _credential_status({**cred, "name": credential})
	if not status["bindable"]:
		frappe.throw(_(status["friendly_message"]), title=_("Choose a limited key for agents"))
	allow_code = 1 if _truthy(allow_code_reports) else 0
	ack = 1 if _truthy(code_reports_ack) else 0
	if allow_code:
		from huf.huf.doctype.agent_remote_binding.agent_remote_binding import check_code_report_flags

		error = check_code_report_flags(allow_code, ack, 0, frappe.get_roles())
		if error:
			frappe.throw(error, title=_("Code reports"))
	if not frappe.has_permission("Agent", "write", agent):
		frappe.throw(_("You are not allowed to change this agent."), frappe.PermissionError)

	doc = frappe.get_doc("Agent", agent)
	# Exactly one credential per agent per site: replace any existing row for this site.
	doc.set(
		"remote_bindings",
		[
			r
			for r in (doc.get("remote_bindings") or [])
			if frappe.db.get_value("Remote Credential", r.credential, "site") != cred.site
		],
	)
	doc.append(
		"remote_bindings",
		{
			"credential": credential,
			"enabled": 1,
			"tool_mode": tool_mode,
			"require_write_approval": 1 if _truthy(require_write_approval) else 0,
			"allowed_doctypes": (allowed_doctypes or "").strip(),
			"allow_code_reports": allow_code,
			"code_reports_ack": ack if allow_code else 0,
		},
	)
	doc.save()
	_ensure_tools_synced(credential)
	return {"agent": agent, "credential": credential, "site": cred.site, "tool_mode": tool_mode,
		"allow_code_reports": allow_code}


def _ensure_tools_synced(credential):
	"""A freshly derived MCP Server has no tool rows, so the bound agent would see no remote tools (RFS-098).
	Sync them once; a failed sync is raised, never swallowed, so a bound agent cannot silently have zero tools."""
	server = frappe.db.get_value("Remote Credential", credential, "mcp_server")
	if not server or frappe.db.count("MCP Server Tool", {"parent": server}):
		return
	from huf.ai.mcp_client import sync_mcp_server_tools

	try:
		result = sync_mcp_server_tools(server)
	except Exception:
		frappe.log_error(title="Remote site tool sync failed", message=frappe.get_traceback())
		result = None
	if not isinstance(result, dict) or not result.get("success"):
		frappe.throw(
			_("The agent was connected, but we could not load the site's tools. Check the site, then use Check again."),
			title=_("Tools not loaded"),
		)


@frappe.whitelist()
def get_code_reports_notice() -> dict:
	"""Text the wizard shows beside the code-reports toggle; ``code_reports_ack`` must be sent as 1 to enable."""
	from huf.huf.doctype.agent_remote_binding.agent_remote_binding import CODE_REPORTS_ACK_TEXT

	return {"text": CODE_REPORTS_ACK_TEXT}


def _credential_fields():
	return ["name", "site", "label", "tier", "escalation_capable", "revoked", "remote_user", "remote_roles", "probed_at", "probe_reasons"]


def _bindings_for(credentials=None, agent=None):
	"""Binding rows as plain dicts (no secrets), optionally for some credentials or one agent."""
	filters = {"parenttype": "Agent"}
	if credentials is not None:
		filters["credential"] = ["in", list(credentials) or [""]]
	if agent:
		filters["parent"] = agent
	rows = frappe.get_all(
		"Agent Remote Binding",
		filters=filters,
		fields=["parent", "credential", "site", "enabled", "tool_mode", "require_write_approval"],
		limit_page_length=0,
	)
	names = {r["parent"] for r in rows}
	agent_names = {}
	if names:
		agent_names = {
			a["name"]: a["agent_name"]
			for a in frappe.get_all("Agent", filters={"name": ["in", list(names)]}, fields=["name", "agent_name"], limit_page_length=0)
		}
	return [
		{
			"agent": r["parent"],
			"agent_name": agent_names.get(r["parent"]) or r["parent"],
			"credential": r["credential"],
			"enabled": 1 if r.get("enabled") else 0,
			"tool_mode": r.get("tool_mode") or "read_only",
			"require_write_approval": 1 if r.get("require_write_approval") else 0,
		}
		for r in rows
	]


def _remove_bindings(agent, credential, skip_validation=False):
	"""Drop this agent's binding rows for one credential; returns how many were removed.

	``skip_validation`` is for revoke: an unrelated invalid binding on the agent must not block the removal, so the
	Agent validate hook is skipped and the derived server rows for this key are dropped here instead.
	"""
	if not frappe.has_permission("Agent", "write", agent):
		frappe.throw(_("You are not allowed to change this agent."), frappe.PermissionError)
	doc = frappe.get_doc("Agent", agent)
	rows = doc.get("remote_bindings") or []
	keep = [r for r in rows if r.credential != credential]
	if len(keep) != len(rows):
		doc.set("remote_bindings", keep)
		if skip_validation:
			doc.flags.ignore_validate = True
			doc.set(
				"agent_mcp_server",
				[
					r
					for r in doc.get("agent_mcp_server") or []
					if not (r.get("managed_by_binding") and binding.managed_credential_of(r.mcp_server) == credential)
				],
			)
		doc.save()
	return len(rows) - len(keep)


@frappe.whitelist(methods=["POST"])
def recheck(credential: str) -> dict:
	"""Probe a saved key again (Manage screen "Check again"): the fresh status plus what the key can do."""
	_require_manager()
	if not frappe.db.exists("Remote Credential", credential):
		frappe.throw(_("Credential not found."), frappe.DoesNotExistError)
	doc = frappe.get_doc("Remote Credential", credential)
	result = probe_result(binding.run_probe_for(doc))
	row = frappe.db.get_value("Remote Credential", credential, _credential_fields(), as_dict=True)
	status = _credential_status({**row, "name": credential})
	if result.get("error_code"):
		status["error_code"] = result["error_code"]
		status["friendly_message"] = result["friendly_message"]
	return {**status, "probe": result}


@frappe.whitelist(methods=["POST"])
def revoke_credential(credential: str) -> dict:
	"""Revoke a key: it stops working for agents at once and its agent bindings are removed."""
	_require_manager()
	if not frappe.db.exists("Remote Credential", credential):
		frappe.throw(_("Credential not found."), frappe.DoesNotExistError)
	bound = [b["agent"] for b in _bindings_for([credential])]
	# Revoke first so the key is dead whatever happens to the agents; each unbind then runs in its own savepoint, best effort.
	doc = frappe.get_doc("Remote Credential", credential)
	doc.revoked = 1
	doc.save()
	binding.sync_derived_server_state(doc)
	unbound, failed = [], []
	for index, agent in enumerate(bound):
		# Each unbind is all-or-nothing: a failure partway through doc.save() must not leave partial writes.
		savepoint = f"revoke_unbind_{index}"
		frappe.db.savepoint(savepoint)
		try:
			_remove_bindings(agent, credential, skip_validation=True)
			unbound.append(agent)
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			frappe.log_error(title="Remote key revoke: could not unbind agent", message=f"{agent}: {credential}")
			failed.append(agent)
	return {"credential": credential, "revoked": 1, "unbound_agents": unbound, "unbind_failed": failed}


@frappe.whitelist(methods=["POST"])
def remove_remote_site(site: str) -> dict:
	"""Remove a site that has no live key: its revoked keys and their derived server rows go with it."""
	_require_manager()
	if not frappe.db.exists("Remote Site", site):
		frappe.throw(_("Site not found."), frappe.DoesNotExistError)
	creds = frappe.get_all("Remote Credential", filters={"site": site}, fields=["name", "revoked"], limit_page_length=0)
	if any(not c.get("revoked") for c in creds):
		frappe.throw(_("This site still has a key that is not revoked. Revoke every key first, then remove the site."))
	try:
		for c in creds:
			# Deleting a credential retires its derived MCP Server row (Remote Credential.on_trash).
			frappe.delete_doc("Remote Credential", c["name"], ignore_permissions=True)
		frappe.delete_doc("Remote Site", site, ignore_permissions=True)
	except frappe.LinkExistsError:
		agents = sorted({b["agent"] for b in _bindings_for([c["name"] for c in creds])})
		still = ", ".join(agents) if agents else "one or more agents"
		frappe.throw(
			_("This site cannot be removed yet because these agents still use it: {0}. Remove it from each agent, then try again.").format(still)
		)
	_audit_site_removal(site, "removed")
	return {"site": site, "removed_credentials": len(creds)}


def _audit_site_removal(site: str, outcome: str) -> None:
	"""A Huf-side trail of who removed (or tried to remove) a site and when; names only, never a key."""
	try:
		frappe.get_doc(
			{
				"doctype": "Comment",
				"comment_type": "Info",
				"comment_email": frappe.session.user,
				"content": f"Remote site {site}: removal {outcome} by {frappe.session.user} at {frappe.utils.now()}",
			}
		).insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(title="Remote site removal audit failed")


@frappe.whitelist(methods=["POST"])
def unbind_agent(agent: str, credential: str) -> dict:
	"""Remove one agent's use of one key (needs write access to the agent)."""
	if not frappe.db.exists("Agent", agent):
		frappe.throw(_("Agent not found."), frappe.DoesNotExistError)
	return {"agent": agent, "credential": credential, "removed": _remove_bindings(agent, credential, skip_validation=True)}


@frappe.whitelist()
def get_agent_remote_sites(agent: str) -> list[dict]:
	"""What the agent screen shows: each remote site this agent uses, as which user, with what limits."""
	if not frappe.has_permission("Agent", "read", agent):
		frappe.throw(_("You are not allowed to see this agent."), frappe.PermissionError)
	out = []
	for b in _bindings_for(agent=agent):
		cred = frappe.db.get_value("Remote Credential", b["credential"], _credential_fields(), as_dict=True)
		if not cred:
			continue
		status = _credential_status({**cred, "name": b["credential"]})
		site_name = frappe.db.get_value("Remote Site", cred.site, "site_name") or cred.site
		out.append(
			{
				**b,
				"site": cred.site,
				"site_name": site_name,
				"remote_user": status["remote_user"],
				"tier": status["tier"],
				"tier_label": status["tier_label"],
				"revoked": status["revoked"],
				"error_code": status["error_code"],
				"friendly_message": status["friendly_message"],
				"can_manage": 1 if frappe.has_permission("Agent", "write", agent) else 0,
			}
		)
	return out


def _truthy(value):
	return str(value).lower() not in ("0", "false", "", "none")


@frappe.whitelist()
def list_remote_sites() -> list[dict]:
	"""Every site with its credentials (tier badge, bindability, no secrets)."""
	_require_manager()
	sites = frappe.get_all(
		"Remote Site",
		fields=["name", "site_name", "site_url", "status", "enabled", "last_error_code"],
		order_by="site_name asc",
		limit_page_length=0,
	)
	creds = frappe.get_all(
		"Remote Credential",
		fields=["name", "site", "label", "tier", "escalation_capable", "revoked", "remote_user", "remote_roles", "probed_at", "probe_reasons"],
		order_by="label asc",
		limit_page_length=0,
	)
	by_site = {}
	for row in creds:
		by_site.setdefault(row["site"], []).append(_credential_status(row))
	by_cred = {}
	for b in _bindings_for([c["name"] for rows in by_site.values() for c in rows]):
		by_cred.setdefault(b["credential"], []).append(b)
	for rows in by_site.values():
		for c in rows:
			c["agents"] = by_cred.get(c["name"], [])
	return [{**s, "credentials": by_site.get(s["name"], [])} for s in sites]


@frappe.whitelist()
def list_credentials(site: str) -> list[dict]:
	_require_manager()
	rows = frappe.get_all(
		"Remote Credential",
		filters={"site": site},
		fields=["name", "site", "label", "tier", "escalation_capable", "revoked", "remote_user", "remote_roles", "probed_at", "probe_reasons"],
		order_by="label asc",
		limit_page_length=0,
	)
	return [_credential_status(r) for r in rows]
