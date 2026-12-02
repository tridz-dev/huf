"""Typed HTTP Operation tool runtime (T08-PR2).

Executes one OpenAPI-style operation as an agent tool. The operation is described by the tool row:
``http_method`` + ``http_path_template`` + ``http_operation_def`` (JSON) and a fixed ``base_url``.
Every request goes through ``huf.ai.http_handler._run_http_request`` so the SSRF pin, response size cap,
origin-bound headers/auth profile, ``agent.use`` check and guest rule all apply unchanged.

``http_operation_def`` shape (no secrets, unknown keys rejected)::

    {
      "input_schema": {<full JSON schema of the tool arguments>},
      "parameters": {"<arg>": {"in": "path|query|header", "name": "<wire name, default <arg>>"}},
      "body": {"content_type": "application/json|application/x-www-form-urlencoded", "arg": "<arg>"},
      "response": {"data_path": "a.b"}   # optional dotted path into a JSON response
    }

Security: the host is the tool's ``base_url`` only (the model supplies no URL); path values are percent-encoded
and may not contain ``/``; header parameters cannot override auth or hop-by-hop headers or headers the tool or
its auth profile sets; the tool is always a mutating type (guests blocked unless explicitly allowed); the whole
runtime is gated by the ``huf_openapi_import_enabled`` site config flag.
"""

from __future__ import annotations

import json
import re
from urllib.parse import quote, urlparse

import frappe

TOOL_TYPE = "HTTP Operation"
FLAG = "huf_openapi_import_enabled"
HTTP_OPERATION_MAX_RESULT_CHARS = 50_000
TRUNCATION_MARKER = "\n[truncated]"
ALLOWED_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
BODY_CONTENT_TYPES = ("application/json", "application/x-www-form-urlencoded")
PARAM_LOCATIONS = ("path", "query", "header")

_DEF_KEYS = {"input_schema", "parameters", "body", "response"}
_PARAM_KEYS = {"in", "name"}
_BODY_KEYS = {"content_type", "arg"}
_RESPONSE_KEYS = {"data_path"}
_PROTECTED_HEADERS = frozenset({
	"authorization", "proxy-authorization", "x-api-key", "x-auth-token", "authorization-signature",
	"cookie", "host", "content-length", "content-type", "transfer-encoding", "connection", "upgrade",
})
_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]{1,128}$")
_TEMPLATE_VAR_RE = re.compile(r"\{([A-Za-z0-9_.-]+)\}")


class HTTPOperationError(Exception):
	"""A definition or argument problem; the message is safe to show to the model."""


def is_enabled() -> bool:
	return bool(frappe.conf.get(FLAG))


def http_operation_allowed(tool_doc) -> bool:
	"""Registry gate: HTTP Operation tools are hidden while the feature flag is off."""
	return getattr(tool_doc, "types", None) != TOOL_TYPE or is_enabled()


def parse_definition(raw) -> dict:
	"""Parse and structurally validate ``http_operation_def``; raises ``HTTPOperationError``."""
	if isinstance(raw, str):
		try:
			raw = json.loads(raw) if raw.strip() else {}
		except ValueError as e:
			raise HTTPOperationError(f"HTTP Operation definition is not valid JSON: {e}") from e
	if not isinstance(raw, dict):
		raise HTTPOperationError("HTTP Operation definition must be a JSON object")
	if extra := set(raw) - _DEF_KEYS:
		raise HTTPOperationError(f"Unknown keys in HTTP Operation definition: {', '.join(sorted(extra))}")

	schema = raw.get("input_schema") or {"type": "object", "properties": {}}
	if not isinstance(schema, dict) or schema.get("type", "object") != "object":
		raise HTTPOperationError("input_schema must be a JSON schema of type object")

	params = raw.get("parameters") or {}
	if not isinstance(params, dict):
		raise HTTPOperationError("parameters must be an object")
	for arg, spec in params.items():
		if not isinstance(spec, dict) or set(spec) - _PARAM_KEYS or spec.get("in") not in PARAM_LOCATIONS:
			raise HTTPOperationError(f"Parameter '{arg}' must be {{in: path|query|header, name?}} only")
		wire = spec.get("name", arg)
		if not isinstance(wire, str) or not wire:
			raise HTTPOperationError(f"Parameter '{arg}' has an invalid name")
		if spec["in"] == "header":
			if not _HEADER_NAME_RE.match(wire) or wire.lower() in _PROTECTED_HEADERS:
				raise HTTPOperationError(f"Header parameter '{wire}' is not allowed")

	body = raw.get("body")
	if body is not None:
		if not isinstance(body, dict) or set(body) - _BODY_KEYS:
			raise HTTPOperationError("body must be {content_type, arg} only")
		if body.get("content_type") not in BODY_CONTENT_TYPES:
			raise HTTPOperationError(f"Unsupported body content type; use one of {', '.join(BODY_CONTENT_TYPES)}")
		if not isinstance(body.get("arg"), str) or not body["arg"]:
			raise HTTPOperationError("body.arg must name the argument holding the request body")
		if body["arg"] in params:
			raise HTTPOperationError("body.arg cannot also be a path/query/header parameter")

	response = raw.get("response")
	if response is not None and (not isinstance(response, dict) or set(response) - _RESPONSE_KEYS):
		raise HTTPOperationError("response must be {data_path} only")

	return {"input_schema": schema, "parameters": params, "body": body, "response": response or {}}


