"""Authenticated proposal and confirmation for creating one Page Builder Web Page.

The action turns an existing Web Template plus declared values into a Web Page.
It never accepts scripts, styles, raw HTML or Jinja: only the template's declared
fields are filled, with strictly typed values, and every other Web Page code field
stays empty. Publication is an explicit argument bound into the approval.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import hashlib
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

ACTION_KIND = "web_page_create"
TARGET_DOCTYPE = "Web Template"
PAGE_DOCTYPE = "Web Page"
ARG_FIELDS = frozenset({"title", "route", "published", "values"})
TEMPLATE_TYPES = frozenset({"Section", "Component"})
MAX_TITLE = 140
MAX_ROUTE = 140
MAX_VALUES_BYTES = 20_000
TEXT_LIMITS = {"Data": 255, "Small Text": 1000, "Text": 5000, "Markdown Editor": 5000, "Link": 140}
BREAK_FIELDS = frozenset({"Section Break", "Column Break", "Table Break"})
ROUTE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*(/[a-z0-9][a-z0-9_-]*)*$")
RESERVED_ROUTES = frozenset(
	{"api", "app", "assets", "desk", "files", "login", "method", "private", "socket.io", "update-password"}
)
# Anything that could open markup, a Jinja expression or a script URL in a rendered value.
UNSAFE_TEXT = re.compile(r"[<>]|\{\{|\{%|\{#|javascript:|data:text", re.IGNORECASE)
SCRIPT_TAG = re.compile(r"<\s*script", re.IGNORECASE)
CONFIRM_PATHS = frozenset(
	f"{prefix}/method/{__name__}.confirm_web_page_create" for prefix in ("/api", "/api/v1", "/api/v2")
)


@frappe.whitelist(methods=["POST"])
def propose_web_page_create(payload: Any = None) -> dict[str, Any]:
	"""Review one Web Page creation and issue an approval without writing a page."""
	try:
		_, action = _request(payload, confirming=False)
		generation = _require_policy()
		_, review = _review(action, for_update=False)
		approval_id = action_claims.issue_approval(_bind_review(action, review), policy_generation=generation)
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)
	return {"version": VERSION, "approval_id": approval_id, **review}


@frappe.whitelist(methods=["POST"])
def confirm_web_page_create(payload: Any = None) -> dict[str, Any]:
	"""Claim a human-reviewed proposal and create the page in the same transaction."""
	_require_confirmation_request()
	try:
		data, action = _request(payload, confirming=True)
		generation = _require_policy()
		_, review = _review(action, for_update=True)
		action_claims.claim_approval(
			data["approval_id"], _bind_review(action, review), policy_generation=generation
		)
		with action_claims.recorded_outcome(data["approval_id"]):
			page = _create_page(review)
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)
	return {
		"version": VERSION,
		**review,
		"page_name": page.name,
		"status": "created_published" if review["published"] else "created_unpublished",
	}


def _require_confirmation_request() -> None:
	request = getattr(frappe.local, "request", None)
	if request is None or request.method != "POST" or request.path not in CONFIRM_PATHS:
		frappe.throw("Web page confirmation requires its dedicated POST endpoint", frappe.PermissionError)


def _request(payload: Any, *, confirming: bool) -> tuple[Mapping, dict[str, Any]]:
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	if isinstance(payload, str):
		try:
			payload = json.loads(payload)
		except json.JSONDecodeError as exc:
			raise ContractError("Web page request must be valid JSON") from exc

	fields = {"version", "context", "action"}
	if confirming:
		fields.add("approval_id")
	if not isinstance(payload, Mapping) or set(payload) != fields:
		raise ContractError("Web page request has missing or unrecognized fields")
	if type(payload["version"]) is not int or payload["version"] != VERSION:
		raise ContractError("unsupported contract version")

	context = validate_context(payload["context"])
	action = validate_action(payload["action"])
	if context["user"] != user or context["site"] != frappe.local.site:
		frappe.throw("DeskAI context does not match the current session", frappe.PermissionError)
	if action["kind"] != ACTION_KIND or action["target"]["doctype"] != TARGET_DOCTYPE:
		raise ContractError("unsupported Web Page action or target")
	if (
		context["doctype"] != TARGET_DOCTYPE
		or context["docname"] != action["target"]["docname"]
		or context["context_id"] != action["context_id"]
		or context["modified"] != action["expected_revision"]
	):
		raise ContractError("Web Page action does not match the reviewed context")
	args = action["args"]
	if set(args) != ARG_FIELDS:
		raise ContractError("Web Page action has missing or unrecognized arguments")
	if type(args["published"]) is not bool:
		raise ContractError("published must be an explicit boolean")
	if not isinstance(args["values"], Mapping):
		raise ContractError("values must be an object")
	return payload, action


def _require_policy() -> int:
	# Serialize against settings writes, even when the singleton has no saved values.
	frappe.db.get_value("DocType", SETTINGS_DOCTYPE, "name", for_update=True)
	settings = frappe.get_doc(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE, for_update=True)
	if settings.cutover_status != "Suppression Verified" and (
		settings.cutover_status != "Not Required" or frappe.db.exists("DocType", "DeskAI Settings")
	):
		frappe.throw("DeskAI legacy launcher cutover is not verified", frappe.ValidationError)
	policy = _settings_payload(settings)
	allowed_actions = policy["allowed_actions"]
	if not policy["enabled"] or not isinstance(allowed_actions, list) or ACTION_KIND not in allowed_actions:
		frappe.throw("DeskAI Web Page creation is disabled", frappe.PermissionError)
	return int(settings.policy_generation or 0)


def _review(action: dict[str, Any], *, for_update: bool) -> tuple[Any, dict[str, Any]]:
	frappe.has_permission(PAGE_DOCTYPE, "create", throw=True)
	template = frappe.get_doc(TARGET_DOCTYPE, action["target"]["docname"], for_update=for_update)
	# Web Template grants no Website Manager access, yet Web Page rendering reads it without a
	# permission check, so Web Page create is the gate. Only declared fields are used.
	revision = str(template.modified)
	if action["expected_revision"] != revision:
		frappe.throw("The Web Template changed. Review the current template.", frappe.TimestampMismatchError)
	if template.type not in TEMPLATE_TYPES:
		raise ContractError("Only Section and Component Web Templates can build a page")
	_require_script_free(template)

	args = action["args"]
	title = _title(args["title"])
	route = _route(args["route"])
	values = _values(template, args["values"])
	return template, {
		"template": template.name,
		"template_revision": revision,
		"title": title,
		"route": route,
		"published": args["published"],
		"values": values,
		"values_sha256": _digest(values),
	}


def _bind_review(action: dict[str, Any], review: dict[str, Any]) -> dict[str, Any]:
	# Bind the normalized values and server-read template revision, not the raw request.
	return {**action, "args": review}


def _require_script_free(template: Any) -> None:
	try:
		source = template.get_template(bool(template.standard)) or ""
	except OSError as exc:
		raise ContractError("The Web Template source could not be read") from exc
	if SCRIPT_TAG.search(source):
		raise ContractError("Web Templates that contain scripts are not supported")


def _title(value: Any) -> str:
	if not isinstance(value, str) or not value.strip() or len(value.strip()) > MAX_TITLE:
		raise ContractError(f"title must be 1-{MAX_TITLE} characters")
	value = value.strip()
	if UNSAFE_TEXT.search(value):
		raise ContractError("title must be plain text")
	return value


def _route(value: Any) -> str:
	if not isinstance(value, str) or not value or len(value) > MAX_ROUTE or not ROUTE_PATTERN.match(value):
		raise ContractError("route must be lowercase letters, digits, '-', '_' and single '/' separators")
	if value.split("/", 1)[0] in RESERVED_ROUTES:
		raise ContractError("route uses a reserved prefix")
	if frappe.db.exists(PAGE_DOCTYPE, {"route": value}):
		raise ContractError("a Web Page already uses this route")
	return value


def _values(template: Any, raw: Mapping[str, Any]) -> dict[str, Any]:
	declared = {field.fieldname: field for field in template.fields if field.fieldtype not in BREAK_FIELDS}
	unknown = set(raw) - set(declared)
	if unknown:
		raise ContractError(f"values has undeclared fields: {', '.join(sorted(map(str, unknown)))}")
	values: dict[str, Any] = {}
	for name, field in declared.items():
		if name not in raw or raw[name] in (None, ""):
			if field.reqd:
				raise ContractError(f"value is required: {name}")
			continue
		values[name] = _typed_value(name, field, raw[name])
	if len(json.dumps(values).encode()) > MAX_VALUES_BYTES:
		raise ContractError("values are too large")
	return values


def _typed_value(name: str, field: Any, value: Any) -> Any:
	kind = field.fieldtype
	if kind == "Check":
		if type(value) is bool:
			return int(value)
		if type(value) is int and value in (0, 1):
			return value
		raise ContractError(f"{name} must be a boolean")
	if kind == "Int":
		if type(value) is not int or abs(value) > 2**31:
			raise ContractError(f"{name} must be an integer")
		return value
	if not isinstance(value, str):
		raise ContractError(f"{name} must be text")
	if kind == "Select":
		options = [line.strip() for line in (field.options or "").split("\n") if line.strip()]
		if value not in options:
			raise ContractError(f"{name} must be one of the declared options")
		return value
	if kind == "Attach Image":
		return _public_image(name, value)
	if kind not in TEXT_LIMITS:
		raise ContractError(f"{name} has an unsupported field type: {kind}")
	if len(value) > TEXT_LIMITS[kind] or UNSAFE_TEXT.search(value):
		raise ContractError(f"{name} must be plain text within {TEXT_LIMITS[kind]} characters")
	if kind == "Link":
		_readable_link(name, field.options, value)
	return value


def _public_image(name: str, value: str) -> str:
	if not value.startswith("/files/") or UNSAFE_TEXT.search(value) or ".." in value or " " in value:
		raise ContractError(f"{name} must be the URL of a public uploaded file")
	if not frappe.db.exists("File", {"file_url": value, "is_private": 0}):
		raise ContractError(f"{name} does not match a public uploaded file")
	return value


def _readable_link(name: str, doctype: Any, value: str) -> None:
	if not doctype or not frappe.db.exists(doctype, value):
		raise ContractError(f"{name} does not match an existing record")
	if not frappe.has_permission(doctype, "read", doc=value):
		raise ContractError(f"{name} refers to a record you cannot read")


def _create_page(review: dict[str, Any]) -> Any:
	# Normal insert: Web Page create permission and validation apply to the session user.
	# Script, style, HTML and context fields are deliberately never set.
	page = frappe.get_doc(
		{
			"doctype": PAGE_DOCTYPE,
			"title": review["title"],
			"route": review["route"],
			"published": int(review["published"]),
			"content_type": "Page Builder",
			"page_blocks": [
				{
					"web_template": review["template"],
					"web_template_values": json.dumps(review["values"], sort_keys=True),
				}
			],
		}
	)
	page.insert()
	if bool(page.published) != review["published"] or page.route != review["route"]:
		raise ContractError("The created Web Page does not match the reviewed route and publication")
	return page


def _digest(value: Any) -> str:
	canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
	return hashlib.sha256(canonical.encode()).hexdigest()


if ACTION_KIND not in action_registry.kinds():
	action_registry.register(ACTION_KIND, f"{__name__}.confirm_web_page_create", ACTION_KIND, True)
