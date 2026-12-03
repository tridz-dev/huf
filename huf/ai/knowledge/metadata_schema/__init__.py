"""Typed metadata schema for Knowledge Sources (pure: no Frappe import).

A schema is a list of field dicts::

	{"fieldname": "year", "label": "Year", "type": "number", "operators": ["gte"],
	 "allowed_values": [], "source": "manual", "required": False, "description": ""}

Used to validate per-input metadata values, to validate agent filters
(``knowledge_search``) and to describe filterable fields to agents.
"""

from __future__ import annotations

import json
import math
import re
from datetime import date, datetime
from typing import Any

from ..filters import (
	FilterSpec,
	Group,
	InvalidFilterError,
	Leaf,
)

FIELD_TYPES = ("string", "number", "date", "boolean", "enum")
FIELD_SOURCES = ("manual", "extracted", "decision_tag")

DEFAULT_OPERATORS = {
	"string": ("eq", "ne", "in", "nin", "contains", "exists"),
	"number": ("eq", "ne", "in", "nin", "gt", "gte", "lt", "lte", "between", "exists"),
	"date": ("eq", "ne", "gt", "gte", "lt", "lte", "between", "exists"),
	"boolean": ("eq", "ne", "exists"),
	"enum": ("eq", "ne", "in", "nin", "exists"),
}

# Keys the indexer/backends own; user metadata may never use them.
RESERVED_KEYS = frozenset(
	{
		"input_id", "input_type", "source_title", "chunk_index", "page", "page_end",
		"page_offsets", "char_start", "char_end", "text", "title", "source", "ref",
		"score", "id", "name", "embedding", "vector",
	}
)

MAX_FIELDS = 50
MAX_ENUM_VALUES = 200
MAX_STRING_LEN = 500
MAX_METADATA_BYTES = 8192

_FIELDNAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$")
_TRUE = {"true", "1", "yes"}
_FALSE = {"false", "0", "no"}


class MetadataSchemaError(ValueError):
	"""Schema definition, metadata value or filter does not conform."""


def normalize_field(raw: dict) -> dict:
	"""Validate one schema field definition and fill defaults. Raises MetadataSchemaError."""
	if not isinstance(raw, dict):
		raise MetadataSchemaError("Metadata field must be an object")
	name = str(raw.get("fieldname") or "").strip()
	if not _FIELDNAME.match(name):
		raise MetadataSchemaError(
			f"Invalid metadata fieldname {name!r}: use letters, digits and underscores, starting with a letter"
		)
	if name.lower() in RESERVED_KEYS:
		raise MetadataSchemaError(f"'{name}' is a reserved metadata key")
	ftype = raw.get("type") or "string"
	if ftype not in FIELD_TYPES:
		raise MetadataSchemaError(f"Field '{name}': unknown type {ftype!r}")
	source = raw.get("source") or "manual"
	if source not in FIELD_SOURCES:
		raise MetadataSchemaError(f"Field '{name}': unknown source {source!r}")

	allowed = _as_list(raw.get("allowed_values"))
	if ftype == "enum":
		if not allowed:
			raise MetadataSchemaError(f"Field '{name}': enum fields need allowed_values")
		if len(allowed) > MAX_ENUM_VALUES:
			raise MetadataSchemaError(f"Field '{name}': at most {MAX_ENUM_VALUES} allowed values")
	elif allowed:
		raise MetadataSchemaError(f"Field '{name}': allowed_values only apply to enum fields")

	defaults = DEFAULT_OPERATORS[ftype]
	ops = _as_list(raw.get("operators")) or list(defaults)
	bad = [o for o in ops if o not in defaults]
	if bad:
		raise MetadataSchemaError(f"Field '{name}': operator(s) {bad} not valid for type {ftype}")

	return {
		"fieldname": name,
		"label": (raw.get("label") or name).strip(),
		"type": ftype,
		"allowed_values": allowed,
		"operators": ops,
		"source": source,
		"required": 1 if raw.get("required") else 0,
		"description": (raw.get("description") or "").strip(),
	}


