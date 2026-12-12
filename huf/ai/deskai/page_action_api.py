"""Approved registration of an installed Frappe UI island as a Desk Page.

Only a known island that the site already has (built and installed) can be
exposed. Nothing here creates an island or adds behaviour to one; that needs an
app-source build. The Page is a database record (``standard`` = No), so no files
are written into an app. Frappe's own Page rules apply: developer mode for a new
Page and Administrator for edits, surfaced as an explicit denied state.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai import action_claims, action_registry
from huf.ai.deskai.contracts import (
	VERSION,
	ContractError,
	user_message,
	validate_action,
	validate_context,
)
from huf.ai.deskai.settings_api import SETTINGS_DOCTYPE, _settings_payload

ACTION_KIND = "desk_page_register"
TARGET_DOCTYPE = "Module Def"
PAGE_DOCTYPE = "Page"
ARG_FIELDS = frozenset({"module", "page_name", "title", "island", "roles"})
PAGE_NAME = re.compile(r"^[a-z][a-z0-9-]{1,18}[a-z0-9]$")
FORBIDDEN_ROLES = frozenset({"Guest", "All"})
MAX_ROLES = 10
CONFIRM_PATHS = frozenset(
	f"{prefix}/method/{__name__}.confirm_desk_page" for prefix in ("/api", "/api/v1", "/api/v2")
)


@frappe.whitelist(methods=["POST"])
def check_desk_page_eligibility(module: str | None = None) -> dict[str, Any]:
	"""Report why Desk Page registration is unavailable, so the UI can show a denied state."""
	user = _session_user()
	denied = _denials(user, module if isinstance(module, str) and module else None)
	return {"version": VERSION, "eligible": not denied, "denied": denied}


@frappe.whitelist(methods=["POST"])
def propose_desk_page(payload: Any = None) -> dict[str, Any]:
	"""Review the exact Page that would be created and issue an approval without writing it."""
	try:
		_, action = _request(payload, confirming=False)
		generation = _require_policy()
		review = _review(action, for_update=False)
		approval_id = action_claims.issue_approval(_bind_review(action, review), policy_generation=generation)
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)
	return {"version": VERSION, "approval_id": approval_id, **review}


@frappe.whitelist(methods=["POST"])
def confirm_desk_page(payload: Any = None) -> dict[str, Any]:
	"""Claim the approval and create the reviewed Page in the same request transaction."""
	request = getattr(frappe.local, "request", None)
	if request is None or request.method != "POST" or request.path not in CONFIRM_PATHS:
		frappe.throw("Desk page confirmation requires its dedicated POST endpoint", frappe.PermissionError)

	try:
		data, action = _request(payload, confirming=True)
		generation = _require_policy()
		review = _review(action, for_update=True)
		action_claims.claim_approval(
			data["approval_id"], _bind_review(action, review), policy_generation=generation
		)
		with action_claims.recorded_outcome(data["approval_id"]):
			_create_page(review)
			verified = _verify_page(review)
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)
	return {"version": VERSION, **review, "status": "registered_verified", "verified": verified}


def _create_page(review: dict[str, Any]) -> None:
	doc = frappe.get_doc(
		{
			"doctype": PAGE_DOCTYPE,
			"page_name": review["page_name"],
			"title": review["title"],
			"module": review["module"],
			"standard": "No",
			"type": "Frappe UI",
			"island": review["island"],
			"roles": [{"role": role} for role in review["roles"]],
		}
	)
	try:
		# Normal permissions: Page.validate itself requires developer mode and Administrator.
		doc.insert()
	except (frappe.NameError, frappe.DuplicateEntryError) as exc:
		raise ContractError("A Desk route with that name already exists") from exc
	if doc.name != review["page_name"]:
		raise ContractError("Frappe renamed the Page; refusing to register an unreviewed route")


def _verify_page(review: dict[str, Any]) -> dict[str, Any]:
	"""Read the stored Page back and require exactly the reviewed island, module and roles."""
	page = frappe.get_doc(PAGE_DOCTYPE, review["page_name"])
	roles = sorted(row.role for row in page.roles)
	if (
		page.type != "Frappe UI"
		or page.island != review["island"]
		or page.module != review["module"]
		or roles != review["roles"]
	):
		raise ContractError("The stored Page does not match the reviewed registration")
	return {"route": review["route"], "island": page.island, "roles": roles}


def _request(payload: Any, *, confirming: bool) -> tuple[Mapping, dict[str, Any]]:
	user = _session_user()
	if isinstance(payload, str):
		try:
			payload = json.loads(payload)
		except json.JSONDecodeError as exc:
			raise ContractError("Desk page request must be valid JSON") from exc

	fields = {"version", "context", "action"}
	if confirming:
		fields.add("approval_id")
	if not isinstance(payload, Mapping) or set(payload) != fields:
		raise ContractError("Desk page request has missing or unrecognized fields")
	if type(payload["version"]) is not int or payload["version"] != VERSION:
		raise ContractError("unsupported contract version")

	context = validate_context(payload["context"])
	action = validate_action(payload["action"])
	if context["user"] != user or context["site"] != frappe.local.site:
		frappe.throw("DeskAI context does not match the current session", frappe.PermissionError)
	if action["kind"] != ACTION_KIND or action["target"]["doctype"] != TARGET_DOCTYPE:
		raise ContractError("unsupported Desk page action or target")
	if (
		context["doctype"] != TARGET_DOCTYPE
		or context["docname"] != action["target"]["docname"]
		or context["context_id"] != action["context_id"]
		or context["modified"] != action["expected_revision"]
	):
		raise ContractError("Desk page action does not match the reviewed context")
	args = action["args"]
	if set(args) != ARG_FIELDS:
		raise ContractError("Desk page action has missing or unrecognized arguments")
	if args["module"] != action["target"]["docname"]:
		raise ContractError("Desk page module must match the action target")
	for field in ("module", "page_name", "title", "island"):
		if not isinstance(args[field], str) or not args[field].strip():
			raise ContractError(f"Desk page {field} must be a non-empty string")
	if not PAGE_NAME.match(args["page_name"]):
		raise ContractError("Desk page name must be 3-20 lowercase letters, digits or hyphens")
	roles = args["roles"]
	if not isinstance(roles, list) or not 1 <= len(roles) <= MAX_ROLES:
		raise ContractError(f"Desk page needs between 1 and {MAX_ROLES} explicit roles")
	if any(not isinstance(role, str) or not role.strip() for role in roles) or len(set(roles)) != len(roles):
		raise ContractError("Desk page roles must be unique, non-empty strings")
	return payload, action


def _session_user() -> str:
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	return user


def _denials(user: str, module: str | None) -> list[dict[str, str]]:
	"""Machine-readable reasons the current user cannot register a Desk Page."""
	denied = []
	if not frappe.conf.get("developer_mode"):
		denied.append(
			{"code": "developer_mode_off", "message": "Desk pages can only be created in developer mode"}
		)
	if user != "Administrator":
		denied.append(
			{"code": "administrator_required", "message": "Only Administrator can create Desk pages"}
		)
	if not frappe.has_permission(PAGE_DOCTYPE, "create"):
		denied.append({"code": "page_create_denied", "message": "You are not permitted to create Desk pages"})
	if module is not None:
		denied.extend(_module_denials(user, module))
	return denied


def _module_denials(user: str, module: str) -> list[dict[str, str]]:
	if not frappe.db.exists("Module Def", module):
		return [{"code": "module_unknown", "message": f"Module {module} does not exist"}]
	app = frappe.db.get_value("Module Def", module, "app_name")
	if app not in frappe.get_installed_apps():
		return [{"code": "module_app_missing", "message": f"The app for module {module} is not installed"}]
	if user != "Administrator" and module in frappe.get_cached_doc("User", user).get_blocked_modules():
		return [{"code": "module_blocked", "message": f"Module {module} is not available to you"}]
	return []


def _require_policy() -> int:
	frappe.db.get_value("DocType", SETTINGS_DOCTYPE, "name", for_update=True)
	settings = frappe.get_doc(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE, for_update=True)
	if settings.cutover_status != "Suppression Verified" and (
		settings.cutover_status != "Not Required" or frappe.db.exists("DocType", "DeskAI Settings")
	):
		frappe.throw("DeskAI legacy launcher cutover is not verified", frappe.ValidationError)
	policy = _settings_payload(settings)
	allowed_actions = policy["allowed_actions"]
	if not policy["enabled"] or not isinstance(allowed_actions, list) or ACTION_KIND not in allowed_actions:
		frappe.throw("DeskAI Desk page registration is disabled", frappe.PermissionError)
	return int(settings.policy_generation or 0)


def _review(action: dict[str, Any], *, for_update: bool) -> dict[str, Any]:
	args = action["args"]
	module = args["module"]
	user = _session_user()
	denied = _denials(user, module)
	if denied:
		frappe.throw("; ".join(item["message"] for item in denied), frappe.PermissionError)
	module_doc = frappe.get_doc(TARGET_DOCTYPE, module, for_update=for_update)
	module_doc.check_permission("read")
	frappe.has_permission(PAGE_DOCTYPE, "create", throw=True)

	revision = str(module_doc.modified)
	if action["expected_revision"] != revision:
		frappe.throw("The module changed. Review the current registration.", frappe.TimestampMismatchError)
	if frappe.db.exists(PAGE_DOCTYPE, args["page_name"]):
		raise ContractError("A Desk page with that name already exists")
	_require_free_route(args["page_name"])
	island_js = _require_island(args["island"])
	roles = _require_roles(args["roles"])
	return {
		"module": module,
		"module_revision": revision,
		"page_name": args["page_name"],
		"title": args["title"],
		"island": args["island"],
		"island_js": island_js,
		"roles": roles,
		"route": f"/app/{args['page_name']}",
	}


def _require_free_route(page_name: str) -> None:
	from frappe.desk.utils import validate_route_conflict

	try:
		validate_route_conflict(PAGE_DOCTYPE, page_name)
	except frappe.NameError as exc:
		raise ContractError("That Desk route is already taken by a Page, Workspace or DocType") from exc


def _require_island(island: str) -> str:
	from frappe.utils import get_assets_json
	from frappe.utils.island import ISLAND_JS_SUFFIX, PAGE_ISLAND_INFIX, get_ui_islands

	if f".{PAGE_ISLAND_INFIX}." in island:
		raise ContractError("A page's own island cannot be registered under another Desk page")
	if island not in get_ui_islands():
		raise ContractError(f'Island "{island}" is not installed on this site')
	url = get_assets_json().get(island + ISLAND_JS_SUFFIX)
	if not url:
		raise ContractError(f'Island "{island}" has no built asset')
	return url


def _require_roles(roles: list[str]) -> list[str]:
	for role in roles:
		if role in FORBIDDEN_ROLES:
			raise ContractError(f"Role {role} cannot be used to restrict a Desk page")
		if not frappe.db.exists("Role", role) or frappe.db.get_value("Role", role, "disabled"):
			raise ContractError(f"Role {role} does not exist or is disabled")
	return sorted(roles)


def _bind_review(action: dict[str, Any], review: dict[str, Any]) -> dict[str, Any]:
	# Bind the server-read module revision, island asset and role set to the approval.
	return {**action, "args": review}


# The kind is metadata only; the dedicated confirmation route above is the sole executor.
if ACTION_KIND not in action_registry.kinds():
	action_registry.register(ACTION_KIND, f"{__name__}.confirm_desk_page", ACTION_KIND, True)
