# ruff: noqa: TRY003, TRY301
"""Load an OpenAPI 3.0/3.1 or Swagger 2.0 document and resolve local $refs safely.

DoS-safe by construction: size cap, nesting cap, expanded-node budget, ref
depth cap, cycle detection, safe YAML loading, local-only ``$ref``.
"""

from __future__ import annotations

import json
from typing import Any

MAX_SPEC_BYTES = 5 * 1024 * 1024
MAX_OPERATIONS = 500
MAX_REF_DEPTH = 20
MAX_NESTING = 100
MAX_EXPANDED_NODES = 200_000

HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")


class OpenAPIImportError(Exception):
	"""The only exception type parsing/normalizing may raise."""


def _check_nesting(obj: Any) -> None:
	stack = [(obj, 1)]
	count = 0
	while stack:
		node, depth = stack.pop()
		if depth > MAX_NESTING:
			raise OpenAPIImportError(f"Spec nesting deeper than {MAX_NESTING} levels")
		if isinstance(node, dict):
			children = node.values()
		elif isinstance(node, list):
			children = node
		else:
			continue
		for child in children:
			count += 1
			if count > MAX_EXPANDED_NODES * 5:
				raise OpenAPIImportError("Spec is too large")
			stack.append((child, depth + 1))


def load_spec(source: str | bytes | dict) -> dict:
	"""Parse JSON/YAML text (or accept a dict) into a validated, 3.x-shaped dict."""
	try:
		if isinstance(source, dict):
			doc = source
		else:
			raw = source.encode("utf-8") if isinstance(source, str) else source
			if not isinstance(raw, (bytes, bytearray)):
				raise OpenAPIImportError("Spec must be text, bytes or a dict")
			if len(raw) > MAX_SPEC_BYTES:
				raise OpenAPIImportError(f"Spec exceeds {MAX_SPEC_BYTES} bytes")
			text = bytes(raw).decode("utf-8")
			doc = _parse_text(text)
		if not isinstance(doc, dict):
			raise OpenAPIImportError("Spec root must be an object")
		_check_nesting(doc)
		return _upconvert(doc)
	except OpenAPIImportError:
		raise
	except (RecursionError, MemoryError, ValueError, TypeError, KeyError, AttributeError) as e:
		raise OpenAPIImportError(f"Invalid spec: {type(e).__name__}") from e
	except Exception as e:  # yaml errors etc. - never leak other types
		raise OpenAPIImportError(f"Invalid spec: {type(e).__name__}") from e


def _parse_text(text: str) -> Any:
	stripped = text.lstrip()
	if stripped.startswith(("{", "[")):
		try:
			return json.loads(text)
		except json.JSONDecodeError as e:
			raise OpenAPIImportError(f"Invalid JSON: {e.msg}") from e
	try:
		import yaml
	except ImportError as e:  # pragma: no cover
		raise OpenAPIImportError("YAML specs need PyYAML; supply JSON instead") from e
	try:
		return yaml.safe_load(text)
	except yaml.YAMLError as e:
		raise OpenAPIImportError("Invalid YAML") from e


# --------------------------------------------------------------- $ref handling


def _pointer_get(root: dict, ref: str) -> Any:
	if not isinstance(ref, str) or not ref.startswith("#"):
		raise OpenAPIImportError(f"Only local $ref is allowed, got {str(ref)[:80]!r}")
	if ref == "#":
		return root
	if not ref.startswith("#/"):
		raise OpenAPIImportError(f"Unsupported $ref {ref[:80]!r}")
	from urllib.parse import unquote

	node: Any = root
	for part in ref[2:].split("/"):
		part = unquote(part).replace("~1", "/").replace("~0", "~")
		if isinstance(node, dict) and part in node:
			node = node[part]
		elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
			node = node[int(part)]
		else:
			raise OpenAPIImportError(f"Unresolvable $ref {ref[:80]!r}")
	return node


class RefResolver:
	"""Resolves local ``$ref`` recursively; circular refs become a placeholder."""

	def __init__(self, root: dict):
		self.root = root
		self.budget = MAX_EXPANDED_NODES

	def resolve(self, node: Any, _stack: tuple = (), _depth: int = 0) -> Any:
		self.budget -= 1
		if self.budget < 0:
			raise OpenAPIImportError("Spec expands too large after resolving $ref")
		if _depth > MAX_NESTING:
			raise OpenAPIImportError("Spec nesting too deep")
		if isinstance(node, list):
			return [self.resolve(x, _stack, _depth + 1) for x in node]
		if not isinstance(node, dict):
			return node
		ref = node.get("$ref")
		if isinstance(ref, str):
			if ref in _stack:
				return {"type": "object", "description": f"(circular reference to {ref.rsplit('/', 1)[-1]})"}
			if len(_stack) >= MAX_REF_DEPTH:
				raise OpenAPIImportError(f"$ref depth exceeds {MAX_REF_DEPTH}")
			target = self.resolve(_pointer_get(self.root, ref), (*_stack, ref), _depth + 1)
			siblings = {k: v for k, v in node.items() if k != "$ref"}
			if siblings and isinstance(target, dict):
				target = {**target, **self.resolve(siblings, _stack, _depth + 1)}
			return target
		return {k: self.resolve(v, _stack, _depth + 1) for k, v in node.items()}