def normalize_schema(fields: list) -> list[dict]:
	"""Validate a whole schema (duplicates, size)."""
	if not isinstance(fields, list | tuple):
		raise MetadataSchemaError("Schema must be a list of fields")
	if len(fields) > MAX_FIELDS:
		raise MetadataSchemaError(f"At most {MAX_FIELDS} metadata fields are allowed")
	out, seen = [], set()
	for raw in fields:
		field = normalize_field(raw)
		key = field["fieldname"].lower()
		if key in seen:
			raise MetadataSchemaError(f"Duplicate metadata field '{field['fieldname']}'")
		seen.add(key)
		out.append(field)
	return out


def _as_list(value: Any) -> list:
	if value is None or value == "":
		return []
	if isinstance(value, str):
		stripped = value.strip()
		if stripped.startswith("["):
			try:
				parsed = json.loads(stripped)
				if isinstance(parsed, list):
					return [v for v in parsed if v not in (None, "")]
			except ValueError:
				pass
		parts = re.split(r"[\n,]", value)
		return [p.strip() for p in parts if p.strip()]
	if isinstance(value, list | tuple):
		return [v for v in value if v not in (None, "")]
	raise MetadataSchemaError("Expected a list")


def parse_metadata_json(raw: Any) -> dict:
	"""Parse a ``metadata_json`` value (dict, JSON string or empty) into a dict."""
	if raw in (None, ""):
		return {}
	if isinstance(raw, str):
		try:
			raw = json.loads(raw)
		except ValueError as e:
			raise MetadataSchemaError(f"metadata is not valid JSON: {e}") from e
	if not isinstance(raw, dict):
		raise MetadataSchemaError("metadata must be a JSON object")
	return raw


def coerce_value(field: dict, value: Any) -> Any:
	"""Coerce one value to the field type (strict where ambiguity would corrupt filters)."""
	name, ftype = field["fieldname"], field["type"]
	if ftype == "number":
		if isinstance(value, bool):
			raise MetadataSchemaError(f"'{name}' must be a number")
		if isinstance(value, int | float):
			num = value
		else:
			try:
				num = float(str(value).strip())
			except ValueError as e:
				raise MetadataSchemaError(f"'{name}' must be a number") from e
		if isinstance(num, float) and (math.isnan(num) or math.isinf(num)):
			raise MetadataSchemaError(f"'{name}' must be a finite number")
		return int(num) if float(num).is_integer() else num
	if ftype == "boolean":
		if isinstance(value, bool):
			return value
		if isinstance(value, int) and value in (0, 1):
			return bool(value)
		text = str(value).strip().lower()
		if text in _TRUE:
			return True
		if text in _FALSE:
			return False
		raise MetadataSchemaError(f"'{name}' must be true or false")
	if ftype == "date":
		if isinstance(value, datetime | date):
			return value.isoformat()
		text = str(value).strip()
		if not _ISO_DATE.match(text):
			raise MetadataSchemaError(f"'{name}' must be an ISO date (YYYY-MM-DD)")
		return text
	# string / enum
	if isinstance(value, bool | dict | list) or value is None:
		raise MetadataSchemaError(f"'{name}' must be text")
	text = str(value).strip()
	if len(text) > MAX_STRING_LEN:
		raise MetadataSchemaError(f"'{name}' is longer than {MAX_STRING_LEN} characters")
	if ftype == "enum" and text not in [str(v) for v in field["allowed_values"]]:
		raise MetadataSchemaError(
			f"'{name}' must be one of: {', '.join(str(v) for v in field['allowed_values'])}"
		)
	return text


def check_reserved(metadata: dict) -> None:
	bad = sorted(k for k in metadata if str(k).lower() in RESERVED_KEYS)
	if bad:
		raise MetadataSchemaError(f"Reserved metadata key(s) not allowed: {', '.join(bad)}")


