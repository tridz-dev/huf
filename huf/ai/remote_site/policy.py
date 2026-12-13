"""Pure rules for remote Frappe site credentials (no frappe import, unit-testable).

A credential's tier is derived from what the remote site says it can do (see ``probe.py``); a user never
types it. The bind rule here is the single source of truth, used by the Agent validate hook, the derived
MCP Server row creation and the MCP Server permission path (RFS-054).
"""

import re

TIER_READ_ONLY = "read-only"
TIER_DATA = "data"
TIER_DESIGNER = "designer"
TIER_BUILDER = "builder"
TIERS = (TIER_READ_ONLY, TIER_DATA, TIER_DESIGNER, TIER_BUILDER)
BINDABLE_TIERS = (TIER_READ_ONLY, TIER_DATA, TIER_DESIGNER)

ESCALATION_ROLES = ("System Manager", "Administrator")

# The designer tier may build pages, views and reports but must not change structure, scripts or access.
# Write access to any of these (or the roles above) makes a credential escalation-capable: builder tier.
DESIGNER_EXCLUSIONS = (
	"DocType",
	"Customize Form",
	"Custom Field",
	"Property Setter",
	"Server Script",
	"Client Script",
	"Role",
	"Custom DocPerm",
	"Role Profile",
	"User Permission",
	"System Settings",
	"User",
)
# User and System Settings are on this list by owner decision (RFS-062, confirmed): write access to either
# is treated as escalation. Workspace write is intentionally NOT excluded (see DESIGNER_DOCTYPES below).

# On these, only these permission types are escalation (self-edit of the own User record is plain ``write``).
EXCLUSION_ESCALATING_PTYPES = {"User": ("create", "delete")}

# Doctypes whose write access marks a credential as a designer (views, pages, reports).
# Workspace is not a signal: on v16 every desk user may create private workspaces, so its write permission
# cannot tell a designer from a Sales User (seen live, RFS-067).
DESIGNER_DOCTYPES = ("Report", "Dashboard", "Web Page")

# Business doctypes probed to tell the data tier from read-only (the extra_doctypes of the probe add to them).
BUSINESS_DOCTYPES = (
	"Customer",
	"Supplier",
	"Item",
	"Lead",
	"Contact",
	"Address",
	"Quotation",
	"Sales Order",
	"Sales Invoice",
	"Purchase Order",
	"Purchase Invoice",
	"Payment Entry",
	"Journal Entry",
	"Project",
	"Task",
)

WRITE_PTYPES = ("write", "create", "delete", "submit", "cancel", "amend")

# Remote MCP tools that change data. Anything not known to be read-only also counts as a write.
READ_ONLY_TOOLS = (
	"search_doctypes",
	"get_doctype_schema",
	"search_methods",
	"list_document_methods",
	"list_documents",
	"get_document",
	"count_documents",
	"search_documents",
	"run_report",  # Huf-side managed tool, see run_report_tool_def
)
CALL_METHOD_TOOLS = ("call_method", "call_document_method")


def _can_write(perms):
	return any(bool((perms or {}).get(p)) for p in WRITE_PTYPES)


def derive_tier(snapshot):
	"""Return ``(tier, escalation_capable, reasons)`` from a probe snapshot.

	``snapshot`` is ``{"user", "roles": [...], "perms": {doctype: {ptype: bool|None}}, "complete": bool}``.
	``None`` for a permission means the check failed and counts as granted for the exclusion list (fail
	closed). An incomplete snapshot yields ``("", True, [...])``: unclassified, so it can never be bound.
	"""
	reasons = []
	if not snapshot or not snapshot.get("complete"):
		return "", True, ["probe incomplete"]

	roles = set(snapshot.get("roles") or [])
	perms = snapshot.get("perms") or {}

	for role in ESCALATION_ROLES:
		if role in roles:
			reasons.append(f"has role {role}")
	if snapshot.get("user") == "Administrator":
		reasons.append("is Administrator")

	for doctype in DESIGNER_EXCLUSIONS:
		granted = perms.get(doctype)
		if granted is None:
			reasons.append(f"{doctype} permission unknown")
		elif any(
			v is None or v
			for p, v in granted.items()
			if p in EXCLUSION_ESCALATING_PTYPES.get(doctype, WRITE_PTYPES)
		):
			reasons.append(f"can change {doctype}")

	if reasons:
		return TIER_BUILDER, True, reasons

	if any(_can_write(perms.get(dt)) for dt in DESIGNER_DOCTYPES):
		return TIER_DESIGNER, False, []
	if any(_can_write(p) for p in perms.values()):
		return TIER_DATA, False, []
	return TIER_READ_ONLY, False, []


