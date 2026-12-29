"""Service users: least-privilege Huf Role presets for integrations and a one-call bootstrap of a user and API key.

An integration such as a channel builder used to need a System Manager user. The ``Channel Builder Service`` role
carries only the capabilities it needs, and ``create_service_user`` creates the user, the role assignment and the
API key in one step. The key's v1 scopes can only reduce what the user's role allows.

Reading people's identity (``GET /identity/users/{user}``) is opt-in: no default key scope carries ``identity:read``
and the builder preset no longer grants ``users.read_roles``. The ``Huf Identity Reader`` preset holds only that
capability, and a key made for it defaults to the ``identity:read`` scope alone.
"""

from __future__ import annotations

import json
import re

import frappe
from frappe import _
from frappe.utils import now_datetime

SERVICE_ROLE = "Channel Builder Service"
SERVICE_ROLE_DESCRIPTION = (
	"Service role for a channel builder. Manages WhatsApp channels, templates, Flows and broadcasts, "
	"replies to conversations, builds and publishes flows started from chat or by Data Table rows (not triggers on other documents or web requests), agents and data tables. "
	"Not an administrator."
)
SERVICE_ROLE_WEIGHT = 20
SERVICE_ROLE_CAPABILITIES = [
	"system.integrations.manage",
	"whatsapp.templates.manage",
	"whatsapp.flows.manage",
	"whatsapp.broadcasts.manage",
	"channels.reply",
	"channels.send_templates",
	"flows.use",
	"flows.create",
	"flows.manage",
	"flows.publish_chat",
	"flows.publish_records",
	"agent.use",
	"agent.create",
	"agent.edit",
	"data.tables.manage",
	"data.records.create",
	"data.records.view_all",
	"data.records.edit_all",
]
#: Granted by an earlier release; ``ensure_service_role`` takes it away again (the preset publishes chat flows only).
RETIRED_SERVICE_CAPABILITIES = ("flows.publish_sensitive",)

#: Opt-in identity reading: one capability, one scope. ``users.read_roles`` is no longer part of the builder preset;
#: a site created before keeps that row on its builder role (``ensure_service_role`` only adds), so its keys keep working.
KEPT_FROM_EARLIER = ("users.read_roles",)
IDENTITY_READER_ROLE = "Huf Identity Reader"
IDENTITY_READER_DESCRIPTION = (
	"Service role for an app that re-checks the people it signs in: reads one user's enabled state and the roles the "
	"site lists in huf_identity_readable_roles. Nothing else."
)
IDENTITY_READER_WEIGHT = 5
IDENTITY_READER_CAPABILITIES = ["users.read_roles"]
IDENTITY_READER_SCOPES = ["identity:read"]
#: Default key scopes per preset role; any other role gets ``DEFAULT_SERVICE_SCOPES``.
ROLE_DEFAULT_SCOPES = {IDENTITY_READER_ROLE: IDENTITY_READER_SCOPES}
DEFAULT_SERVICE_SCOPES = [
	"config:apply",
	"gateways:read",
	"flows:read",
	"runs:read",
	"events:read",
	"channels:reply",
]
SERVICE_EMAIL_DOMAIN = "service.huf"


#: The plain runner role: its DocPerms (create/read/write own Agent Run and Agent Conversation) are what the flow engine
#: needs to log a run's tool steps. The preset has no DocPerm of its own on those, so its users hold this role as well.
RUNNER_FRAPPE_ROLE = "Huf Gateway User"


def ensure_runner_role() -> None:
	"""Every user of the preset holds the runner Frappe role, so one service user can build a channel and run it (idempotent)."""
	if not frappe.db.exists("Role", RUNNER_FRAPPE_ROLE):
		return
	for user in frappe.get_all("Huf User Role", filters={"huf_role": SERVICE_ROLE, "enabled": 1}, pluck="user"):
		if frappe.db.exists("User", user) and not frappe.db.exists("Has Role", {"parent": user, "role": RUNNER_FRAPPE_ROLE}):
			frappe.get_doc("User", user).add_roles(RUNNER_FRAPPE_ROLE)


def ensure_service_role() -> None:
	"""Idempotent: the backing Frappe Roles and the preset Huf Roles (``Channel Builder Service``,
	``Huf Identity Reader``) with their capability rows."""
	_ensure_preset(SERVICE_ROLE, SERVICE_ROLE_DESCRIPTION, SERVICE_ROLE_WEIGHT, SERVICE_ROLE_CAPABILITIES,
		RETIRED_SERVICE_CAPABILITIES)
	_ensure_preset(IDENTITY_READER_ROLE, IDENTITY_READER_DESCRIPTION, IDENTITY_READER_WEIGHT, IDENTITY_READER_CAPABILITIES)
	ensure_runner_role()


