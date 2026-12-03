"""Shared list/get machinery for the read-only catalogue endpoints."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

import frappe

from huf.api.v1.context import RequestContext
from huf.api.v1.errors import NotFoundError, ValidationError
from huf.api.v1.scopes import require_scope

DEFAULT_PAGE_LENGTH = 50
MAX_PAGE_LENGTH = 100


@dataclass(frozen=True)
class Resource:
	"""Declarative description of one read-only catalogue resource.

	`list_fields` / `detail_fields` are the ONLY database fields ever read
	(`name` is always included). `shape` turns a row into the public dict;
	`detail_shape` (optional) adds detail-only keys on top of it.
	"""

	doctype: str
	scope: str
	list_fields: tuple[str, ...]
	shape: Callable[[dict], dict]
	detail_fields: tuple[str, ...] = ()
	detail_shape: Callable[[dict], dict] | None = None
	label_field: str | None = None  # `q` search target (LIKE)
	filter_fields: tuple[str, ...] = ()  # exact-match query params allowed
	order_by: str = "name asc"
	enrich: Callable[[list[dict]], None] | None = None  # bulk post-fetch hook (e.g. has_api_key)
	base_filters: dict = field(default_factory=dict)


def parse_paging(form: dict) -> tuple[int, int]:
	"""Return `(limit, offset)` from query params; invalid values are a 400."""
	limit = _int_param(form, "limit", DEFAULT_PAGE_LENGTH)
	offset = _int_param(form, "offset", 0)
	if limit < 1:
		raise ValidationError("limit must be at least 1.")
	if offset < 0:
		raise ValidationError("offset must not be negative.")
	return min(limit, MAX_PAGE_LENGTH), offset


def _int_param(form: dict, key: str, default: int) -> int:
	raw = form.get(key)
	if raw in (None, ""):
		return default
	try:
		return int(raw)
	except (TypeError, ValueError):
		raise ValidationError(f"{key} must be an integer.") from None


def page_envelope(items: list, limit: int, offset: int, has_more: bool) -> dict:
	return {
		"items": items,
		"limit": limit,
		"offset": offset,
		"has_more": has_more,
		"next_cursor": str(offset + limit) if has_more else None,
	}


def sanitize_url(url: str | None) -> str | None:
	"""Drop userinfo, query and fragment from a URL (they may carry credentials)."""
	if not url:
		return url
	parts = urlsplit(url)
	host = parts.hostname or ""
	if parts.port:
		host = f"{host}:{parts.port}"
	return urlunsplit((parts.scheme, host, parts.path, "", ""))


def iso(value) -> str | None:
	return str(value) if value else None


def list_resource(context: RequestContext, res: Resource) -> dict:
	require_scope(context, res.scope)
	form = frappe.local.form_dict
	limit, offset = parse_paging(form)

	filters = dict(res.base_filters)
	for key in res.filter_fields:
		if form.get(key) not in (None, ""):
			filters[key] = _coerce_filter(form.get(key))
	or_filters = None
	query = (form.get("q") or "").strip()
	if query and res.label_field:
		or_filters = {res.label_field: ["like", f"%{query}%"], "name": ["like", f"%{query}%"]}

	fields = sorted({"name", *res.list_fields})
	rows = frappe.get_list(
		res.doctype,
		filters=filters,
		or_filters=or_filters,
		fields=fields,
		order_by=res.order_by,
		limit_start=offset,
		limit_page_length=limit + 1,
	)
	has_more = len(rows) > limit
	rows = [frappe._dict(r) for r in rows[:limit]]
	if res.enrich:
		res.enrich(rows)
	return page_envelope([res.shape(r) for r in rows], limit, offset, has_more)


def _coerce_filter(value):
	if isinstance(value, str) and value.lower() in ("true", "false"):
		return 1 if value.lower() == "true" else 0
	return value


def get_resource(context: RequestContext, res: Resource, resource_id: str) -> dict:
	require_scope(context, res.scope)
	# One uniform 404 for "missing" and "not allowed to read": no existence leak.
	missing = NotFoundError(f"{res.doctype} '{resource_id}' was not found.")
	if not frappe.db.exists(res.doctype, resource_id):
		raise missing
	if not frappe.has_permission(res.doctype, "read", doc=resource_id):
		raise missing
	fields = sorted({"name", *res.list_fields, *res.detail_fields})
	row = frappe.db.get_value(res.doctype, resource_id, fields, as_dict=True)
	if not row:
		raise missing
	row = frappe._dict(row)
	if res.enrich:
		res.enrich([row])
	data = res.shape(row)
	if res.detail_shape:
		data.update(res.detail_shape(row))
	return data


def parse_json(value):
	"""Best-effort decode of a JSON/Code column; `None` when empty or invalid."""
	import json

	if value in (None, ""):
		return None
	if not isinstance(value, str):
		return value
	try:
		return json.loads(value)
	except ValueError:
		return None