def validate_metadata(metadata: Any, schema: list[dict] | None, enforce: bool = False) -> dict:
	"""Validate/coerce per-input metadata.

	Always: must be an object, no reserved keys, keys are safe filter names,
	size capped. With a schema, declared fields are type-coerced and required
	fields enforced; undeclared keys are rejected only when ``enforce``.
	"""
	data = parse_metadata_json(metadata)
	if len(json.dumps(data, default=str)) > MAX_METADATA_BYTES:
		raise MetadataSchemaError(f"metadata exceeds {MAX_METADATA_BYTES} bytes")
	check_reserved(data)
	for key in data:
		if not re.match(r"^[A-Za-z0-9_]+$", str(key)):
			raise MetadataSchemaError(f"Invalid metadata key {key!r}")
	if not schema:
		return data
	by_name = {f["fieldname"]: f for f in schema}
	out = {}
	for key, value in data.items():
		field = by_name.get(key)
		if field is None:
			if enforce:
				raise MetadataSchemaError(f"Unknown metadata field '{key}' (not in the source's schema)")
			out[key] = value
			continue
		if value is None:
			continue
		out[key] = coerce_value(field, value)
	if enforce:
		missing = [f["fieldname"] for f in schema if f.get("required") and out.get(f["fieldname"]) is None]
		if missing:
			raise MetadataSchemaError(f"Missing required metadata: {', '.join(missing)}")
	return out


def validate_filter(spec: FilterSpec, schema: list[dict]) -> None:
	"""Validate a parsed filter against a schema: unknown field, disallowed operator or bad value."""
	if spec.is_empty or not schema:
		return
	by_name = {f["fieldname"]: f for f in schema}
	# Fields indexed by the pipeline itself stay filterable.
	builtin = {"input_id", "input_type", "source_title", "chunk_index", "page"}

	def check_leaf(leaf: Leaf):
		if leaf.field in builtin and leaf.field not in by_name:
			return
		field = by_name.get(leaf.field)
		if field is None:
			raise MetadataSchemaError(
				f"Unknown filter field '{leaf.field}'. Available: {', '.join(sorted(by_name)) or 'none'}"
			)
		if leaf.op not in field["operators"]:
			raise MetadataSchemaError(
				f"Operator '{leaf.op}' is not allowed on '{leaf.field}'. Allowed: {', '.join(field['operators'])}"
			)
		if leaf.op == "exists":
			return
		values = leaf.value if isinstance(leaf.value, tuple) else (leaf.value,)
		for v in values:
			if leaf.op == "contains":
				continue
			coerce_value(field, v)

	def walk(node):
		if isinstance(node, Leaf):
			check_leaf(node)
		elif isinstance(node, Group):
			for c in node.children:
				walk(c)

	walk(spec.root)


def parse_and_validate_filter(raw: Any, schema: list[dict]) -> FilterSpec:
	spec = FilterSpec.parse(raw)
	validate_filter(spec, schema)
	return spec


def describe_schema_text(schema: list[dict], samples: dict[str, list] | None = None) -> str:
	"""Human/agent readable field listing."""
	lines = []
	for f in schema:
		line = f"  - {f['fieldname']} ({f['type']}): operators {', '.join(f['operators'])}"
		if f.get("description"):
			line += f". {f['description']}"
		if f["type"] == "enum":
			line += f". Values: {', '.join(str(v) for v in f['allowed_values'])}"
		elif samples and samples.get(f["fieldname"]):
			line += f". Example values: {', '.join(str(v) for v in samples[f['fieldname']])}"
		lines.append(line)
	return "\n".join(lines)


__all__ = [
	"DEFAULT_OPERATORS",
	"RESERVED_KEYS",
	"InvalidFilterError",
	"MetadataSchemaError",
	"coerce_value",
	"describe_schema_text",
	"normalize_field",
	"normalize_schema",
	"parse_and_validate_filter",
	"validate_filter",
	"validate_metadata",
]
