"""Restricted trust boundary for untrusted declarative plugins (T08-PR11).

Trust levels on ``HUF Plugin``:

* ``Core`` - shipped by huf itself.
* ``Trusted App`` - registered from an installed Frappe app (``source == "app"``). Full trust by
  definition: the admin chose to ``bench get-app`` it, and app Python cannot be sandboxed.
* ``Declarative`` - anything else (upload, catalogue, git). Data only; enforced here:

1. ``manifest_violations`` / ``tool_data_violations`` reject ``function_path`` anywhere, code-running
   tool types (``FORBIDDEN_TOOL_TYPES``) and MCP servers with a local/command transport.
2. ``check_runtime_origin`` (called by ``invoke_http_operation``) blocks any ``HTTP Operation`` whose
   host is outside the origins a System Manager approved for the owning plugin. It reads the plugin
   row on every call, so a later edit of the tool's ``base_url`` cannot widen the boundary.
3. ``skill_violations``: skills may reference only tools the plugin owns plus the admin-approved
   ``huf_plugin_core_tool_allowlist`` (site config); ``skill_mcp_servers`` rows need approval.
4. ``approve_grants``: each requested capability / origin stays pending until approved one by one.
5. Seed updates from a declarative plugin may not loosen security fields: ``loaders`` raises
   ``BoundaryViolation`` instead of only warning (``_enforce_only_tighten`` strict mode).
6. ``harden_tool_data``: declarative write tools always get ``requires_confirmation=1``; an admin can
   still clear it on the tool afterwards (the seed snapshot keeps admin edits).
7. ``is_untrusted_source`` lets the prompt builder label untrusted skill text (flag only; the
   prompt-injection defence itself belongs to Track 04).

Remaining gap: Frappe apps stay full-trust; real sandboxing needs the Track 01 execution broker.
"""

from __future__ import annotations

import json
from urllib.parse import urlparse

import frappe
from frappe import _

TRUST_CORE = "Core"
TRUST_APP = "Trusted App"
TRUST_DECLARATIVE = "Declarative"
TRUST_LEVELS = (TRUST_CORE, TRUST_APP, TRUST_DECLARATIVE)

PLUGIN = "HUF Plugin"
TOOL_TAG_PREFIX = "plugin:"
CORE_TOOL_ALLOWLIST_KEY = "huf_plugin_core_tool_allowlist"
MCP_GRANT = "mcp_servers"

FORBIDDEN_TOOL_TYPES = frozenset({"App Provided", "Custom Function", "Code Execution", "Run Agent", "SSH", "Docker"})
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_LOCAL_MCP_TRANSPORTS = frozenset({"stdio", "command", "local"})
_LOCAL_MCP_KEYS = frozenset({"command", "args", "cwd"})


class BoundaryViolation(frappe.ValidationError):
	"""A declarative plugin tried to cross the restricted trust boundary."""


# --------------------------------------------------------------------------- trust


def trust_level_for(source: str | None, source_app: str | None = None) -> str:
	if source == "app":
		return TRUST_CORE if source_app == "huf" else TRUST_APP
	return TRUST_DECLARATIVE


def is_declarative(trust: str | None) -> bool:
	return trust == TRUST_DECLARATIVE


def plugin_trust(plugin_id: str | None) -> str | None:
	if not plugin_id:
		return None
	row = frappe.db.get_value(PLUGIN, plugin_id, ["trust_level", "source", "source_app"], as_dict=True)
	if not row:
		return None
	return row.trust_level or trust_level_for(row.source, row.source_app)


def plugin_id_from_tag(source_app: str | None) -> str | None:
	if source_app and source_app.startswith(TOOL_TAG_PREFIX):
		return source_app[len(TOOL_TAG_PREFIX):] or None
	return None


def is_untrusted_source(source_app: str | None) -> bool:
	"""True when a record came from a declarative plugin (prompt builders label such text)."""
	return is_declarative(plugin_trust(plugin_id_from_tag(source_app)))


# --------------------------------------------------------------------------- static validation


def _walk(value, path=""):
	yield path, value
	if isinstance(value, dict):
		for k, v in value.items():
			yield from _walk(v, f"{path}.{k}" if path else str(k))
	elif isinstance(value, list):
		for i, v in enumerate(value):
			yield from _walk(v, f"{path}[{i}]")


