"""Request parsing for the Decision Runtime REST endpoints (body cap, run request, date filters)."""

from __future__ import annotations

import json
from typing import Any

import frappe

from huf.api.v1.endpoints.decision_errors import InvalidRequestError, PayloadTooLargeError
from huf.api.v1.errors import UnsupportedMediaTypeError

MAX_BODY_BYTES = 1024 * 1024
RUN_FIELDS = frozenset({"policy", "policy_version", "state", "candidates", "questions", "deployment", "metadata"})


def _too_large() -> PayloadTooLargeError:
	return PayloadTooLargeError(f"The request body must be at most {MAX_BODY_BYTES // 1024} KiB.")


def request_body() -> dict:
	"""The JSON body as sent (not Frappe's merged form_dict), falling back to form_dict.

	Bodies over ``MAX_BODY_BYTES`` (1 MiB) are refused with 413 before they are parsed or stored:
	first by the declared ``Content-Length``, then, for chunked bodies with no declared length,
	by the length of the bytes already buffered. A non-empty body that is neither JSON nor a
	form is refused with 415.
	"""
	request = frappe.request
	declared = getattr(request, "content_length", None) if request else None
	if declared and declared > MAX_BODY_BYTES:
		raise _too_large()
	if request is not None and not declared:
		try:
			buffered = request.get_data(cache=True)
		except Exception:
			buffered = b""
		if len(buffered) > MAX_BODY_BYTES:
			raise _too_large()
	if request is not None and (declared or getattr(request, "data", None)) and not _is_accepted_content_type(request):
		raise UnsupportedMediaTypeError()
	try:
		body = request.get_json(silent=True) if request else None
	except Exception:
		body = None
	if isinstance(body, dict):
		return body
	return {k: v for k, v in dict(frappe.local.form_dict).items() if k != "cmd"}


def _is_accepted_content_type(request) -> bool:
	if getattr(request, "is_json", False):
		return True
	mimetype = (getattr(request, "mimetype", "") or "").lower()
	return mimetype in ("application/x-www-form-urlencoded", "multipart/form-data")


def _parse_options(items: Any, field: str) -> list[dict]:
	if not isinstance(items, list):
		raise InvalidRequestError(f"{field} must be a list.")
	out = []
	for item in items:
		if not isinstance(item, dict) or not str(item.get("id", "")).strip():
			raise InvalidRequestError(f"Each entry of {field} needs an id.")
		out.append({"id": str(item["id"]), "description": str(item.get("description", ""))})
	return out


def parse_run_request(body: dict) -> dict:
	"""Validate a DecisionRunRequest; returns normalized fields. Raises `InvalidRequestError`."""
	unknown = set(body) - RUN_FIELDS
	if unknown:
		raise InvalidRequestError(f"Unknown fields: {', '.join(sorted(unknown))}.")
	policy, questions = body.get("policy"), body.get("questions")
	if bool(policy) == bool(questions):
		raise InvalidRequestError("Provide exactly one of 'policy' or 'questions'.")
	if policy is not None and not isinstance(policy, str):
		raise InvalidRequestError("policy must be a string.")
	if questions is not None:
		if not isinstance(questions, list) or not all(isinstance(q, dict) for q in questions):
			raise InvalidRequestError("questions must be a list of objects.")
		if not body.get("deployment"):
			raise InvalidRequestError("Ad-hoc questions need a 'deployment'.")
		if body.get("policy_version") is not None:
			raise InvalidRequestError("policy_version needs a policy.")
	if body.get("deployment") is not None and not isinstance(body["deployment"], str):
		raise InvalidRequestError("deployment must be a string.")
	metadata = body.get("metadata") or {}
	if not isinstance(metadata, dict) or len(json.dumps(metadata)) > 4096:
		raise InvalidRequestError("metadata must be an object under 4 KB.")
	origin_ref = metadata.get("origin_ref")
	if origin_ref is not None and not isinstance(origin_ref, str):
		raise InvalidRequestError("metadata.origin_ref must be a string.")
	if origin_ref is not None and len(origin_ref) > 140:
		raise InvalidRequestError("metadata.origin_ref must be at most 140 characters.")
	return {
		"policy": policy,
		"policy_version": body.get("policy_version"),
		"state": body.get("state"),
		"candidates": _parse_options(body["candidates"], "candidates") if body.get("candidates") else [],
		"questions": questions,
		"deployment": body.get("deployment"),
		"metadata": metadata,
	}


def _parse_date(value: Any, field: str):
	"""Validate a YYYY-MM-DD (or ISO datetime) filter value and return it unchanged; anything else is a 422, never a 500."""
	if value in (None, ""):
		return None
	try:
		frappe.utils.get_datetime(str(value))
		return str(value)
	except Exception:
		raise InvalidRequestError(f"{field} must be a valid date (YYYY-MM-DD).") from None
