# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Metadata filters for the Couchbase backend.

``compile_query`` turns the shared filter contract (``FilterSpec``) into a Couchbase Search
query over the ``metadata.<field>`` paths. ``matches`` evaluates the same spec against a
returned row, so the backend can verify every hit regardless of how the server applied the
query. Pure module: no Couchbase import.
"""

from typing import Any

from huf.ai.knowledge.filters import FilterCapabilities, Group, Leaf, UnsupportedFilterError

METADATA_PREFIX = "metadata."
CAPABILITIES = FilterCapabilities(
	operators=frozenset({"eq", "ne", "in", "nin", "gt", "gte", "lt", "lte", "between"}),
	supports_or=True,
	supports_not=True,
	typed_numeric=True,
)
_RANGE = {"gt": ("min", False), "gte": ("min", True), "lt": ("max", False), "lte": ("max", True)}


def _unsupported(what: str) -> str:
	return f"couchbase does not support {what}"


def _is_number(value: Any) -> bool:
	return isinstance(value, int | float) and not isinstance(value, bool)


def _eq(path: str, value: Any) -> dict[str, Any]:
	if isinstance(value, bool):
		return {"bool": value, "field": path}
	if _is_number(value):
		return {"min": value, "max": value, "inclusive_min": True, "inclusive_max": True, "field": path}
	return {"term": value, "field": path}


def _range(path: str, op: str, value: Any) -> dict[str, Any]:
	if not _is_number(value):
		raise UnsupportedFilterError(_unsupported(f"non-numeric range values (got {value!r})"))
	side, inclusive = _RANGE[op]
	return {side: value, f"inclusive_{side}": inclusive, "field": path}


def _none_of(queries: list[dict[str, Any]]) -> dict[str, Any]:
	return {"must_not": {"disjuncts": queries}}


def _leaf(leaf: Leaf) -> dict[str, Any]:
	path, op, value = METADATA_PREFIX + leaf.field, leaf.op, leaf.value
	if op == "eq":
		return _eq(path, value)
	if op == "ne":
		return _none_of([_eq(path, value)])
	if op == "in":
		return {"disjuncts": [_eq(path, v) for v in value]}
	if op == "nin":
		return _none_of([_eq(path, v) for v in value])
	if op in _RANGE:
		return _range(path, op, value)
	if op == "between":
		return {"conjuncts": [_range(path, "gte", value[0]), _range(path, "lte", value[1])]}
	raise UnsupportedFilterError(_unsupported(f"the '{op}' filter operator"))


def _node(node: Leaf | Group) -> dict[str, Any]:
	if isinstance(node, Leaf):
		return _leaf(node)
	parts = [_node(child) for child in node.children]
	if node.kind == "and":
		return {"conjuncts": parts}
	if node.kind == "or":
		return {"disjuncts": parts}
	if node.kind == "not":
		return _none_of(parts)
	raise UnsupportedFilterError(_unsupported(f"'{node.kind}' groups"))


def compile_query(spec_root: Leaf | Group | None, scope_pairs: list[tuple[str, Any]]) -> dict[str, Any]:
	"""Search query: the mandatory scope pairs AND the user filter (OR groups stay nested)."""
	parts = [_eq(METADATA_PREFIX + key, value) for key, value in scope_pairs]
	if spec_root is not None:
		parts.append(_node(spec_root))
	if not parts:
		return {}
	return parts[0] if len(parts) == 1 else {"conjuncts": parts}


def _leaf_matches(leaf: Leaf, metadata: dict[str, Any]) -> bool:
	present = leaf.field in metadata and metadata[leaf.field] is not None
	actual, op, value = metadata.get(leaf.field), leaf.op, leaf.value
	if op in ("ne", "nin"):
		values = value if op == "nin" else (value,)
		return not (present and any(_same(actual, v) for v in values))
	if not present:
		return False
	if op == "eq":
		return _same(actual, value)
	if op == "in":
		return any(_same(actual, v) for v in value)
	if not _is_number(actual):
		return False
	if op == "between":
		return value[0] <= actual <= value[1]
	return {"gt": actual > value, "gte": actual >= value, "lt": actual < value, "lte": actual <= value}[op]


def _same(actual: Any, expected: Any) -> bool:
	if isinstance(actual, bool) or isinstance(expected, bool):
		return actual is expected
	if _is_number(actual) and _is_number(expected):
		return actual == expected
	return type(actual) is type(expected) and actual == expected


def matches(node: Leaf | Group | None, metadata: dict[str, Any]) -> bool:
	"""True when ``metadata`` satisfies the filter. ``None`` (no filter) matches everything."""
	if node is None:
		return True
	if isinstance(node, Leaf):
		return _leaf_matches(node, metadata)
	results = [matches(child, metadata) for child in node.children]
	if node.kind == "and":
		return all(results)
	if node.kind == "or":
		return any(results)
	return not any(results)
