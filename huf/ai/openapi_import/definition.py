"""Operation -> HTTP Operation tool definition mapping for OpenAPI import (split out of ``api``)."""

from __future__ import annotations

import json
import re

from huf.ai.openapi_import.normalize import OperationSpec
from huf.ai.tools.types import openapi_safety_fields

SOURCE_PREFIX = "openapi:"
TOOL_TYPE_LINK = "Integrations"
MAX_DESCRIPTION_CHARS = 1000
_PROTECTED_HEADERS = frozenset({
	"authorization", "proxy-authorization", "x-api-key", "x-auth-token", "authorization-signature",
	"cookie", "host", "content-length", "content-type", "transfer-encoding", "connection", "upgrade",
})
_ARG_BAD_CHARS = re.compile(r"[^A-Za-z0-9_-]+")
_PATH_VAR_OK = re.compile(r"^[A-Za-z0-9_.-]+$")
_PATH_VAR_RE = re.compile(r"\{([^{}]*)\}")


def _unsupported_reasons(op: OperationSpec) -> list:
	reasons = list(op.unsupported)
	for p in op.params:
		if p["in"] == "cookie":
			reasons.append(f"cookie parameter {p['name']}")
		elif p["in"] == "header" and p["name"].lower() in _PROTECTED_HEADERS:
			reasons.append(f"reserved header {p['name']}")
		elif p["in"] == "path" and not _PATH_VAR_OK.match(p["name"]):
			reasons.append(f"path parameter {p['name']}")
	template_vars = _PATH_VAR_RE.findall(op.path)
	declared = {p["name"] for p in op.params if p["in"] == "path"}
	if any(v not in declared for v in template_vars):
		reasons.append("path variable without a declared parameter")
	if any(c in op.path for c in "?#\\ ") or "//" in op.path or any(s in (".", "..") for s in op.path.split("/")):
		reasons.append("unsupported path template")
	return reasons


def _build_definition(op: OperationSpec) -> dict:
	"""HTTP Operation ``http_operation_def`` (no secrets) for a supported operation."""
	props, required, mapping = {}, [], {}
	used: set = set()

	def claim(name: str, suffix: str) -> str:
		base = _ARG_BAD_CHARS.sub("_", name).strip("_") or "arg"
		arg, n = base[:64], 2
		if arg in used:
			arg = f"{base[: 64 - len(suffix) - 1]}_{suffix}"
		while arg in used:
			arg = f"{base[:55]}_{suffix}{n}"
			n += 1
		used.add(arg)
		return arg

	ordered = sorted(op.params, key=lambda p: 0 if p["in"] == "path" else 1)
	for p in ordered:
		if p["in"] == "path":
			arg = p["name"]  # must equal the template variable
			used.add(arg)
		else:
			arg = claim(p["name"], p["in"])
		schema = dict(p.get("schema") or {"type": "string"})
		if p.get("description") and not schema.get("description"):
			schema["description"] = p["description"][:500]
		props[arg] = schema
		spec = {"in": p["in"]}
		if arg != p["name"]:
			spec["name"] = p["name"]
		mapping[arg] = spec
		if p.get("required"):
			required.append(arg)

	definition = {"input_schema": {"type": "object", "properties": props}, "parameters": mapping}
	if op.request_body:
		body_arg = claim("body", "body")
		props[body_arg] = op.request_body.get("schema") or {"type": "object"}
		if op.request_body.get("required"):
			required.append(body_arg)
		definition["body"] = {"content_type": op.request_body["content_type"], "arg": body_arg}
	if required:
		definition["input_schema"]["required"] = required
	return definition


def _tool_data(op: OperationSpec, kind: str, *, tool_name: str, base_url: str, auth_profile, import_name: str) -> dict:
	text = " - ".join(t for t in (op.summary, op.description) if t) or f"{op.method} {op.path}"
	data = {
		"tool_name": tool_name,
		"description": text[:MAX_DESCRIPTION_CHARS],
		"tool_type": TOOL_TYPE_LINK,
		"types": "HTTP Operation",
		"http_method": op.method,
		"http_path_template": op.path,
		"http_operation_def": json.dumps(_build_definition(op), sort_keys=True),
		"base_url": base_url,
		"auth_profile": auth_profile or None,
		"allowed_for_guest": 0,
		"source_app": f"{SOURCE_PREFIX}{import_name}",
		"source_file": op.operation_id,
		**openapi_safety_fields(kind),
	}
	return data