def validate_tool(tool_doc) -> dict:
	"""Full save-time/runtime validation of an HTTP Operation row; returns the parsed definition."""
	method = (getattr(tool_doc, "http_method", None) or "").upper()
	if method not in ALLOWED_METHODS:
		raise HTTPOperationError(f"HTTP method must be one of {', '.join(ALLOWED_METHODS)}")
	parsed = urlparse(getattr(tool_doc, "base_url", None) or "")
	if parsed.scheme not in ("http", "https") or not parsed.hostname:
		raise HTTPOperationError("A valid http(s) Base URL is required for HTTP Operation tools")
	template = getattr(tool_doc, "http_path_template", None) or ""
	if (
		not template.startswith("/")
		or template.startswith("//")
		or any(c in template for c in "?#\\\r\n ")
		or any(seg in (".", "..") for seg in template.split("/"))
	):
		raise HTTPOperationError("Path template must start with a single '/' and contain no '?', '#', spaces or dot segments")
	definition = parse_definition(getattr(tool_doc, "http_operation_def", None))
	params = definition["parameters"]
	for var in _TEMPLATE_VAR_RE.findall(template):
		if (params.get(var) or {}).get("in") != "path":
			raise HTTPOperationError(f"Path variable '{{{var}}}' needs a matching path parameter")
	declared_path = {a for a, s in params.items() if s["in"] == "path"}
	if declared_path - set(_TEMPLATE_VAR_RE.findall(template)):
		raise HTTPOperationError("A path parameter is declared that is not in the path template")
	return definition


def tool_input_schema(tool_doc) -> dict:
	"""JSON schema exposed to the LLM: the stored ``input_schema`` verbatim."""
	schema = parse_definition(tool_doc.http_operation_def)["input_schema"]
	schema = dict(schema)
	schema.setdefault("type", "object")
	schema.setdefault("properties", {})
	return schema


def _scalar(value, where: str) -> str:
	if isinstance(value, bool):
		return "true" if value else "false"
	if isinstance(value, (int, float, str)):
		return str(value)
	raise HTTPOperationError(f"Argument '{where}' must be a string, number or boolean")


def _path_value(name: str, value) -> str:
	text = _scalar(value, name)
	if not text or text in (".", "..") or "/" in text or "\\" in text:
		raise HTTPOperationError(f"Path argument '{name}' is empty or contains a path separator")
	return quote(text, safe="")


def _protected_headers(tool_doc) -> set:
	names = {h.key.lower() for h in (getattr(tool_doc, "http_headers", None) or []) if getattr(h, "key", None)}
	profile = getattr(tool_doc, "auth_profile", None)
	if profile:
		try:
			doc = frappe.get_cached_doc("HTTP Auth Profile", profile)
			if doc.header_name:
				names.add(doc.header_name.lower())
			names.update(h.key.lower() for h in (doc.extra_headers or []) if h.key)
		except Exception:
			frappe.logger("huf").debug("HTTP Operation: auth profile headers unavailable", exc_info=True)
	return names


