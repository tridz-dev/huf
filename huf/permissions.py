"""
huf/permissions.py

Huf capability-based permission layer.

Mental model
------------
  Huf Role  →  set of capabilities  (e.g. "agent.create", "flows.use")
  Huf User Role  →  user gets one Huf Role
  Frappe Role  →  real DocType-level enforcement underneath

Public API
----------
  has_capability(user, capability) -> bool
  get_user_capabilities(user)      -> list[str]
  get_user_huf_role(user)          -> str | None
  check_app_permission()           -> bool          (Frappe add_to_apps_screen hook)
  get_me()                         -> dict          (whitelisted API for frontend)
"""

from typing import Any

import frappe
from frappe import _

# ---------------------------------------------------------------------------
# Capability catalogue
# Every capability Huf understands is declared here.
# The value is a human-readable label used in the Roles UI.
# ---------------------------------------------------------------------------

CAPABILITIES: dict[str, str] = {
	# --- Agents ---
	"agent.use": "Use Agents",
	"agent.create": "Create Agents",
	"agent.edit": "Edit Agents",
	"agent.delete": "Delete Agents",
	"agent.view_all": "View All Agents",
	"agent.model.override": "Override The Model On Agents",
	# --- Chat ---
	"chat.use": "Use Chat",
	"chat.view_own": "View Own Conversations",
	"chat.view_all": "View All Conversations",
	# --- Knowledge ---
	"knowledge.use": "Use Knowledge",
	"knowledge.create": "Create Knowledge",
	"knowledge.manage": "Manage Knowledge",
	# --- Tools ---
	"tools.use": "Use Tools",
	"tools.create": "Create Tools",
	"tools.manage": "Manage Tools",
	# --- Flows ---
	"flows.use": "Use Flows",
	"flows.create": "Create Flows",
	"flows.manage": "Manage Flows",
	"flows.publish_sensitive": "Publish Flows With Document Triggers Or Web Requests",
	"flows.publish_chat": "Publish Flows Started From Chat Messages", "flows.publish_records": "Publish Flows Started By Data Table Rows",
	"flows.execute_code": "Add And Publish Flows That Run Code",
	# --- System ---
	"system.providers.manage": "Manage AI Providers",
	"system.models.manage": "Manage AI Models",
	"system.mcp.manage": "Manage MCP Servers",
	"system.integrations.manage": "Manage Integrations",
	"system.settings.manage": "Manage Settings",
	# --- Data ---
	"data.tables.manage": "Manage Data Tables",
	"data.records.create": "Create Data Records",
	"data.records.view_own": "View Own Data Records",
	"data.records.view_all": "View All Data Records",
	"data.records.edit_own": "Edit/Delete Own Data Records",
	"data.records.edit_all": "Edit/Delete Any Data Record",
	# --- Users & Roles ---
	"users.invite": "Invite Users",
	"users.manage": "Manage Users", "users.read_roles": "Read Users' Enabled State And Readable Roles",
	"roles.manage": "Manage Roles",
	# --- Code Execution ---
	"execution_profile.manage": "Manage Execution Profiles",
	"runtime_pool.manage": "Manage Runtime Pools",
	"runner.manage": "Manage Runners and Runner Tokens",
	"executor.manage": "Manage Executors (own entries)",
	"network_access_policy.manage": "Manage Network Access Policies",
	"workspace.manage": "Manage Workspaces and Bindings",
	"execution.approve": "Approve Code Executions",
	"code_execution.run": "Run Code Execution Tool",
	# --- SSH Execution ---
	"ssh_connection.manage": "Manage SSH Connections",
	"ssh.run": "Run SSH Tool",
	"ssh.approve": "Approve SSH Executions",
	# --- Docker Execution ---
	"docker.run": "Run Docker Execution Tool",
	# --- Channels ---
	"channels.reply": "Reply to Channel Conversations", "channels.send_templates": "Send WhatsApp Templates From Gateways They May Write",
	# --- WhatsApp ---
	"whatsapp.templates.manage": "Create And Edit WhatsApp Templates",
	"whatsapp.broadcasts.manage": "Create And Schedule WhatsApp Broadcasts",
	"whatsapp.flows.manage": "Manage WhatsApp Flows",
	"whatsapp.commerce.manage": "Manage WhatsApp Commerce Payments And Templates",
	# --- Subscription CLI Runtimes ---
	"subscription_runtime.manage": "Manage Subscription Runtimes",
	"subscription_runtime.use": "Use Subscription Runtimes",
	# --- Developer Platform ---
	"developer.access": "Access Developer Platform",
	"developer.keys.manage": "Manage Developer API Keys",
	# --- Decision Runtime ---
	"decision.admin": "Administer Decision Runtime",
	"decision.author": "Author Decision Policies",
	"decision.run": "Run Decisions",
	# --- Evaluations ---
	"evals.read": "View Evaluation Datasets",
	"evals.write": "Edit Evaluation Datasets",
	"evals.run": "Run Evaluations",
	"evals.override": "Override Failed Evaluation Gates",
}