def _mcp_is_local(entry: dict) -> bool:
	transport = str(entry.get("transport_type") or entry.get("transport") or "").lower()
	return transport in _LOCAL_MCP_TRANSPORTS or bool(_LOCAL_MCP_KEYS & set(entry))


def tool_data_violations(data, path: str = "") -> list[str]:
	"""Code-running constructs anywhere in a payload (manifest, tool seed, descriptor)."""
	found = []
	for where, node in _walk(data, path):
		if not isinstance(node, dict):
			continue
		for key in node:
			if str(key) == "function_path" and node[key]:
				found.append(f"{where + '.' if where else ''}function_path: declarative plugins cannot run Python")
		types = node.get("types")
		if isinstance(types, str) and types in FORBIDDEN_TOOL_TYPES:
			found.append(f"{where or 'tool'}: tool type '{types}' is not allowed in a declarative plugin")
		if ("mcp_server" in node or "server_url" in node or "transport_type" in node) and _mcp_is_local(node):
			found.append(f"{where or 'mcp'}: local (stdio/command) MCP servers are not allowed")
	return found


def manifest_violations(manifest: dict) -> list[str]:
	issues = tool_data_violations(manifest)
	if (manifest or {}).get("type") == "frappe_app":
		issues.append("type: frappe_app plugins can only come from an installed Frappe app")
	if ((manifest or {}).get("provides") or {}).get("apps"):
		issues.append("provides.apps: HUF Apps are not allowed in a declarative plugin")
	return issues


def core_tool_allowlist() -> set[str]:
	raw = frappe.conf.get(CORE_TOOL_ALLOWLIST_KEY) or []
	if isinstance(raw, str):
		raw = [t.strip() for t in raw.split(",")]
	return {t for t in raw if t}


def skill_violations(skill: dict, owned_tools) -> tuple[list[str], bool]:
	"""(violations, needs_mcp_approval) for a skill payload from a declarative plugin."""
	allowed = set(owned_tools or ()) | core_tool_allowlist()
	issues = tool_data_violations(skill, "skill")
	for i, row in enumerate(skill.get("skill_tools") or []):
		tool = row.get("tool") if isinstance(row, dict) else row
		if tool and tool not in allowed:
			issues.append(f"skill.skill_tools[{i}]: tool '{tool}' is not owned by the plugin nor core-allowlisted")
	return issues, bool(skill.get("skill_mcp_servers"))


def enforce_manifest(manifest: dict, source: str, source_app: str | None = None) -> str:
	"""Validate a manifest for its trust level; returns the level or raises BoundaryViolation."""
	trust = trust_level_for(source, source_app)
	if is_declarative(trust) and (issues := manifest_violations(manifest)):
		raise BoundaryViolation("; ".join(issues))
	return trust


# --------------------------------------------------------------------------- hardening


def harden_tool_data(data: dict, trust: str | None) -> dict:
	"""Return tool seed data adjusted for the trust level (declarative: raise or tighten)."""
	if not is_declarative(trust):
		return data
	if issues := tool_data_violations(data):
		raise BoundaryViolation("; ".join(issues))
	out = dict(data)
	out["allowed_for_guest"] = 0
	method = str(out.get("http_method") or "").upper()
	if out.get("types") != "HTTP Operation" or method in WRITE_METHODS or not method:
		out["requires_confirmation"] = 1
	if out.get("types") == "HTTP Operation":
		out["is_outbound"] = 1
	return out


# --------------------------------------------------------------------------- grants


def _loads(raw) -> dict:
	if isinstance(raw, dict):
		return raw
	try:
		val = json.loads(raw or "{}")
	except ValueError:
		return {}
	return val if isinstance(val, dict) else {}


def requested_grants(plugin_doc) -> dict:
	manifest = _loads(plugin_doc.manifest)
	req = {k: list(v) for k, v in (manifest.get("capabilities_required") or {}).items() if isinstance(v, list)}
	for key, values in _loads(getattr(plugin_doc, "requested_grants", None)).items():
		if isinstance(values, list):
			req[key] = sorted(set(req.get(key) or []) | set(values))
	return req