def check_bindable(tier, escalation_capable, revoked=False):
	"""Return an error message when the credential must not be bound or get an MCP Server row, else None."""
	if revoked:
		return "This credential is revoked."
	if not tier:
		return "This credential has not been tested yet. Run the connection test first."
	if escalation_capable or tier == TIER_BUILDER:
		return "This credential can change the remote site's structure or permissions and cannot be used by an agent."
	if tier not in BINDABLE_TIERS:
		return f"Unknown credential tier {tier!r}."
	return None


def is_call_method(tool_name):
	return tool_name in CALL_METHOD_TOOLS


def is_write_tool(tool_name, read_only_hint=None):
	"""A tool is a write unless it is a known read-only tool or carries a read-only hint (fail closed)."""
	if is_call_method(tool_name):
		return True
	if tool_name in READ_ONLY_TOOLS:
		return False
	return read_only_hint is not True


def requires_approval(tool_name, read_only_hint=None, binding_requires_write_approval=True):
	"""Whether a tool call needs a human approval. call_method is always gated; other writes follow the binding."""
	if is_call_method(tool_name):
		return True
	if not is_write_tool(tool_name, read_only_hint):
		return False
	return bool(binding_requires_write_approval)


def filter_tools_for_binding(tool_names, tool_mode, read_only_hints=None):
	"""Per-binding tool_mode filter: ``read_only`` hides every write tool."""
	hints = read_only_hints or {}
	if tool_mode == "read_write":
		return list(tool_names)
	return [n for n in tool_names if not is_write_tool(n, hints.get(n))]


def check_managed_call(binding, tool_name, read_only_hint=None, approved=False):
	"""Gate for one call on a managed server. ``binding`` is the agent's enabled binding (None: no context).

	Returns an error message or None. ``call_method`` never runs here, whatever ``approved`` says; other
	gated writes run only with a human approval.
	"""
	if binding is None:
		return "Remote site tools can only be called by an agent with a valid binding to this site."
	hints = {tool_name: read_only_hint}
	if not filter_tools_for_binding([tool_name], binding.get("tool_mode"), hints):
		return f"{tool_name} is a write tool and this binding is read-only."
	if is_call_method(tool_name):
		return f"{tool_name} always needs a human approval and cannot be run directly."
	if requires_approval(tool_name, read_only_hint, bool(binding.get("require_write_approval", 1))) and not approved:
		return f"{tool_name} needs a human approval first."
	return None


# -- approved-write resume (RFS-082): the exact call a human approved, stored on Agent Tool Confirmation ----

APPROVAL_TOOL_PREFIX = "remote_site:"


def approval_tool_name(tool_name):
	return f"{APPROVAL_TOOL_PREFIX}{tool_name}"


def is_remote_approval(tool):
	return str(tool or "").startswith(APPROVAL_TOOL_PREFIX)


def secret_digest(*parts):
	"""Keyed digest (site key) of secret parts: a key rotation changes the fingerprint, and the stored value cannot
	be used to test guesses of the secret offline."""
	import hashlib
	import hmac

	from huf.ai.tool_confirmation.hashing import _hmac_key

	h = hmac.new(_hmac_key(), b"huf-secret-digest", hashlib.sha256)
	for p in parts:
		h.update(b"\x00" + str(p or "").encode())
	return h.hexdigest()


def binding_fingerprint(
	credential,
	server_url,
	tool_mode,
	require_write_approval,
	allowed_doctypes,
	remote_user="",
	tier="",
	key_digest="",
	revoked=False,
	site_enabled=True,
	allow_code_reports=False,
):
	"""Stable digest of what a call was approved under; any change to it voids a pending approval.

	Covers the identity the call runs as (remote user, tier, a digest of the key and secret, revoked) and the
	Remote Site it goes to (URL, enabled), so a key rotation or a re-probe to another user or tier voids it.
	"""
	import hashlib
	import json

	blob = json.dumps(
		[
			str(credential or ""),
			str(server_url or ""),
			str(tool_mode or ""),
			bool(require_write_approval),
			sorted(d.strip().lower() for d in (allowed_doctypes or "").replace("\n", ",").split(",") if d.strip()),
			str(remote_user or ""),
			str(tier or ""),
			str(key_digest or ""),
			bool(revoked),
			bool(site_enabled),
			bool(allow_code_reports),
		],
		separators=(",", ":"),
	)
	return hashlib.sha256(blob.encode()).hexdigest()


