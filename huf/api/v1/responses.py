"""Success-envelope helpers for the Huf public developer API (v1)."""

from typing import Optional


def success_response(data, request_id: str, meta: Optional[dict] = None) -> dict:
	"""Build the stable JSON success envelope.

	Shape: `{"data": ..., "request_id": ..., "meta": ...}`
	"""
	return {
		"data": data,
		"request_id": request_id,
		"meta": meta or {},
	}


API_VERSION = "v1"
API_VERSION_HEADER = "X-Huf-Api-Version"
DEFAULT_PAGE_LIMIT = 50
MAX_PAGE_LIMIT = 200


def version_headers() -> dict:
	"""Headers attached to every v1 response."""
	return {API_VERSION_HEADER: API_VERSION}


IDEMPOTENT_REPLAYED_HEADER = "Idempotent-Replayed"


def add_response_header(name: str, value: str) -> None:
	"""Queue an extra header for the response the router is about to render."""
	import frappe

	headers = getattr(frappe.local, "huf_v1_response_headers", None)
	if headers is None:
		headers = frappe.local.huf_v1_response_headers = {}
	headers[name] = value


def take_response_headers() -> dict:
	"""Return and clear the headers queued by `add_response_header` during this request."""
	import frappe

	headers = getattr(frappe.local, "huf_v1_response_headers", None) or {}
	frappe.local.huf_v1_response_headers = {}
	return headers


def deprecation_headers(sunset: str, link: Optional[str] = None) -> dict:
	"""`Deprecation`/`Sunset` (RFC 9745 / RFC 8594) headers for a retiring route.

	`sunset` is an HTTP-date, e.g. "Wed, 01 Jul 2027 00:00:00 GMT". `link`, if
	given, is a URL of migration docs (emitted as `rel="deprecation"`).
	"""
	headers = {"Deprecation": "true", "Sunset": sunset}
	if link:
		headers["Link"] = f'<{link}>; rel="deprecation"'
	return headers


def normalize_limit(limit, default: int = DEFAULT_PAGE_LIMIT, maximum: int = MAX_PAGE_LIMIT) -> int:
	"""Coerce a client `limit` into 1..maximum, falling back to `default`."""
	try:
		value = int(limit)
	except (TypeError, ValueError):
		return default
	return max(1, min(value, maximum))


def paginated_response(items: list, limit: int, next_cursor: Optional[str] = None) -> dict:
	"""Standard list payload: `{"items": [...], "limit": n, "next_cursor": str|None}`.

	The cursor is opaque to clients; pass it back as `cursor` to fetch the
	next page. `next_cursor` is None on the last page.
	"""
	return {"items": items, "limit": limit, "next_cursor": next_cursor}
