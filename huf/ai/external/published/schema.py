# ruff: noqa: TRY003
# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Schema derivation and validation for MCP Published Capability (T07-PR10).

The pure helpers here import no frappe, so they are unit-testable without a bench.
Only ``derive_input_schema`` touches the database, and it imports frappe lazily.
"""

import hashlib
import json

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

TARGET_DOCTYPES = {
	"Procedure": "Agent Procedure",
	"Flow": "Flow Definition",
	"Agent": "Agent",
	"Knowledge": "Knowledge Source",
}
MAX_SCHEMA_BYTES = 64 * 1024

_OPEN_OBJECT = {"type": "object", "properties": {}, "additionalProperties": True}


class SchemaValidationError(ValueError):
	"""A published schema is unusable."""


def parse_schema(value) -> dict | None:
	"""Accept a dict, a JSON string, or empty; return a dict or None."""
	if value is None or value == "":
		return None
	if isinstance(value, str):
		if not value.strip():
			return None
		try:
			value = json.loads(value)
		except ValueError as e:
			raise SchemaValidationError(f"not valid JSON: {e}") from e
	if not isinstance(value, dict):
		raise SchemaValidationError("schema must be a JSON object")
	return value


def _has_remote_ref(node) -> bool:
	if isinstance(node, dict):
		ref = node.get("$ref")
		if isinstance(ref, str) and not ref.startswith("#"):
			return True
		return any(_has_remote_ref(v) for v in node.values())
	if isinstance(node, list):
		return any(_has_remote_ref(v) for v in node)
	return False


def validate_schema(value, *, label: str = "schema", require_object: bool = True) -> dict | None:
	"""Check ``value`` is a valid JSON Schema (draft 2020-12). Remote ``$ref`` is refused so
	validation never fetches anything. Returns the parsed dict (None when empty)."""
	try:
		schema = parse_schema(value)
	except SchemaValidationError as e:
		raise SchemaValidationError(f"{label}: {e}") from e
	if schema is None:
		return None
	if len(json.dumps(schema)) > MAX_SCHEMA_BYTES:
		raise SchemaValidationError(f"{label}: larger than {MAX_SCHEMA_BYTES} bytes")
	if _has_remote_ref(schema):
		raise SchemaValidationError(f"{label}: remote $ref is not allowed")
	from huf.ai.external.published.pattern_guard import unsafe_patterns

	risky = unsafe_patterns(schema)
	if risky:
		raise SchemaValidationError(
			f"{label}: pattern {risky[0][:80]!r} repeats a repeated group (catastrophic backtracking risk)"
		)
	if require_object and schema.get("type") != "object":
		raise SchemaValidationError(f"{label}: top-level type must be 'object'")
	try:
		Draft202012Validator.check_schema(schema)
	except SchemaError as e:
		raise SchemaValidationError(f"{label}: {e.message}") from e
	return schema


def compute_schema_version(input_schema, output_schema) -> str:
	"""Stable short hash of both schemas, used for drift detection at invoke time."""
	blob = json.dumps([input_schema or None, output_schema or None], sort_keys=True, separators=(",", ":"))
	return hashlib.sha256(blob.encode()).hexdigest()[:16]


def derive_procedure_input(input_schema) -> dict:
	"""Procedure inputs are already a JSON Schema on the Agent Procedure contract."""
	try:
		schema = validate_schema(input_schema, label="procedure input_schema")
	except SchemaValidationError:
		schema = None
	return schema or dict(_OPEN_OBJECT)


_FIELD_TYPES = {
	"string": "string",
	"text": "string",
	"number": "number",
	"integer": "integer",
	"int": "integer",
	"boolean": "boolean",
	"bool": "boolean",
	"object": "object",
	"array": "array",
}


def derive_flow_input(definition) -> dict:
	"""Flow input: trigger ``input_schema``, then ``contract.input_schema``, then the trigger ``fields`` list."""
	if isinstance(definition, str):
		try:
			definition = json.loads(definition)
		except ValueError:
			definition = None
	nodes = (definition or {}).get("nodes") if isinstance(definition, dict) else None
	trigger = next(
		(n for n in nodes or [] if isinstance(n, dict) and str(n.get("type") or "").startswith("trigger.")),
		None,
	)
	config = (trigger or {}).get("config") or {}
	explicit = config.get("input_schema")
	if isinstance(explicit, dict):
		try:
			if validate_schema(explicit, label="trigger input_schema"):
				return explicit
		except SchemaValidationError:
			pass
	contract = definition.get("contract") if isinstance(definition, dict) else None
	contract_schema = (contract or {}).get("input_schema") if isinstance(contract, dict) else None
	if isinstance(contract_schema, dict) and contract_schema.get("properties"):
		try:
			if validate_schema(contract_schema, label="contract input_schema"):
				return contract_schema
		except SchemaValidationError:
			pass
	properties, required = {}, []
	for field in config.get("fields") or []:
		if not isinstance(field, dict) or not field.get("name"):
			continue
		properties[str(field["name"])] = {
			"type": _FIELD_TYPES.get(str(field.get("type", "string")).lower(), "string")
		}
		if field.get("required"):
			required.append(str(field["name"]))
	if not properties:
		return dict(_OPEN_OBJECT)
	schema = {"type": "object", "properties": properties, "additionalProperties": False}
	if required:
		schema["required"] = required
	return schema


def derive_agent_input() -> dict:
	return {
		"type": "object",
		"properties": {"input": {"type": "string"}, "conversation_id": {"type": "string"}},
		"required": ["input"],
		"additionalProperties": False,
	}


def derive_knowledge_input() -> dict:
	"""Knowledge retrieval: a query and an optional result count."""
	return {
		"type": "object",
		"properties": {
			"query": {"type": "string", "minLength": 1, "maxLength": 2000},
			"top_k": {"type": "integer", "minimum": 1, "maximum": 20},
		},
		"required": ["query"],
		"additionalProperties": False,
	}


def derive_input_schema(target_type: str, target_name: str) -> dict:
	"""Default input schema for a target (DB lookup for Procedure/Flow)."""
	import frappe

	if target_type == "Agent":
		return derive_agent_input()
	if target_type == "Knowledge":
		return derive_knowledge_input()
	doctype = TARGET_DOCTYPES.get(target_type)
	if not doctype:
		raise SchemaValidationError(f"unknown target type {target_type!r}")
	if target_type == "Procedure":
		return derive_procedure_input(frappe.db.get_value(doctype, target_name, "input_schema"))
	return derive_flow_input(frappe.db.get_value(doctype, target_name, "definition_json"))