# Capabilities an installed app may grant to one of its own Frappe roles through the ``huf_role_capabilities`` hook
# ({"<Frappe Role>": ["<capability>", ...]}). Only these narrow WhatsApp authoring capabilities can be granted this way:
# an app never hands out admin, agent, workflow-builder or code capabilities, and sends still pass every pre-send hook.
APP_GRANTABLE_CAPABILITIES: frozenset[str] = frozenset(
	{"whatsapp.templates.manage", "whatsapp.broadcasts.manage", "whatsapp.flows.manage", "whatsapp.commerce.manage"}
)

# Capabilities granted to each default Huf Role.
# Used during installation to seed Huf Role Permission child rows.
DEFAULT_ROLE_CAPABILITIES: dict[str, list[str]] = {
	"Huf Admin": list(CAPABILITIES.keys()),  # everything
	"Huf Manager": [
		"executor.manage",
		"agent.use",
		"agent.create",
		"agent.edit",
		"agent.delete",
		"agent.view_all",
		"chat.use",
		"chat.view_own",
		"chat.view_all",
		"knowledge.use",
		"knowledge.create",
		"knowledge.manage",
		"tools.use",
		"tools.create",
		"tools.manage",
		"flows.use",
		"flows.create",
		"flows.manage",
		"flows.publish_sensitive",
		"data.tables.manage",
		"data.records.create",
		"data.records.view_all",
		"data.records.edit_all",
		"execution_profile.manage",
		"runtime_pool.manage",
		"network_access_policy.manage",
		"workspace.manage",
		"execution.approve",
		"code_execution.run",
		"ssh_connection.manage",
		"ssh.run",
		"ssh.approve",
		"docker.run",
		"subscription_runtime.manage",
		"subscription_runtime.use",
		"developer.access",
		"developer.keys.manage",
		"decision.admin",
		"decision.author",
		"decision.run",
		"evals.read",
		"evals.write",
		"evals.run",
	],
	"Huf User": [
		"agent.use",
		"chat.use",
		"chat.view_own",
		"knowledge.use",
		"tools.use",
		"flows.use",
		"data.records.create",
		"data.records.view_all",
		"data.records.edit_own",
		"code_execution.run",
		"ssh.run",
		"subscription_runtime.use",
		"developer.access",
		"developer.keys.manage",
		"decision.run",
	],
	"Huf Viewer": [
		"agent.use",
		"chat.view_own",
		"data.records.view_own",
	],
	# Least-privilege service role for gateway execution users. Deliberately
	# NOT a superset of Huf User: no agent.create, no developer.keys.manage,
	# no ssh.run, no code_execution.run. It only lets the user run agents.
	"Huf Gateway User": ["agent.use"],
}

# Which Frappe Role backs each Huf Role.
# Huf Admin reuses the existing System Manager role.
HUF_ROLE_FRAPPE_ROLE_MAP: dict[str, str] = {
	"Huf Admin": "System Manager",
	"Huf Manager": "Huf Manager",
	"Huf User": "Huf User",
	"Huf Viewer": "Huf Viewer",
	"Huf Gateway User": "Huf Gateway User",
}

# Every Frappe System User gets the gateway role by default; no Huf role by default (System Managers are Huf Admin already) (see huf_user_role.ensure_default_huf_roles):
# the Huf role they start with, and the gateway role so they can be a channel's Run as user.
# Nobody is ever given Huf Admin (which is Frappe's System Manager) automatically.
DEFAULT_SYSTEM_USER_HUF_ROLE = "Huf Manager"
GATEWAY_FRAPPE_ROLE = "Huf Gateway User"

# Standard Frappe role constants.
# Prefer these over string literals so renames/customizations are localized.
SYSTEM_MANAGER = "System Manager"
ADMINISTRATOR = "Administrator"
GUEST = "Guest"
ALL_ROLES = "All"

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_CACHE_KEY_PREFIX = "huf_user_capabilities"


def _cache_key(user: str) -> str:
	return f"{_CACHE_KEY_PREFIX}::{user}"


def _bust_cache(user: str) -> None:
	frappe.cache().delete_value(_cache_key(user))


