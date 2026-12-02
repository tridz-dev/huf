"""Untrusted-input helpers for Knowledge endpoints: parse, bound and time-limit what a client sends."""

from __future__ import annotations

import contextvars
import json
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

import frappe
from frappe import _

MAX_QUERY_CHARS = 2000
MAX_TOP_K = 50
MAX_JSON_ARG_CHARS = 20000
MAX_FILTER_KEYS = 50
PROBE_TIMEOUT_SECONDS = 8


def invalid(message: str):
	"""Clean validation error (HTTP 417 in Frappe), never a 500."""
	frappe.throw(message, frappe.ValidationError)


def parse_json_arg(value: Any, name: str, kind: type | tuple = (dict, list), default: Any = None) -> Any:
	"""Return ``value`` as a ``kind`` object; JSON strings are parsed. Anything else is a validation error."""
	if value is None or value == "":
		return default
	if isinstance(value, str):
		if len(value) > MAX_JSON_ARG_CHARS:
			invalid(_("{0} is too large").format(name))
		try:
			value = json.loads(value)
		except ValueError:
			invalid(_("{0} must be valid JSON").format(name))
	if not isinstance(value, kind):
		invalid(_("{0} has the wrong type").format(name))
	return value


def parse_list_arg(value: Any, name: str) -> list:
	return parse_json_arg(value, name, kind=list, default=[])


def parse_int_arg(value: Any, name: str, default: int | None = None, lo: int | None = None, hi: int | None = None):
	"""Integer from a form/JSON value; non-numeric input is a validation error, out-of-range input is clamped."""
	if value is None or value == "":
		return default
	if isinstance(value, bool):
		invalid(_("{0} must be a number").format(name))
	try:
		number = int(float(value))
	except (TypeError, ValueError, OverflowError):
		invalid(_("{0} must be a number").format(name))
	if lo is not None:
		number = max(lo, number)
	if hi is not None:
		number = min(hi, number)
	return number


def check_filters(filters: Any) -> dict | None:
	"""Search filters must be a small JSON object."""
	filters = parse_json_arg(filters, _("filters"), kind=dict)
	if filters and len(filters) > MAX_FILTER_KEYS:
		invalid(_("filters has too many keys"))
	return filters


def cap_query(query: Any) -> str:
	"""Search text is a string and at most ``MAX_QUERY_CHARS`` long (longer text is cut, not rejected)."""
	if not isinstance(query, str):
		invalid(_("query must be text"))
	return query[:MAX_QUERY_CHARS]


def run_with_deadline(fn, seconds: int = PROBE_TIMEOUT_SECONDS):
	"""Run ``fn`` and stop waiting after ``seconds``: a host that never answers must not hold a web worker."""
	ctx = contextvars.copy_context()
	pool = ThreadPoolExecutor(max_workers=1)
	try:
		return pool.submit(ctx.run, fn).result(timeout=seconds)
	except FutureTimeout:
		raise TimeoutError("connection timed out") from None
	finally:
		pool.shutdown(wait=False)
