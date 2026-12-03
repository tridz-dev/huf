"""JSON Schema -> simplified schema -> flat Huf parameter list."""

from __future__ import annotations

from typing import Any

HUF_TYPES = ("string", "integer", "number", "boolean", "array", "object")
_MAX_DEPTH = 30


def simplify_schema(schema: Any, _depth: int = 0) -> dict:
	"""Return a schema with allOf merged, oneOf/anyOf collapsed and nullable removed.

	Expects an already $ref-resolved schema.
	"""
	if not isinstance(schema, dict) or _depth > _MAX_DEPTH:
		return {}
	s = dict(schema)
	note = None

	if isinstance(s.get("allOf"), list):
		merged: dict = {}
		required: list = []
		for part in s.pop("allOf"):
			part = simplify_schema(part, _depth + 1)
			required += part.get("required") or []
			props = {**(merged.get("properties") or {}), **(part.get("properties") or {})}
			merged.update({k: v for k, v in part.items() if k not in ("properties", "required")})
			if props:
				merged["properties"] = props
		props = {**(merged.get("properties") or {}), **(s.get("properties") or {})}
		s = {**merged, **s}
		if props:
			s["properties"] = props
		required += s.get("required") or []
		if required:
			s["required"] = list(dict.fromkeys(required))

	for key in ("oneOf", "anyOf"):
		if isinstance(s.get(key), list):
			variants = [v for v in s.pop(key) if isinstance(v, dict)]
			non_null = [v for v in variants if v.get("type") != "null"]
			chosen = simplify_schema(non_null[0], _depth + 1) if non_null else {}
			if len(non_null) > 1:
				note = f"(one of {len(non_null)} variants; first used)"
			s = {**chosen, **{k: v for k, v in s.items() if k not in chosen or k == "description"}}

	t = s.get("type")
	if isinstance(t, list):  # 3.1: ["string", "null"]
		non_null = [x for x in t if x != "null"]
		s["type"] = non_null[0] if non_null else "object"
		s["nullable"] = "null" in t
	if s.get("nullable") is True and s.get("type") is None:
		s["type"] = "object"
	if "type" not in s:
		s["type"] = "object" if "properties" in s else ("array" if "items" in s else "string")

	if isinstance(s.get("properties"), dict):
		s["properties"] = {k: simplify_schema(v, _depth + 1) for k, v in s["properties"].items()}
	if isinstance(s.get("items"), dict):
		s["items"] = simplify_schema(s["items"], _depth + 1)
	if note:
		s["description"] = f"{s.get('description', '')} {note}".strip()
	return s


def _huf_type(schema: dict) -> str:
	t = schema.get("type")
	return t if t in HUF_TYPES else "string"


def flatten_schema(schema: Any, required_override: list | None = None) -> list[dict]:
	"""Flatten an object schema to Huf params; nested objects/arrays stay as JSON types.

	Non-object top-level schemas yield a single ``body`` param.
	"""
	if not schema:
		return []
	s = simplify_schema(schema)
	if s.get("type") == "object" and isinstance(s.get("properties"), dict):
		required = set(required_override if required_override is not None else s.get("required") or [])
		return [_param(name, sub, name in required) for name, sub in s["properties"].items()]
	return [_param("body", s, True)]


def _param(name: str, schema: dict, required: bool) -> dict:
	p: dict[str, Any] = {
		"fieldname": name,
		"type": _huf_type(schema),
		"required": bool(required),
		"description": str(schema.get("description") or ""),
	}
	if isinstance(schema.get("enum"), list):
		p["options"] = [str(x) for x in schema["enum"]]
	if "default" in schema:
		p["default"] = schema["default"]
	if schema.get("type") == "array" and isinstance(schema.get("items"), dict):
		p["items_type"] = _huf_type(schema["items"])
	return p
