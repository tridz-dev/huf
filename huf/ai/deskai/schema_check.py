"""Path-aware structural checker for the JSON-Schema subset DeskAI publishes to the model.

It exists so a rejected proposal names every problem at once: where it is (pages[0].layout[2].kind), what was
given and what is allowed. It only checks shape (types, enums, required/unknown keys, sizes); meaning that needs
the database (DocTypes, fields, permissions) stays in the existing validators, which run after it passes.

Keys starting with ``x-`` are internal hints and are removed by ``export``.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable, Mapping
from typing import Any

from huf.ai.deskai.contracts import SchemaError

# Wrong words the model reliably picks. Never accepted; only used to word the suggestion.
SYNONYMS = {"type": "kind", "name": "title", "text": "title", "route": "path", "columns": "fields", "col": "columns"}
_PY = {"object": Mapping, "array": list, "string": str, "boolean": bool, "integer": int, "number": (int, float)}


def export(schema: Any) -> Any:
	"""A copy without internal ``x-`` hints; safe to hand to a provider."""
	if isinstance(schema, dict):
		return {k: export(v) for k, v in schema.items() if not k.startswith("x-")}
	if isinstance(schema, list):
		return [export(v) for v in schema]
	return schema


def _short(value: Any) -> str:
	text = repr(value)
	return text if len(text) <= 48 else text[:45] + "..."


def _kind_of(value: Any) -> str:
	if isinstance(value, bool):
		return "boolean"
	if isinstance(value, int):
		return "integer"
	if isinstance(value, float):
		return "number"
	if isinstance(value, str):
		return "string"
	if isinstance(value, Mapping):
		return "object"
	if isinstance(value, list):
		return "array"
	return "null"


def type_ok(value: Any, expected: str) -> bool:
	if expected in {"integer", "number"} and isinstance(value, bool):
		return False
	return isinstance(value, _PY[expected])


def suggest(key: str, allowed) -> str:
	allowed = sorted(allowed)
	target = SYNONYMS.get(key)
	if target in allowed:
		return f"; did you mean '{target}'?"
	prefix = [a for a in allowed if len(str(key)) >= 3 and (a.startswith(str(key)) or str(key).startswith(a))]
	close = prefix or difflib.get_close_matches(str(key), allowed, n=1, cutoff=0.6)
	return f"; did you mean '{close[0]}'?" if close else ""


class Checker:
	def __init__(self, hooks: dict[str, Callable[[Any, str, "Checker"], None]] | None = None):
		self.errors: list[str] = []
		self.hooks = hooks or {}

	def add(self, path: str, message: str) -> None:
		self.errors.append(f"{path or '(root)'}: {message}")

	def check(self, value: Any, schema: dict, path: str = "") -> None:
		if schema.get("x-hook") in self.hooks:
			self.hooks[schema["x-hook"]](value, path, self)
			return
		expected = schema.get("type")
		accepts = schema.get("x-accepts") or ([expected] if expected else [])
		if accepts and not any(type_ok(value, t) for t in accepts):
			self.add(path, f"expected {' or '.join(accepts)}, got {_kind_of(value)} {_short(value)}")
			return
		if isinstance(value, Mapping) and expected == "object" and "properties" in schema:
			self._object(value, schema, path)
		elif isinstance(value, Mapping) and "x-object" in schema:
			self.check(value, schema["x-object"], path)
		elif isinstance(value, list) and expected == "array":
			self._array(value, schema, path)
		elif isinstance(value, str):
			self._string(value, schema, path)
		elif isinstance(value, int) and not isinstance(value, bool) and expected in {"integer", "number"}:
			low, high = schema.get("minimum"), schema.get("maximum")
			if (low is not None and value < low) or (high is not None and value > high):
				self.add(path, f"got {value}; allowed range {low} to {high}")

	def _string(self, value: str, schema: dict, path: str) -> None:
		if "enum" in schema and value not in schema["enum"]:
			self.add(path, f"got {_short(value)}; allowed: {', '.join(map(str, schema['enum']))}")
		elif "maxLength" in schema and len(value.strip()) > schema["maxLength"]:
			self.add(path, f"text is {len(value.strip())} characters; at most {schema['maxLength']}")
		elif "pattern" in schema and not re.fullmatch(schema["pattern"], value):
			self.add(path, f"got {_short(value)}; must match {schema.get('x-pattern-hint') or schema['pattern']}")
		elif "minLength" in schema and len(value.strip()) < schema["minLength"]:
			self.add(path, "must not be empty")

	def _array(self, value: list, schema: dict, path: str) -> None:
		low, high = schema.get("minItems", 0), schema.get("maxItems")
		if len(value) < low or (high is not None and len(value) > high):
			self.add(path, f"has {len(value)} item(s); needs {low} to {high if high is not None else 'any number'}")
		item = schema.get("items")
		if item:
			for index, element in enumerate(value[: high + 1 if high is not None else None]):
				self.check(element, item, f"{path}[{index}]")

	def _object(self, value: Mapping, schema: dict, path: str) -> None:
		props = schema["properties"]
		required = schema.get("required", [])
		for key in value:
			if not isinstance(key, str) or key not in props:
				self.add(path, f"unknown key {_short(key)}{suggest(str(key), props)}; allowed: {', '.join(props)}")
		for key in required:
			if key not in value:
				self.add(path, f"missing required key '{key}'; required: {', '.join(required)}")
		for key, sub in props.items():
			if key in value:
				self.check(value[key], sub, f"{path}.{key}" if path else key)
