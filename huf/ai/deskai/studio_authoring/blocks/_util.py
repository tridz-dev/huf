"""Validation helpers shared by every block module (no Frappe access here)."""

# ruff: noqa: TRY003

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from huf.ai.deskai.contracts import ContractError

_ID = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")


def _object(value: Any, required: set[str], optional: set[str] | None = None) -> dict[str, Any]:
	if not isinstance(value, Mapping) or set(value) - required - (optional or set()) or required - set(value):
		given = set(value) if isinstance(value, Mapping) else set()
		extra, missing = sorted(map(str, given - required - (optional or set()))), sorted(required - given)
		hint = (f"; unknown: {', '.join(extra)}" if extra else "") + (f"; missing: {', '.join(missing)}" if missing else "")
		allowed = ", ".join(sorted(required)) + (f" (optional: {', '.join(sorted(optional))})" if optional else "")
		if not isinstance(value, Mapping):
			hint = "; expected an object"
		raise ContractError(f"Expected exactly these fields: {allowed}{hint}")
	return dict(value)


def _list(value: Any, minimum: int, maximum: int, name: str) -> list[Any]:
	if not isinstance(value, list) or not minimum <= len(value) <= maximum:
		raise ContractError(f"{name} must contain between {minimum} and {maximum} items")
	return value


def _id(value: Any) -> str:
	if not isinstance(value, str) or not _ID.fullmatch(value):
		raise ContractError("IDs must use lowercase letters, numbers and underscores")
	return value


def _text(value: Any, maximum: int) -> str:
	if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum or any(c in value for c in "<>{}"):
		raise ContractError(f"Expected plain text of up to {maximum} characters")
	return value.strip()


def sentence_case(label: str) -> str:
	"""Case only: first letter upper, rest lower unless a word is an acronym or has inner capitals."""
	words = label.split(" ")
	out = []
	for n, w in enumerate(words):
		keep = w.isupper() and len(w) > 1 or any(c.isupper() for c in w[1:]) or any(c.isdigit() for c in w)
		out.append(w if keep else (w[:1].upper() + w[1:].lower() if n == 0 else w.lower()))
	return " ".join(out)


def _label(value: Any, maximum: int) -> str:
	return sentence_case(_text(value, maximum))


def spec_object(value: Any, spec: Mapping[str, Any]) -> dict[str, Any]:
	"""`_object` driven by a JSON-Schema-style spec, so the validator and the published schema share one source."""
	required = set(spec.get("required", ()))
	return _object(value, required, set(spec["properties"]) - required)


def string(maximum: int | None = None, description: str = "") -> dict[str, Any]:
	out: dict[str, Any] = {"type": "string"}
	if maximum:
		out["maxLength"] = maximum
	if description:
		out["description"] = description
	return out


def obj(properties: dict[str, Any], required: tuple[str, ...] | list[str] = (), description: str = "") -> dict[str, Any]:
	out: dict[str, Any] = {"type": "object", "properties": properties}
	if required:
		out["required"] = list(required)
	if description:
		out["description"] = description
	return out


def array(items: dict[str, Any], minimum: int = 0, maximum: int | None = None, description: str = "") -> dict[str, Any]:
	out: dict[str, Any] = {"type": "array", "items": items}
	if minimum:
		out["minItems"] = minimum
	if maximum is not None:
		out["maxItems"] = maximum
	if description:
		out["description"] = description
	return out


def enum(values, description: str = "") -> dict[str, Any]:
	out: dict[str, Any] = {"type": "string", "enum": sorted(values) if isinstance(values, set) else list(values)}
	if description:
		out["description"] = description
	return out


BINDING_ID = string(None, "id of a binding declared in bindings")
FIELD_NAME = string(None, "fieldname that is listed in the binding's fields")