def bound_call(server, tool_name, arguments, credential, fingerprint):
	"""The payload an approval is bound to (hashed as a whole): server, tool, exact arguments, credential, binding."""
	return {
		"server": server,
		"tool": tool_name,
		"arguments": arguments if isinstance(arguments, dict) else {},
		"credential": credential,
		"binding": fingerprint,
	}


def check_resume(stored, current_fingerprint, current_credential, bind_error=None):
	"""Return an error message when a stored approved call must not run now, else None.

	``current_fingerprint`` / ``current_credential`` describe the binding as it is at resume time (None when
	the agent no longer has an enabled one); ``bind_error`` is the bind-rule message for that credential.
	call_method is never resumable, whatever the stored row says.
	"""
	if not isinstance(stored, dict) or not stored.get("server") or not stored.get("tool"):
		return "The stored approval is not a remote site call."
	if is_call_method(stored["tool"]):
		return f"{stored['tool']} cannot be run, even with an approval."
	if current_fingerprint is None or current_credential != stored.get("credential"):
		return "The agent's binding to this remote site is no longer in place."
	if current_fingerprint != stored.get("binding"):
		return "The agent's binding to this remote site changed after the approval was requested. Ask again."
	if bind_error:
		return bind_error
	return None


APPROVAL_ARGS_CAP = 8192


def approval_arguments_text(arguments):
	"""Pretty JSON of the full arguments shown on the approval card."""
	import json

	return json.dumps(arguments if isinstance(arguments, dict) else {}, indent=2, default=str, sort_keys=True)


def check_approval_size(arguments):
	"""Refuse to park a call whose arguments are too large to show in full; else None."""
	size = len(approval_arguments_text(arguments).encode())
	if size > APPROVAL_ARGS_CAP:
		return (
			f"The arguments are {size} bytes, more than the {APPROVAL_ARGS_CAP} bytes an approval card can show in full, "
			"so no approval was requested and nothing was run. Split the change into smaller calls."
		)
	return None


def approval_card(bound):
	"""Plain-language approval card (summary dict) for a stored remote call."""
	args = (bound or {}).get("arguments") or {}
	doctype = args.get("doctype")
	name = args.get("name")
	verb = str((bound or {}).get("tool") or "").replace("_", " ").strip().capitalize()
	target = " ".join(x for x in (doctype, name) if x)
	sample = approval_arguments_text(args)
	return {
		"action": f"{verb} on the remote site" + (f": {target}" if target else ""),
		"recipient_count": None,
		"template": None,
		"channel": None,
		"sample": None,
		"details": sample,
	}


def doctype_allowed(doctype, allowed_doctypes):
	"""Empty allowlist means no extra Huf-side restriction (the remote still enforces its own)."""
	allowed = [d.strip() for d in (allowed_doctypes or "").replace("\n", ",").split(",") if d.strip()]
	return not allowed or str(doctype or "").strip().lower() in {d.lower() for d in allowed}


DOCTYPE_SCOPED_TOOLS = (
	"get_document",
	"list_documents",
	"count_documents",
	"create_document",
	"update_document",
	"delete_document",
	"get_doctype_schema",
	"call_document_method",
)


def check_doctype_scope(tool_name, arguments, allowed_doctypes):
	"""Refuse a document-level tool whose doctype is outside a non-empty binding allowlist; else None."""
	if tool_name not in DOCTYPE_SCOPED_TOOLS:
		return None
	if not (allowed_doctypes or "").strip():
		return None
	doctype = (arguments or {}).get("doctype")
	if not doctype or not doctype_allowed(doctype, allowed_doctypes):
		return f"{tool_name} on {doctype or 'an unspecified doctype'} is outside this binding's allowed doctypes."
	return None


def map_remote_error(text):
	"""Turn a terse remote denial into a visible, agent-readable error dict, or None if it is not one (RFS-050)."""
	if not text:
		return None
	lowered = str(text).lower()
	if "insufficient permission" in lowered or "permissionerror" in lowered or "not permitted" in lowered:
		return {
			"success": False,
			"error_code": "remote_permission_denied",
			"error": f"The remote site denied this action for the connected user. Remote said: {text}",
			"hint": "Ask the site owner to grant the role this credential needs; do not retry.",
		}
	if "you don't have access to" in lowered or "you don't have permission to get a report" in lowered:
		return {
			"success": False,
			"error_code": "remote_permission_denied",
			"error": f"The remote site denied this action for the connected user. Remote said: {text}",
			"hint": "Ask the site owner to grant the role this credential needs; do not retry.",
		}
	if "do not allow mcp access" in lowered:
		return {
			"success": False,
			"error_code": "remote_mcp_access",
			"error": "The remote user has no role that allows MCP access.",
		}
	return None