def request_mcp_approval(plugin_id: str, servers) -> dict:
	"""Record MCP servers a declarative plugin's skill wants; the plugin waits for approval."""
	doc = frappe.get_doc(PLUGIN, plugin_id)
	extra = _loads(doc.requested_grants)
	extra[MCP_GRANT] = sorted(set(extra.get(MCP_GRANT) or []) | {s for s in servers or [] if s})
	doc.requested_grants = json.dumps(extra)
	updates = {"requested_grants": doc.requested_grants}
	if is_declarative(plugin_trust(plugin_id)) and pending_grants(doc):
		updates.update({"status": "Pending Approval", "status_message": "MCP servers require System Manager approval"})
	doc.db_set(updates)
	return pending_grants(doc)


def pending_grants(plugin_doc) -> dict:
	granted = _loads(plugin_doc.granted_capabilities)
	pending = {}
	for key, values in requested_grants(plugin_doc).items():
		missing = [v for v in values if v not in (granted.get(key) or [])]
		if missing:
			pending[key] = missing
	return pending


def approve_grants(plugin_id: str, grants: dict | str | None = None) -> dict:
	"""Approve requested capabilities/origins (all pending when ``grants`` is None).

	Only values the plugin requested can be granted; the plugin leaves ``Pending Approval`` once
	nothing requested is still pending.
	"""
	frappe.only_for("System Manager")
	doc = frappe.get_doc(PLUGIN, plugin_id)
	pending = pending_grants(doc)
	grants = pending if grants is None else _loads(grants)
	granted = _loads(doc.granted_capabilities)
	for key, values in grants.items():
		if not isinstance(values, list):
			frappe.throw(_("Grant for {0} must be a list").format(key))
		if extra := [v for v in values if v not in (pending.get(key) or []) and v not in (granted.get(key) or [])]:
			frappe.throw(_("{0} was not requested by the plugin: {1}").format(key, ", ".join(map(str, extra))), BoundaryViolation)
		granted[key] = sorted(set(granted.get(key) or []) | set(values))
	updates = {"granted_capabilities": json.dumps(granted)}
	doc.granted_capabilities = updates["granted_capabilities"]
	still = pending_grants(doc)
	if doc.status == "Pending Approval" and not still:
		updates.update({"status": "Installed", "status_message": ""})
	doc.db_set(updates)
	frappe.get_doc({
		"doctype": "Comment", "comment_type": "Info", "reference_doctype": PLUGIN, "reference_name": plugin_id,
		"content": f"grants approved by {frappe.session.user}: {json.dumps(grants, sort_keys=True)}",
	}).insert(ignore_permissions=True)
	return {"plugin_id": plugin_id, "status": doc.status if still else (updates.get("status") or doc.status), "pending": still}


@frappe.whitelist(methods=["POST"])
def approve_plugin_grants(plugin_id: str, grants: str | None = None) -> dict:
	return approve_grants(plugin_id, grants)


@frappe.whitelist()
def get_pending_grants(plugin_id: str) -> dict:
	frappe.only_for("System Manager")
	return pending_grants(frappe.get_doc(PLUGIN, plugin_id))


# --------------------------------------------------------------------------- runtime


def _origin_of(url: str) -> tuple[str, str, int] | None:
	p = urlparse(url or "")
	if p.scheme not in ("http", "https") or not p.hostname:
		return None
	return p.scheme, p.hostname.lower(), p.port or (443 if p.scheme == "https" else 80)


def origin_allowed(url: str, origins) -> bool:
	target = _origin_of(url)
	return bool(target) and any(_origin_of(o) == target for o in origins or [] if isinstance(o, str))


def check_runtime_origin(tool_doc, url: str) -> str | None:
	"""None when the call may proceed; otherwise a model-safe denial message."""
	pid = plugin_id_from_tag(getattr(tool_doc, "source_app", None))
	if not pid:
		return None
	row = frappe.db.get_value(
		PLUGIN, pid, ["trust_level", "source", "source_app", "status", "granted_capabilities"], as_dict=True
	)
	if not row:
		return f"Plugin '{pid}' that owns this tool is not installed."
	if not is_declarative(row.trust_level or trust_level_for(row.source, row.source_app)):
		return None
	if row.status != "Installed":
		return f"Plugin '{pid}' is {row.status or 'not active'}; its tools cannot run."
	if not origin_allowed(url, _loads(row.granted_capabilities).get("network_origins")):
		return "The request host is outside the origins approved for this plugin."
	return None