def _is_system_manager(user: str) -> bool:
	return SYSTEM_MANAGER in frappe.get_roles(user)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def get_user_huf_role(user: str | None = None) -> str | None:
	"""Return the user's Huf Role name, or None if they have no Huf role."""
	if not user:
		user = frappe.session.user

	if user == ADMINISTRATOR or _is_system_manager(user):
		return "Huf Admin"

	# Stored row and native Frappe roles UNION: the highest-ranked role wins, so a
	# stored low-privilege row (e.g. the default Huf Gateway User) never hides a
	# higher native role such as Huf Admin or Huf Manager.
	candidates = _huf_role_candidates(user)
	if not candidates:
		return None
	rank = ["Huf Admin", "Huf Manager", "Huf User", "Huf Viewer", "Huf Gateway User"]

	def _rank(role: str) -> int:
		if role in rank:
			return rank.index(role)
		# A custom Huf Role ranks as the built-in Frappe role it maps to, so the native role that
		# assignment always grants alongside it does not hide it. One that maps to no built-in role is
		# an explicit admin assignment and is not outranked by any native role.
		mapped = frappe.db.get_value("Huf Role", role, "frappe_role")
		return rank.index(mapped) if mapped in rank else -1

	# On a tie the stored assignment (first candidate) wins: min() keeps the first minimum.
	return min(candidates, key=_rank)


def _huf_role_candidates(user: str) -> list[str]:
	"""Every Huf role the user holds: the stored Huf User Role row plus the native Frappe Huf roles."""
	candidates = []
	stored = frappe.db.get_value(
		"Huf User Role",
		{"user": user, "enabled": 1},
		"huf_role",
	)
	if stored:
		candidates.append(stored)
	user_roles = frappe.get_roles(user)
	# The Frappe role "Huf Admin" alone (without System Manager) maps to the Huf Manager
	# capability set: a role name must never grant more than DocType permissions back.
	if "Huf Manager" in user_roles or "Huf Admin" in user_roles:
		candidates.append("Huf Manager")
	if "Huf User" in user_roles:
		candidates.append("Huf User")
	if "Huf Viewer" in user_roles:
		candidates.append("Huf Viewer")
	if "Huf Gateway User" in user_roles:
		candidates.append("Huf Gateway User")
	return candidates


def get_user_capabilities(user: str | None = None) -> list[str]:
	"""
	Return the full list of capability strings for *user*.

	Result is cached per request (frappe.local.cache) so repeated
	calls within one request are free.
	"""
	if not user:
		user = frappe.session.user

	# Administrator / System Manager get every capability.
	if user == ADMINISTRATOR or _is_system_manager(user):
		return list(CAPABILITIES.keys())

	cached = frappe.cache().get_value(_cache_key(user))
	if cached is not None:
		return cached

	# Capabilities are the union over every Huf role held, so a custom stored role that adds a capability
	# (for example flows.execute_code) is never hidden by a higher-ranked native role.
	huf_roles = _huf_role_candidates(user)
	granted = app_granted_capabilities(frappe.get_roles(user), frappe.get_hooks("huf_role_capabilities"))
	if not huf_roles:
		result: list[str] = list(granted)
		frappe.cache().set_value(_cache_key(user), result, expires_in_sec=300)
		return result

	rows = frappe.get_all(
		"Huf Role Permission",
		filters={"parent": ["in", huf_roles]},
		fields=["capability"],
		# Capability lookup must read its own permission table without requiring the caller to hold role-permission read rights.
		ignore_permissions=True,
	)
	result = list(dict.fromkeys([*(r.capability for r in rows if r.capability in CAPABILITIES), *granted]))
	frappe.cache().set_value(_cache_key(user), result, expires_in_sec=300)
	return result


def app_granted_capabilities(user_roles: Any, hook: Any) -> list[str]:
	"""Pure. The APP_GRANTABLE_CAPABILITIES that ``huf_role_capabilities`` hook entries grant to any of ``user_roles``.

	``hook`` is the merged hook value: {role: [capability, ...]} (Frappe merges each app's dict, values become lists).
	Anything outside APP_GRANTABLE_CAPABILITIES is ignored.
	"""
	if not isinstance(hook, dict):
		return []
	roles = set(user_roles or [])
	out: list[str] = []
	for role, caps in hook.items():
		if role not in roles:
			continue
		flat = []
		for cap in caps if isinstance(caps, list | tuple | set) else [caps]:
			flat.extend(cap if isinstance(cap, list | tuple) else [cap])
		out.extend(c for c in flat if c in APP_GRANTABLE_CAPABILITIES and c not in out)
	return out


def has_capability(user: str | None, capability: str) -> bool:
	"""
	Central capability check.

	Usage::

	    from huf.permissions import has_capability
	    if not has_capability(frappe.session.user, "agent.create"):
	        frappe.throw(_("Not permitted"), frappe.PermissionError)
	"""
	if not user:
		user = frappe.session.user
	return capability in get_user_capabilities(user)


