"""JSON Schema for each manifest kind, built from its applier's field specs (pure, no database access).

Served by `GET /config/kinds` so a client, a CI linter or an LLM can validate a manifest offline.
"""

from __future__ import annotations

from huf.api.v1.config import schemas
from huf.api.v1.config.appliers import APPLY_ORDER, get_applier
from huf.api.v1.config.schemas import FieldSpec, TableSpec

_JSON_TYPES = {"str": "string", "int": "integer", "float": "number", "bool": "boolean"}


def field_schema(spec: FieldSpec) -> dict:
	out: dict = {"type": _JSON_TYPES[spec.type]}
	if spec.choices:
		out["enum"] = list(spec.choices)
	return out


def table_schema(table: TableSpec) -> dict:
	return {
		"type": "array",
		"items": {
			"type": "object",
			"properties": {k: field_schema(v) for k, v in table.row_fields.items()},
			"required": [table.key],
			"additionalProperties": False,
		},
		"x-key": table.key,
		**({"x-references": table.ref_kind} if table.ref_kind else {}),
	}


def kind_schema(kind: str) -> dict | None:
	"""The JSON Schema of a whole manifest of this kind, or None for an unknown kind."""
	applier = get_applier(kind)
	if applier is None:
		return None
	properties = {k: field_schema(v) for k, v in applier.scalars.items()}
	properties.update({k: table_schema(t) for k, t in applier.tables.items()})
	properties.update(applier.extra_schema_properties())
	return {
		"type": "object",
		"required": ["apiVersion", "kind", "metadata"],
		"properties": {
			"apiVersion": {"const": schemas.API_VERSION},
			"kind": {"const": kind},
			"metadata": {
				"type": "object",
				"required": ["name"],
				"properties": {"name": {"type": "string"}, "bundle": {"type": "string"}},
				"additionalProperties": False,
			},
			"spec": {"type": "object", "properties": properties, "additionalProperties": False},
		},
		"additionalProperties": False,
	}


def describe_kinds() -> list[dict]:
	"""Every kind in apply order with its DocType, whether it reaches a third party, and its schema."""
	out = []
	for order, kind in enumerate(APPLY_ORDER):
		applier = get_applier(kind)
		out.append(
			{
				"kind": kind,
				"doctype": applier.doctype,
				"apply_order": order,
				"external": bool(applier.external),
				"schema": kind_schema(kind),
			}
		)
	return out