# ----------------------------------------------------------- Swagger 2 upconvert


def _rewrite_refs(node: Any) -> Any:
	if isinstance(node, list):
		return [_rewrite_refs(x) for x in node]
	if isinstance(node, dict):
		out = {}
		for k, v in node.items():
			if k == "$ref" and isinstance(v, str):
				for old, new in (
					("#/definitions/", "#/components/schemas/"),
					("#/parameters/", "#/components/parameters/"),
					("#/responses/", "#/components/responses/"),
				):
					if v.startswith(old):
						v = new + v[len(old) :]
						break
			out[k] = _rewrite_refs(v)
		return out
	return node


def _upconvert(doc: dict) -> dict:
	version = str(doc.get("openapi", ""))
	if version.startswith("3."):
		if not isinstance(doc.get("paths", {}), dict):
			raise OpenAPIImportError("'paths' must be an object")
		return doc
	if str(doc.get("swagger", "")) != "2.0":
		raise OpenAPIImportError("Not an OpenAPI 3.x or Swagger 2.0 document")
	doc = _rewrite_refs(doc)
	out: dict[str, Any] = {"openapi": "3.0.3", "info": doc.get("info") or {}}
	if doc.get("host"):
		schemes = doc.get("schemes") or ["https"]
		out["servers"] = [{"url": f"{schemes[0]}://{doc['host']}{doc.get('basePath', '')}"}]
	elif doc.get("basePath"):
		out["servers"] = [{"url": doc["basePath"]}]
	components: dict[str, Any] = {"schemas": doc.get("definitions") or {}}
	if doc.get("securityDefinitions"):
		components["securitySchemes"] = doc["securityDefinitions"]
	if doc.get("parameters"):
		components["parameters"] = doc["parameters"]
	out["components"] = components
	if "security" in doc:
		out["security"] = doc["security"]
	consumes = doc.get("consumes") or ["application/json"]
	paths = doc.get("paths") or {}
	if not isinstance(paths, dict):
		raise OpenAPIImportError("'paths' must be an object")
	new_paths: dict[str, Any] = {}
	for path, item in paths.items():
		if not isinstance(item, dict):
			continue
		new_item: dict[str, Any] = {}
		for key, val in item.items():
			if key in HTTP_METHODS and isinstance(val, dict):
				new_item[key] = _convert_operation_v2(val, consumes, doc.get("produces"))
			elif key == "parameters" and isinstance(val, list):
				new_item[key] = [_convert_param_v2(p) for p in val]
			else:
				new_item[key] = val
		new_paths[path] = new_item
	out["paths"] = new_paths
	return out


def _convert_param_v2(p: Any) -> Any:
	if not isinstance(p, dict) or "$ref" in p or p.get("in") in ("body", "formData"):
		return p
	p = dict(p)
	schema = {
		k: p.pop(k)
		for k in list(p)
		if k in ("type", "format", "items", "enum", "default", "minimum", "maximum", "pattern")
	}
	p["schema"] = schema
	return p


def _convert_operation_v2(op: dict, consumes: list, produces: Any) -> dict:
	op = dict(op)
	params, body, form = [], None, []
	for p in op.get("parameters") or []:
		if isinstance(p, dict) and p.get("in") == "body":
			body = p
		elif isinstance(p, dict) and p.get("in") == "formData":
			form.append(p)
		else:
			params.append(_convert_param_v2(p))
	op["parameters"] = params
	ctypes = op.get("consumes") or consumes
	if body is not None:
		ct = ctypes[0] if ctypes else "application/json"
		op["requestBody"] = {
			"required": bool(body.get("required")),
			"description": body.get("description", ""),
			"content": {ct: {"schema": body.get("schema") or {}}},
		}
	elif form:
		props = {f["name"]: {k: v for k, v in f.items() if k not in ("name", "in", "required")} for f in form}
		has_file = any(f.get("type") == "file" for f in form)
		op["requestBody"] = {
			"content": {
				"multipart/form-data" if has_file else "application/x-www-form-urlencoded": {
					"schema": {
						"type": "object",
						"properties": props,
						"required": [f["name"] for f in form if f.get("required")],
					}
				}
			}
		}
	responses = {}
	for code, resp in (op.get("responses") or {}).items():
		if isinstance(resp, dict) and "schema" in resp:
			resp = dict(resp)
			pt = (op.get("produces") or produces or ["application/json"])[0]
			resp["content"] = {pt: {"schema": resp.pop("schema")}}
		responses[code] = resp
	op["responses"] = responses
	op.pop("consumes", None)
	op.pop("produces", None)
	return op