def _ensure_preset(role: str, description: str, weight: int, capabilities: list[str], retired_caps=()) -> None:
	"""Create the preset with its own Frappe role, or add the capabilities it lacks (never removes others but ``retired_caps``)."""
	if not frappe.db.exists("Role", role):
		frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 0}).insert(ignore_permissions=True)
	if not frappe.db.exists("Huf Role", role):
		doc = frappe.get_doc(
			{
				"doctype": "Huf Role",
				"role_name": role,
				"description": description,
				"is_system_role": 1,
				"frappe_role": role,
				"role_weight": weight,
			}
		)
		for cap in capabilities:
			doc.append("permissions", {"capability": cap})
		doc.insert(ignore_permissions=True)
		return
	doc = frappe.get_doc("Huf Role", role)
	present = {row.capability for row in doc.permissions}
	missing = [cap for cap in capabilities if cap not in present]
	for cap in missing:
		doc.append("permissions", {"capability": cap})
	retired = [row for row in doc.permissions if row.capability in retired_caps]
	for row in retired:
		doc.remove(row)
	if missing or retired:
		doc.save(ignore_permissions=True)


def _as_list(value) -> list:
	if value is None or value == "":
		return []
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except ValueError:
			frappe.throw(_("Scopes must be a list."))
	if not isinstance(value, (list, tuple)):
		frappe.throw(_("Scopes must be a list."))
	return list(value)


def _service_email(name: str) -> str:
	name = (name or "").strip().lower()
	if "@" in name:
		return name
	slug = re.sub(r"[^a-z0-9]+", "-", name).strip("-")
	if not slug:
		frappe.throw(_("A name is required."))
	return f"{slug}@{SERVICE_EMAIL_DOMAIN}"


def _require_role_capabilities_held(huf_role: str) -> None:
	"""The caller cannot hand out a role that holds a capability the caller lacks."""
	from huf.permissions import has_capability

	wanted = frappe.get_all("Huf Role Permission", filters={"parent": huf_role, "parenttype": "Huf Role"}, pluck="capability")
	missing = [cap for cap in wanted if not has_capability(frappe.session.user, cap)]
	if missing:
		frappe.throw(
			_("You lack capabilities to assign this role: {0}").format(", ".join(sorted(missing))),
			frappe.PermissionError,
		)


MAX_KEY_RATE_PER_MINUTE = 6000


def _rate_limit(value) -> int | None:
	if value in (None, "", 0, "0"):
		return None
	try:
		rate = int(value)
	except (TypeError, ValueError):
		rate = -1
	if not 0 < rate <= MAX_KEY_RATE_PER_MINUTE:
		frappe.throw(_("rate_limit_per_minute must be between 1 and {0}.").format(MAX_KEY_RATE_PER_MINUTE))
	return rate


def create_service_user(name: str, huf_role: str, scopes=None, rate_limit_per_minute=None) -> dict:
	"""Create a service user with ``huf_role`` and one API key limited to ``scopes``. The key is returned once.

	Without ``scopes`` the key gets the preset's defaults (``ROLE_DEFAULT_SCOPES``, else ``DEFAULT_SERVICE_SCOPES``,
	which never include ``identity:read``).

	Returns ``{user, huf_role, api_key_id, api_key, scopes}``. Callers must hold ``users.manage``
	(checked by the whitelisted wrapper) and every capability of the role they assign.
	``rate_limit_per_minute`` sets the key's own API budget (empty: the default, 120), for a consumer that follows many sources.
	"""
	from huf.api.v1.scopes import ALLOWED_SCOPES
	from huf.huf.doctype.huf_api_key.huf_api_key import generate_key

	if not frappe.db.exists("Huf Role", huf_role):
		frappe.throw(_("Huf Role '{0}' does not exist.").format(huf_role))
	scope_list = _as_list(scopes) or list(ROLE_DEFAULT_SCOPES.get(huf_role, DEFAULT_SERVICE_SCOPES))
	unknown = sorted(set(scope_list) - ALLOWED_SCOPES)
	if unknown:
		frappe.throw(_("Unknown scope(s): {0}").format(", ".join(unknown)))
	_require_role_capabilities_held(huf_role)
	key_rate = _rate_limit(rate_limit_per_minute)

	email = _service_email(name)
	if frappe.db.exists("User", email):
		frappe.throw(_("A user named '{0}' already exists.").format(email))

	frappe.flags.huf_skip_default_roles = True  # the service role is the only Huf role this user gets
	try:
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": (name or email).split("@")[0],
				"send_welcome_email": 0,
				"user_type": "System User",
			}
		).insert(ignore_permissions=True)
	finally:
		frappe.flags.huf_skip_default_roles = False

	frappe.get_doc(
		{
			"doctype": "Huf User Role",
			"user": email,
			"huf_role": huf_role,
			"enabled": 1,
			"invited_by": frappe.session.user,
			"invited_on": now_datetime(),
		}
	).insert(ignore_permissions=True)
	if huf_role == SERVICE_ROLE:
		ensure_runner_role()

	key_id, raw_secret = generate_key()
	key = frappe.new_doc("Huf API Key")
	key.key_id = key_id
	key.label = f"Service key for {email}"
	key.scopes = json.dumps(scope_list)
	key.agent_restriction_mode = "all"
	key.restricted_agents = json.dumps([])
	key.status = "Active"
	if key_rate:
		key.rate_limit_per_minute = key_rate
	key._raw_secret = raw_secret
	key.owner = email
	key.insert(ignore_permissions=True)
	if key.owner != email:
		frappe.db.set_value("Huf API Key", key.name, "owner", email, update_modified=False)
	return {"user": email, "huf_role": huf_role, "api_key_id": key_id, "api_key": raw_secret, "scopes": scope_list}