def build_request(tool_doc, args: dict) -> dict:
	"""Pure request construction: returns ``{method, url, params, headers, json_data, data}``."""
	definition = validate_tool(tool_doc)
	params_map = definition["parameters"]
	required = (definition["input_schema"].get("required") or [])
	missing = [r for r in required if args.get(r) is None]
	if missing:
		raise HTTPOperationError(f"Missing required argument(s): {', '.join(missing)}")

	path = _TEMPLATE_VAR_RE.sub(
		lambda m: _path_value(m.group(1), args.get(m.group(1))), tool_doc.http_path_template
	)
	query, headers = {}, {}
	protected = _protected_headers(tool_doc) | _PROTECTED_HEADERS
	profile_query = None
	if getattr(tool_doc, "auth_profile", None):
		try:
			profile_query = frappe.get_cached_doc("HTTP Auth Profile", tool_doc.auth_profile).query_param_name
		except Exception:
			profile_query = None

	for arg, spec in params_map.items():
		if spec["in"] == "path" or args.get(arg) is None:
			continue
		wire = spec.get("name", arg)
		value = args[arg]
		if spec["in"] == "query":
			if profile_query and wire == profile_query:
				raise HTTPOperationError(f"Query parameter '{wire}' is reserved for authentication")
			if isinstance(value, list):
				query[wire] = [_scalar(v, arg) for v in value]
			else:
				query[wire] = _scalar(value, arg)
		else:
			if wire.lower() in protected:
				raise HTTPOperationError(f"Header parameter '{wire}' is not allowed")
			text = _scalar(value, arg)
			if "\r" in text or "\n" in text:
				raise HTTPOperationError(f"Header argument '{arg}' contains invalid characters")
			headers[wire] = text

	json_data = form = None
	body = definition["body"]
	if body and args.get(body["arg"]) is not None:
		payload = args[body["arg"]]
		if body["content_type"] == "application/json":
			json_data = payload
		else:
			if not isinstance(payload, dict):
				raise HTTPOperationError(f"Body argument '{body['arg']}' must be an object")
			form = {k: (v if isinstance(v, list) else _scalar(v, k)) for k, v in payload.items()}

	return {
		"method": tool_doc.http_method.upper(),
		"url": tool_doc.base_url.rstrip("/") + path,
		"params": query,
		"headers": headers,
		"json_data": json_data,
		"data": form,
	}


def _truncate(data):
	text = data if isinstance(data, str) else json.dumps(data, default=str)
	if len(text) > HTTP_OPERATION_MAX_RESULT_CHARS:
		return text[:HTTP_OPERATION_MAX_RESULT_CHARS] + TRUNCATION_MARKER, True
	return data, False


def _pick(data, data_path):
	for part in (data_path or "").split("."):
		if not part:
			continue
		if isinstance(data, dict) and part in data:
			data = data[part]
		else:
			return data
	return data


def shape_response(raw: dict, definition: dict) -> dict:
	"""Turn the transport result into what the model sees: structured, size-capped, no headers."""
	if not raw.get("success"):
		return {k: raw[k] for k in ("success", "error", "suggestion", "status_code") if raw.get(k) is not None} | {
			"success": False
		}
	status = raw.get("status_code")
	data, truncated = _truncate(_pick(raw.get("data"), definition["response"].get("data_path")))
	out = {"success": 200 <= (status or 0) < 300, "status_code": status, "data": data}
	if not out["success"]:
		out["error"] = f"HTTP {status}"
	if truncated:
		out["truncated"] = True
	return out


def invoke_http_operation(tool_name, **args):
	"""Run the HTTP Operation tool ``tool_name`` (the Agent Tool Function name) with model ``args``."""
	if not is_enabled():
		return {"success": False, "error": "HTTP Operation tools are disabled on this site.", "denied": True}
	try:
		tool_doc = frappe.get_doc("Agent Tool Function", tool_name)
	except frappe.DoesNotExistError:
		return {"success": False, "error": f"Tool '{tool_name}' not found"}
	if tool_doc.types != TOOL_TYPE:
		return {"success": False, "error": f"Tool '{tool_name}' is not an HTTP Operation tool"}
	if frappe.session.user == "Guest" and not tool_doc.allowed_for_guest:
		return {"success": False, "error": "This tool does not allow guest access.", "denied": True}

	try:
		request = build_request(tool_doc, args)
		definition = parse_definition(tool_doc.http_operation_def)
	except HTTPOperationError as e:
		return {"success": False, "error": str(e)}

	from huf.ai.plugins.boundary import check_runtime_origin

	# Restricted trust boundary (T08-PR11): a declarative plugin's tool may only reach the
	# origins a System Manager approved for that plugin, re-checked on every call.
	if denial := check_runtime_origin(tool_doc, request["url"]):
		return {"success": False, "error": denial, "denied": True}

	from huf.ai.http_handler import _run_http_request

	raw = _run_http_request(
		request["method"], request["url"], request["headers"], request["params"],
		request["data"], request["json_data"], tool_doc.name,
	)
	return shape_response(raw, definition)


def validate_http_operation_row(tool_doc) -> None:
	"""Controller hook: throws a ValidationError for a malformed HTTP Operation row; no-op for other types."""
	if tool_doc.types != TOOL_TYPE:
		return
	try:
		validate_tool(tool_doc)
	except HTTPOperationError as e:
		frappe.throw(str(e))


def http_operation_schema(tool_doc) -> dict:
	"""Controller hook: the stored ``params`` schema for an HTTP Operation row."""
	return tool_input_schema(tool_doc)
