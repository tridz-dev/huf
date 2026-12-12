# ruff: noqa: TRY003
"""Turn a loaded OpenAPI document into a list of normalized OperationSpec."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

from huf.ai.openapi_import.parser import (
	HTTP_METHODS,
	MAX_OPERATIONS,
	OpenAPIImportError,
	RefResolver,
	load_spec,
)
from huf.ai.openapi_import.schema_flatten import simplify_schema

MAX_NAME_LEN = 64
_SUPPORTED_BODY = ("application/json", "application/x-www-form-urlencoded")


@dataclass
class OperationSpec:
	operation_id: str
	method: str
	path: str
	summary: str = ""
	description: str = ""
	tags: list = field(default_factory=list)
	params: list = field(default_factory=list)  # {name,in,required,description,schema}
	request_body: dict | None = None  # {content_type, schema, required}
	response_schema: dict | None = None
	security: list = field(default_factory=list)
	servers: list = field(default_factory=list)
	deprecated: bool = False
	unsupported: list = field(default_factory=list)

	def to_dict(self) -> dict:
		return asdict(self)


def _slug(text: str) -> str:
	return re.sub(r"[^a-zA-Z0-9]+", "_", text).strip("_").lower()


def _unique_name(base: str, used: set) -> str:
	base = (base or "operation")[:MAX_NAME_LEN]
	name, n = base, 2
	while name in used:
		suffix = f"_{n}"
		name = base[: MAX_NAME_LEN - len(suffix)] + suffix
		n += 1
	used.add(name)
	return name


def _merge_params(path_params: list, op_params: list, res: RefResolver) -> list:
	merged: dict[tuple, dict] = {}
	for raw in list(path_params) + list(op_params):
		p = res.resolve(raw)
		if (
			not isinstance(p, dict)
			or not p.get("name")
			or p.get("in") not in ("path", "query", "header", "cookie")
		):
			continue
		merged[(p["name"], p["in"])] = {
			"name": str(p["name"]),
			"in": p["in"],
			"required": bool(p.get("required")) or p["in"] == "path",
			"description": str(p.get("description") or ""),
			"schema": simplify_schema(p.get("schema") or {}),
		}
	return list(merged.values())


def _pick_response(responses: Any, res: RefResolver) -> dict | None:
	if not isinstance(responses, dict):
		return None
	codes = sorted((c for c in responses if str(c).startswith("2")), key=str) or (
		["default"] if "default" in responses else []
	)
	for code in codes:
		resp = res.resolve(responses[code])
		content = resp.get("content") if isinstance(resp, dict) else None
		if isinstance(content, dict):
			media = content.get("application/json") or next(iter(content.values()), None)
			if isinstance(media, dict) and media.get("schema"):
				return simplify_schema(media["schema"])
	return None


def normalize_spec(doc: dict) -> list[OperationSpec]:
	"""Normalize an already-loaded doc (see parser.load_spec)."""
	try:
		return _normalize(doc)
	except OpenAPIImportError:
		raise
	except Exception as e:
		raise OpenAPIImportError(f"Invalid spec: {type(e).__name__}") from e


def parse_openapi(source: str | bytes | dict) -> list[OperationSpec]:
	"""Load + normalize in one call."""
	return normalize_spec(load_spec(source))


def _normalize(doc: dict) -> list[OperationSpec]:
	res = RefResolver(doc)
	paths = doc.get("paths") or {}
	root_servers = [s.get("url") for s in doc.get("servers") or [] if isinstance(s, dict) and s.get("url")]
	root_security = doc.get("security") or []
	ops: list[OperationSpec] = []
	used: set = set()
	count = 0

	for path, item in paths.items():
		if isinstance(item, dict) and isinstance(item.get("$ref"), str):
			item = res.resolve(item)
		if not isinstance(item, dict) or not str(path).startswith("/"):
			continue
		item_servers = [
			s.get("url") for s in item.get("servers") or [] if isinstance(s, dict) and s.get("url")
		]
		for method in HTTP_METHODS:
			op = item.get(method)
			if not isinstance(op, dict):
				continue
			count += 1
			if count > MAX_OPERATIONS:
				raise OpenAPIImportError(f"Spec has more than {MAX_OPERATIONS} operations")
			unsupported = []
			if op.get("callbacks"):
				unsupported.append("callbacks")
			body = None
			rb = res.resolve(op["requestBody"]) if op.get("requestBody") else None
			if isinstance(rb, dict) and isinstance(rb.get("content"), dict) and rb["content"]:
				content = rb["content"]
				ct = next((c for c in _SUPPORTED_BODY if c in content), None)
				if ct is None:
					first = next(iter(content))
					unsupported.append(f"request body {first}")
					ct = first
				media = content[ct] if isinstance(content[ct], dict) else {}
				body = {
					"content_type": ct,
					"schema": simplify_schema(media.get("schema") or {}),
					"required": bool(rb.get("required")),
				}
			raw_id = op.get("operationId")
			base = _slug(str(raw_id)) if raw_id else f"{method}_{_slug(path)}"
			ops.append(
				OperationSpec(
					operation_id=_unique_name(base, used),
					method=method.upper(),
					path=path,
					summary=str(op.get("summary") or ""),
					description=str(op.get("description") or ""),
					tags=[str(t) for t in op.get("tags") or []],
					params=_merge_params(item.get("parameters") or [], op.get("parameters") or [], res),
					request_body=body,
					response_schema=_pick_response(op.get("responses"), res),
					security=(op["security"] if "security" in op else root_security) or [],
					servers=[
						s.get("url") for s in op.get("servers") or [] if isinstance(s, dict) and s.get("url")
					]
					or item_servers
					or root_servers,
					deprecated=bool(op.get("deprecated")),
					unsupported=unsupported,
				)
			)
	return ops