def detect_silent_noop(requested, readback):
	"""Fields a write claimed to set that the remote did not change (permlevel no-op, RFS-053)."""
	return sorted(k for k, v in (requested or {}).items() if k in (readback or {}) and readback[k] != v)


# -- run_report: the one Huf-managed way to run a remote report (call_method itself stays refused) ----------

from huf.ai.remote_site.policy_reports import *  # noqa: E402,F401,F403
from huf.ai.remote_site.policy_reports import _IDENT, _ORDER, _OPS, _unsupported  # noqa: E402,F401


MCP_PATH = "/api/v2/mcp"
ALLOWED_PORTS = (80, 443) + tuple(range(8000, 9000))


def normalise_site_url(url, resolver=None):
	"""Return ``(root_url, error)``. https root only (http only for dev loopback names/literals, RFS-064), no credentials in the URL, no path, sane port."""
	from urllib.parse import urlparse

	try:
		parsed = urlparse((url or "").strip())
		port = parsed.port
	except ValueError:
		return None, "Enter the site address, for example https://example.com"
	from huf.ai.outbound import ssrf

	private_ok = (
		parsed.scheme == "http"
		and ssrf.private_hosts_enabled()
		and (
			ssrf.is_dev_private_host_literal(parsed.hostname or "")
			or ssrf.resolves_only_to_loopback(parsed.hostname or "", resolver)
		)
	)
	if parsed.scheme == "http" and private_ok:
		ssrf._log.warning("huf_remote_allow_private_hosts: accepting http site address %s", parsed.hostname)
	elif parsed.scheme != "https" or not parsed.hostname:
		return None, "The site address must start with https://"
	if parsed.username or parsed.password:
		return None, "Do not put a user name or password in the site address."
	if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
		return None, "Enter only the site address, without a path."
	if port is not None and port not in ALLOWED_PORTS:
		return None, "This port is not allowed."
	host = parsed.hostname.lower()
	netloc = (f"[{host}]" if ":" in host else host) + (f":{port}" if port else "")
	return f"{parsed.scheme}://{netloc}", None


def mcp_url(site_url):
	return site_url.rstrip("/") + MCP_PATH


def check_agent_bindings(bindings, credentials, tenant_scope=None, agent_tenant=None):
	"""Validate an agent's remote bindings; returns a list of error messages (empty means valid).

	``bindings``: dicts with ``credential`` and ``enabled``. ``credentials``: ``{name: {"site", "tier",
	"escalation_capable", "revoked"}}``. One enabled credential per site per agent, and each must pass the
	bind rule. ``tenant_scope(agent_tenant, cred)`` is an optional hook returning an error message or None
	(default: no tenant restriction; v1 assumes one site per tenant).
	"""
	errors = []
	seen_sites = {}
	for row in bindings:
		if not row.get("enabled", 1):
			continue
		name = row.get("credential")
		cred = credentials.get(name)
		if not cred:
			errors.append(f"Credential {name} does not exist.")
			continue
		problem = check_bindable(cred.get("tier"), cred.get("escalation_capable"), cred.get("revoked"))
		if problem:
			errors.append(f"{name}: {problem}")
		if tenant_scope:
			tenant_problem = tenant_scope(agent_tenant, cred)
			if tenant_problem:
				errors.append(f"{name}: {tenant_problem}")
		site = cred.get("site")
		if site in seen_sites and seen_sites[site] != name:
			errors.append(f"Only one credential per remote site can be bound to an agent ({site}).")
		seen_sites[site] = name
	return errors


def check_server_access(managed_credential, enabled_bound_credentials, cred, tenant_scope=None, agent_tenant=None):
	"""Gate for a managed MCP Server row, used by agent tool loading, skills and the permission hook.

	``managed_credential`` is the credential the server row belongs to (None for ordinary servers, which
	are not this module's business). Returns an error message or None.
	"""
	if not managed_credential:
		return None
	if not cred:
		return "The credential behind this server no longer exists."
	problem = check_bindable(cred.get("tier"), cred.get("escalation_capable"), cred.get("revoked"))
	if problem:
		return problem
	if managed_credential not in (enabled_bound_credentials or ()):
		return "This server belongs to a remote site credential that is not bound to this agent."
	if tenant_scope:
		return tenant_scope(agent_tenant, cred)
	return None
