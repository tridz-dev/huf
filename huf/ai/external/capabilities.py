# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Published capabilities as seen by one authenticated MCP caller (T07-PR11).

Every check runs on every call, in this order, and each one fails closed:

1. the feature flag ``huf_mcp_published_capabilities`` is on for the site;
2. the capability exists, is enabled and its schema version still matches its schemas;
3. the calling client (the Huf API key or the OAuth client behind the token) is listed
   on the capability (``MCP Capability Client``);
4. the caller passes the visibility rule (Private: the publisher only; Role: one of the
   ``MCP Capability Role`` rows; Site: any signed-in user);
5. the caller can read the target document under normal Frappe permissions.

Publishing never grants access: a caller who cannot read the target never sees or runs it.
"""

from __future__ import annotations

import json

import frappe

from huf.ai.external.published.schema import TARGET_DOCTYPES, compute_schema_version

DOCTYPE = "MCP Published Capability"
FEATURE_FLAG = "huf_mcp_published_capabilities"
CLIENT_API_KEY = "Huf API Key"
CLIENT_OAUTH = "OAuth Client"

# Keys an MCP client may never set: identity, run ids and permission switches belong to the
# server. They are removed before schema validation and before anything is stored or hashed.
RESERVED_ARG_KEYS = frozenset(
	{
		"ignore_permissions",
		"user",
		"as_user",
		"run_as",
		"impersonate",
		"session_user",
		"owner",
		"modified_by",
		"agent_run_id",
		"run_id",
		"flow_run_id",
		"procedure_run_id",
		"agent_name",
		"agent_id",
	}
)

MAX_ARGS_BYTES = 64 * 1024
MAX_DISCOVER_RESULTS = 100
# Most capability rows one discover call loads and permission-checks.
MAX_DISCOVER_SCAN = 200


class CapabilityError(Exception):
	"""A refused call. ``code`` is stable and safe to show to the client; ``message`` never
	contains arguments, secrets or other users' data."""

	code = "capability_error"

	def __init__(self, code: str, message: str):
		super().__init__(message)
		self.code = code
		self.message = message


def feature_enabled() -> bool:
	return bool(frappe.conf.get(FEATURE_FLAG))


def require_feature() -> None:
	if not feature_enabled():
		raise CapabilityError("disabled", "Published capabilities are not enabled on this site.")


# ------------------------------------------------------------------ caller identity
def caller_client(context) -> tuple[str, str] | None:
	"""``(client_type, client_ref)`` of the credential that made this request, or None.

	Only API-key and OAuth callers are MCP clients. A browser session is not."""
	mode = getattr(getattr(context, "auth_mode", None), "value", getattr(context, "auth_mode", None))
	if mode == "api_key" and context.credential_id:
		return CLIENT_API_KEY, context.credential_id
	if mode == "oauth" and context.credential_id:
		client = frappe.db.get_value("OAuth Bearer Token", context.credential_id, "client")
		return (CLIENT_OAUTH, client) if client else None
	return None


# ------------------------------------------------------------------ checks
def _not_found(key: str) -> CapabilityError:
	# Unknown, disabled, hidden and unauthorized all look the same to the caller.
	return CapabilityError("not_found", f"Capability '{str(key)[:64]}' was not found.")


def _client_allowed(doc, client: tuple[str, str] | None) -> bool:
	if not client:
		return False
	return any(
		(row.client_type, (row.client_ref or "").strip()) == client for row in doc.get("clients") or []
	)


def _visible_to(doc, user: str, roles: set[str]) -> bool:
	if doc.visibility == "Site":
		return True
	if doc.visibility == "Role":
		return any(row.role in roles for row in doc.get("allowed_roles") or [])
	return doc.owner == user  # Private


def _target_readable(doc) -> bool:
	doctype = TARGET_DOCTYPES.get(doc.target_type)
	if not doctype or not doc.target_name or not frappe.db.exists(doctype, doc.target_name):
		return False
	if not frappe.has_permission(doctype, "read", doc=doc.target_name):
		return False
	if doc.target_type == "Agent":
		# Reading an Agent is wider than running it: an agent closed to this user would be listed and then
		# always fail with permission_denied. Apply the same rule the runner enforces.
		from huf.ai.agent.access import check_agent_access

		return check_agent_access(frappe.get_doc(doctype, doc.target_name), frappe.session.user)
	return True


def _schemas(doc) -> tuple[dict, dict | None]:
	def load(value):
		if not value:
			return None
		return json.loads(value) if isinstance(value, str) else value

	return load(doc.input_schema) or {"type": "object"}, load(doc.output_schema)


def _schema_current(doc) -> bool:
	try:
		input_schema, output_schema = _schemas(doc)
	except ValueError:
		return False
	return compute_schema_version(input_schema, output_schema) == (doc.schema_version or "")