def is_gateway_admin(user: str | None = None) -> bool:
	"""
	Single authority for Gateway access-entry administration (list, approve, revoke).

	True for Administrator, System Manager, any user whose Huf Role is
	``Huf Admin`` and anyone holding ``system.integrations.manage``.
	"""
	if not user:
		user = frappe.session.user
	if user == ADMINISTRATOR or _is_system_manager(user):
		return True
	if get_user_huf_role(user) == "Huf Admin":
		return True
	return has_capability(user, "system.integrations.manage")


# ---------------------------------------------------------------------------
# Frappe app-screen hook
# ---------------------------------------------------------------------------


def check_app_permission() -> bool:
	"""
	Frappe hook: controls whether the Huf tile appears in the Apps page.

	Allows access if the user:
	  - is Administrator, OR
	  - has System Manager role, OR
	  - has an active Huf User Role record.
	"""
	user = frappe.session.user

	if user == "Administrator":
		return True

	if _is_system_manager(user):
		return True

	return bool(get_user_huf_role(user))


# ---------------------------------------------------------------------------
# Whitelisted API endpoint — consumed by the React frontend
# ---------------------------------------------------------------------------


@frappe.whitelist()
def get_me() -> dict:
	"""
	GET /api/method/huf.permissions.get_me

	Returns the current user's identity, Huf role, and capability list.
	The React app calls this once on load to drive module visibility.

	Response shape::

	    {
	      "user": "jane@example.com",
	      "full_name": "Jane Doe",
	      "huf_role": "Huf Manager",
	      "capabilities": ["agent.use", "agent.create", ...]
	    }
	"""
	user = frappe.session.user
	full_name = frappe.db.get_value("User", user, "full_name") or user

	capabilities, withheld = _split_capabilities_by_what_the_server_honours(user)
	return {
		"user": user,
		"full_name": full_name,
		"huf_role": get_user_huf_role(user),
		"capabilities": capabilities,
		# Granted by the Huf Role but not usable: the user's Frappe roles cannot write Flow Definition. The screens say so
		# instead of leaving the person to wonder why a "Manage flows" role shows no editing buttons.
		"withheld_capabilities": withheld,
		# Create / write / delete rights that come from DocType role permissions rather than a Huf capability.
		"doc_permissions": _doc_permissions(user),
	}


# DocTypes whose create / write / delete buttons the screens show or hide from the user's own DocType permissions.
UI_GATED_DOCTYPES = (
	"Agent Prompt",
	"Agent Summary Prompt",
	"Skill",
	"Automation",
	"Meeting",
	"Knowledge Source",
	"Memory Policy",
	"MCP Server",
	"AI Provider",
	"AI Model",
	"Integration Settings",
	"Integration Service",
	"Gateway",
)


def _doc_permissions(user: str) -> dict:
	return {
		doctype: {ptype: bool(frappe.has_permission(doctype, ptype, user=user)) for ptype in ("create", "write", "delete")}
		for doctype in UI_GATED_DOCTYPES
	}


def _split_capabilities_by_what_the_server_honours(user: str) -> tuple[list[str], list[str]]:
	"""(capabilities the screens act on, capabilities the Huf Role grants that the server would refuse).

	A Huf Role can grant flows.create / flows.manage to someone whose Frappe roles cannot write Flow Definition (the Huf Role's
	`frappe_role` decides that); the server would refuse every save, so the screens must show those users view-only."""
	capabilities = list(get_user_capabilities(user))
	withheld: list[str] = []
	for capability, ptype in (("flows.create", "create"), ("flows.manage", "write")):
		if capability in capabilities and not frappe.has_permission("Flow Definition", ptype, user=user):
			capabilities.remove(capability)
			withheld.append(capability)
	return capabilities, withheld


def _capabilities_the_server_honours(user: str) -> list[str]:
	return _split_capabilities_by_what_the_server_honours(user)[0]


def can_read_file(file_doc) -> bool:
	"""Read check for a File that cannot be short-circuited by another app.

	``has_controller_permissions`` lets the last-registered ``has_permission``
	hook for File return a conclusive True, which skips Frappe's own File
	controller (owner / share / attached-doc rules). An installed app that
	returns True ("no opinion") instead of None therefore turns every private
	File into one any role-permitted user can read. Always also require
	Frappe's File controller to agree.
	"""
	from frappe.core.doctype.file.file import has_permission as file_controller_permission

	return bool(
		frappe.has_permission("File", "read", doc=file_doc)
		and file_controller_permission(file_doc, "read", user=frappe.session.user)
	)
