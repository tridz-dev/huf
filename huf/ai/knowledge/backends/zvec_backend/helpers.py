"""Filter-expression helpers and the config schema for the zvec backend."""

import re
from typing import Any

import frappe
from frappe import _

from huf.ai.knowledge.filters import (
	FilterCapabilities,
	FilterSpec,
	Leaf,
	UnsupportedFilterError,
)


# Filter field names must be plain identifiers; values are quoted separately.
VALID_FILTER_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Fields returned by vector searches and mapped onto ChunkResult.
_RETURN_FIELDS = [
	"text",
	"source_title",
	"input_id",
	"input_type",
	"chunk_index",
	"metadata_json",
]

# Scalar fields callers may filter on (all are declared in the schema).
_FILTERABLE_FIELDS = {"source_title", "input_id", "input_type", "chunk_index"}

_METRIC_TYPES = {"cosine": "COSINE", "l2": "L2", "ip": "IP"}


def _quote_filter_value(value: Any) -> str:
	"""Render a filter value as a safe zvec filter-expression literal.

	Strings are wrapped in single quotes with embedded quotes backslash-
	escaped (``o'brien`` -> ``'o\\'brien'``). zvec's filter lexer treats a
	backslash as literal except when it precedes the closing quote, so a
	string ending in a backslash cannot be represented and is rejected.
	"""
	if isinstance(value, bool):
		return "true" if value else "false"
	if isinstance(value, (int, float)):
		return repr(value)
	if not isinstance(value, str):
		frappe.throw(_("zvec filter values must be strings, numbers, or booleans"))
	if value.endswith("\\"):
		frappe.throw(_("zvec filter values may not end with a backslash"))
	return "'" + value.replace("'", "\\'") + "'"


_ZVEC_RANGE_FIELDS = {"chunk_index"}  # the only numeric (INT64) scalar field
_ZVEC_RANGE_SYMBOLS = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
ZVEC_FILTER_CAPABILITIES = FilterCapabilities(
	operators=frozenset({"eq", "ne", "in", "nin", "gt", "gte", "lt", "lte", "between"}),
	supports_or=True,
	typed_numeric=True,
)


def _zvec_leaf_expression(leaf: Leaf) -> str:
	"""Render one typed leaf as a zvec filter expression (injection-safe)."""
	field, op, value = leaf.field, leaf.op, leaf.value
	if field not in _FILTERABLE_FIELDS:
		raise UnsupportedFilterError(
			f"zvec cannot filter on '{field}'. Filterable fields: {', '.join(sorted(_FILTERABLE_FIELDS))}"
		)
	values = value if isinstance(value, tuple) else (value,)
	if any(v is None for v in values):
		raise UnsupportedFilterError("zvec does not support null filter values")
	if op in _ZVEC_RANGE_SYMBOLS or op == "between":
		if field not in _ZVEC_RANGE_FIELDS or any(isinstance(v, str | bool) for v in values):
			raise UnsupportedFilterError(
				f"zvec range filters need a numeric value on: {', '.join(sorted(_ZVEC_RANGE_FIELDS))}"
			)
	if op == "eq":
		return f"{field} = {_quote_filter_value(value)}"
	if op == "ne":
		return f"{field} != {_quote_filter_value(value)}"
	if op in ("in", "nin"):
		items = ", ".join(_quote_filter_value(v) for v in value)
		return f"{field} {'IN' if op == 'in' else 'NOT IN'} ({items})"
	if op in _ZVEC_RANGE_SYMBOLS:
		return f"{field} {_ZVEC_RANGE_SYMBOLS[op]} {_quote_filter_value(value)}"
	if op == "between":
		return f"({field} >= {_quote_filter_value(value[0])} AND {field} <= {_quote_filter_value(value[1])})"
	raise UnsupportedFilterError(f"zvec does not support filter operator '{op}'")


def zvec_expression_from_spec(spec: FilterSpec) -> str | None:
	"""Compile a typed filter spec to a zvec filter string (``None`` when empty)."""
	if spec.root is None:
		return None

	def walk(node) -> str:
		if isinstance(node, Leaf):
			return _zvec_leaf_expression(node)
		if node.kind == "not":
			raise UnsupportedFilterError("zvec does not support 'not' filters")
		joiner = " AND " if node.kind == "and" else " OR "
		return "(" + joiner.join(walk(c) for c in node.children) + ")"

	return walk(spec.root)


def advanced_config_schema() -> list[dict[str, Any]]:
	return [
		{
			"key": "zvec_metric_type",
			"label": "Distance Metric",
			"type": "select",
			"default": "cosine",
			"options": ["cosine", "l2", "ip"],
			"help_text": (
				"Similarity metric for the HNSW vector index. Choose based on how "
				"your embedding model was trained (cosine works for most models). "
				"Only applies when the collection is first created."
			),
		},
		{
			"key": "zvec_hnsw_m",
			"label": "HNSW M",
			"type": "number",
			"default": 16,
			"min": 2,
			"max": 100,
			"help_text": (
				"Number of bi-directional links created for each node. Higher "
				"improves recall at the cost of memory. Only applies when the "
				"collection is first created."
			),
		},
		{
			"key": "zvec_hnsw_ef_construction",
			"label": "HNSW ef_construction",
			"type": "number",
			"default": 200,
			"min": 10,
			"max": 2000,
			"help_text": (
				"Index-time candidate pool size. Higher improves index quality "
				"and recall but slows indexing. Only applies when the collection "
				"is first created."
			),
		},
		{
			"key": "zvec_hnsw_ef",
			"label": "HNSW ef (query)",
			"type": "number",
			"default": 300,
			"min": 1,
			"max": 2000,
			"help_text": (
				"Query-time candidate pool size. Higher improves recall at the cost of query latency."
			),
		},
	]