def denial_reason(doc, context) -> str | None:
	"""Why this caller may not use ``doc`` (None = allowed). Internal: callers only see not_found."""
	if not doc.enabled:
		return "disabled"
	if not _schema_current(doc):
		return "schema_drift"
	if not _client_allowed(doc, caller_client(context)):
		return "client_not_authorized"
	if not _visible_to(doc, context.user, set(frappe.get_roles(context.user))):
		return "role_not_allowed"
	if not _target_readable(doc):
		return "target_permission_denied"
	return None


def load_for_caller(key: str, context):
	"""The capability doc when every gate passes; raises ``CapabilityError`` (with the internal
	reason attached as ``reason``) otherwise."""
	require_feature()
	key = str(key or "").strip()
	name = frappe.db.get_value(DOCTYPE, {"capability_key": key}, "name") if key else None
	if not name:
		err = _not_found(key)
		err.reason = "unknown"
		raise err
	# The registry row is configuration; every access decision is made against the caller below.
	doc = frappe.get_doc(DOCTYPE, name)
	reason = denial_reason(doc, context)
	if reason:
		err = _not_found(key)
		err.reason = reason
		raise err
	return doc


def describe(doc) -> dict:
	"""The public shape of one capability (MCP tool-like). No owner, client or role data."""
	input_schema, output_schema = _schemas(doc)
	item = {
		"name": doc.capability_key,
		"title": doc.title,
		"description": doc.description or "",
		"kind": doc.target_type.lower(),
		"inputSchema": input_schema,
		"requires_approval": doc.requires_approval != "Never",
		"schema_version": doc.schema_version,
	}
	if output_schema:
		item["outputSchema"] = output_schema
	return item


def discover(context, query: str | None = None, limit: int = MAX_DISCOVER_RESULTS) -> list[dict]:
	"""Capabilities this caller (user + client) may invoke right now.

	Work per call is bounded: only rows that list the caller's client are loaded, at most
	``MAX_DISCOVER_SCAN`` of them, and the text filter runs before any permission check."""
	require_feature()
	client = caller_client(context)
	if not client:
		return []
	parents = frappe.get_all(
		"MCP Capability Client",
		filters={"parenttype": DOCTYPE, "client_type": client[0], "client_ref": client[1]},
		pluck="parent",
		limit_page_length=MAX_DISCOVER_SCAN,
	)
	if not parents:
		return []
	names = frappe.get_all(
		DOCTYPE,
		filters={"enabled": 1, "name": ("in", list(set(parents)))},
		pluck="name",
		order_by="capability_key asc",
		limit_page_length=MAX_DISCOVER_SCAN,
	)
	needle = (query or "").strip().lower()
	try:
		wanted = max(1, min(int(limit or MAX_DISCOVER_RESULTS), MAX_DISCOVER_RESULTS))
	except (TypeError, ValueError):
		wanted = MAX_DISCOVER_RESULTS
	items = []
	for name in names:
		doc = frappe.get_doc(DOCTYPE, name)
		if needle and needle not in f"{doc.capability_key} {doc.title} {doc.description or ''}".lower():
			continue
		if denial_reason(doc, context):
			continue
		items.append(describe(doc))
		if len(items) >= wanted:
			break
	return items


# ------------------------------------------------------------------ arguments and output
def strip_reserved(args) -> tuple[dict, list[str]]:
	"""Drop server-owned keys (and any ``_``-prefixed key) from client arguments."""
	if args is None:
		return {}, []
	if not isinstance(args, dict):
		raise CapabilityError("invalid_arguments", "arguments must be a JSON object.")
	clean, stripped = {}, []
	for k, v in args.items():
		if k in RESERVED_ARG_KEYS or str(k).startswith("_"):
			stripped.append(str(k))
			continue
		clean[k] = v
	return clean, sorted(stripped)


def validate_args(doc, args: dict) -> None:
	"""JSON-Schema validation of ``args`` against the published input schema."""
	from jsonschema import Draft202012Validator

	from huf.ai.external.shaping import MAX_ARGS_DEPTH, depth_exceeds

	# Checked before serializing or validating, so deep nesting can never recurse.
	if depth_exceeds(args, MAX_ARGS_DEPTH):
		raise CapabilityError("invalid_arguments", f"arguments nest deeper than {MAX_ARGS_DEPTH} levels.")
	if len(json.dumps(args, default=str)) > MAX_ARGS_BYTES:
		raise CapabilityError("arguments_too_large", f"arguments exceed {MAX_ARGS_BYTES} bytes.")
	input_schema, _ = _schemas(doc)
	errors = sorted(Draft202012Validator(input_schema).iter_errors(args), key=lambda e: list(e.path))
	if errors:
		first = errors[0]
		where = "/".join(str(p) for p in first.path) or "(root)"
		raise CapabilityError(
			"invalid_arguments", f"arguments failed schema validation at {where}: {first.message}"[:300]
		)


def shape_output(doc, output):
	"""Kept for callers of the old location; see ``huf.ai.external.shaping``."""
	from huf.ai.external.shaping import shape_output as _shape

	return _shape(doc, output)
