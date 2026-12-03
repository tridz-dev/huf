"""Typed metadata filter contract for knowledge backends.

A filter is a small JSON AST::

	{"and": [
		{"field": "year", "op": "gte", "value": 2024},
		{"field": "dept", "op": "in", "value": ["hr", "it"]},
		{"not": {"field": "status", "op": "eq", "value": "draft"}}
	]}

Legacy flat dicts (``{"author": "x"}``) are converted to an AND of ``eq`` leaves.
Pure module: no Frappe import, safe to unit test without a bench.

Security: field names are validated against ``[A-Za-z0-9_]+`` and values are only
ever bound as SQL parameters. Depth and leaf counts are capped.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from dataclasses import dataclass, field
from typing import Any

MAX_DEPTH = 4
MAX_LEAVES = 50
MAX_IN_VALUES = 200

OPERATORS = frozenset({"eq", "ne", "in", "nin", "gt", "gte", "lt", "lte", "between", "exists", "contains"})
_LIST_OPS = frozenset({"in", "nin"})
_RANGE_OPS = frozenset({"gt", "gte", "lt", "lte"})
_GROUP_KEYS = ("and", "or", "not")
_SAFE_FIELD = re.compile(r"^[A-Za-z0-9_]+$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$")

# Columns stored on the sqlite ``chunks`` table; everything else lives in metadata JSON.
SQLITE_TOP_LEVEL_COLUMNS = ("input_id", "input_type", "source_title", "chunk_index")


class InvalidFilterError(ValueError):
	"""The filter spec is malformed (bad field, operator, value, depth...)."""


class UnsupportedFilterError(ValueError):
	"""The filter is valid but the backend cannot honour it. Never silently ignored."""


@dataclass(frozen=True)
class FilterCapabilities:
	operators: frozenset = frozenset()
	max_depth: int = MAX_DEPTH
	supports_or: bool = False
	supports_not: bool = False
	typed_numeric: bool = False
	typed_date: bool = False

	@property
	def supports_filters(self) -> bool:
		return bool(self.operators)


NO_FILTERS = FilterCapabilities()
LEGACY_EQUALITY = FilterCapabilities(operators=frozenset({"eq"}))
FULL_FILTERS = FilterCapabilities(
	operators=OPERATORS, max_depth=MAX_DEPTH, supports_or=True, supports_not=True,
	typed_numeric=True, typed_date=True,
)


@dataclass(frozen=True)
class Leaf:
	field: str
	op: str
	value: Any = None


@dataclass(frozen=True)
class Group:
	kind: str  # "and" | "or" | "not"
	children: tuple = field(default_factory=tuple)


Node = Leaf | Group


def _is_spec_dict(d: dict) -> bool:
	if len(d) == 1 and next(iter(d)) in _GROUP_KEYS:
		return True
	return "field" in d and "op" in d and set(d) <= {"field", "op", "value"}


def _coerce_scalar(value: Any) -> Any:
	if isinstance(value, _dt.datetime | _dt.date):
		return value.isoformat()
	if value is None or isinstance(value, bool | int | float | str):
		if isinstance(value, float) and value != value:
			raise InvalidFilterError("NaN is not a valid filter value")
		return value
	raise InvalidFilterError(f"Unsupported filter value type: {type(value).__name__}")


def _check_field(name: Any) -> str:
	if not isinstance(name, str) or not _SAFE_FIELD.match(name):
		raise InvalidFilterError(f"Invalid filter field: {name!r}")
	return name


def _parse_leaf(d: dict) -> Leaf:
	name = _check_field(d.get("field"))
	op = d.get("op")
	if op not in OPERATORS:
		raise InvalidFilterError(f"Unknown filter operator: {op!r}")
	if op == "exists":
		value = d.get("value", True)
		if not isinstance(value, bool):
			raise InvalidFilterError("'exists' value must be a boolean")
		return Leaf(name, op, value)
	if "value" not in d:
		raise InvalidFilterError(f"Operator '{op}' requires a value")
	value = d["value"]
	if op in _LIST_OPS:
		if not isinstance(value, list | tuple) or not value:
			raise InvalidFilterError(f"'{op}' requires a non-empty list")
		if len(value) > MAX_IN_VALUES:
			raise InvalidFilterError(f"'{op}' list exceeds {MAX_IN_VALUES} values")
		return Leaf(name, op, tuple(_coerce_scalar(v) for v in value))
	if op == "between":
		if not isinstance(value, list | tuple) or len(value) != 2:
			raise InvalidFilterError("'between' requires [low, high]")
		lo, hi = (_coerce_scalar(v) for v in value)
		if lo is None or hi is None:
			raise InvalidFilterError("'between' bounds cannot be null")
		return Leaf(name, op, (lo, hi))
	value = _coerce_scalar(value)
	if op in _RANGE_OPS and value is None:
		raise InvalidFilterError(f"'{op}' value cannot be null")
	if op == "contains" and not isinstance(value, str):
		raise InvalidFilterError("'contains' requires a string value")
	return Leaf(name, op, value)


class _Counter:
	leaves = 0


def _parse_node(d: Any, depth: int, counter: _Counter) -> Node:
	if depth > MAX_DEPTH:
		raise InvalidFilterError(f"Filter nesting exceeds depth {MAX_DEPTH}")
	if not isinstance(d, dict):
		raise InvalidFilterError("Filter node must be an object")
	group_keys = [k for k in _GROUP_KEYS if k in d]
	if group_keys:
		if len(d) != 1:
			raise InvalidFilterError("Group nodes must have exactly one key (and/or/not)")
		kind = group_keys[0]
		body = d[kind]
		if kind == "not":
			return Group("not", (_parse_node(body, depth + 1, counter),))
		if not isinstance(body, list) or not body:
			raise InvalidFilterError(f"'{kind}' requires a non-empty list")
		return Group(kind, tuple(_parse_node(c, depth + 1, counter) for c in body))
	counter.leaves += 1
	if counter.leaves > MAX_LEAVES:
		raise InvalidFilterError(f"Filter exceeds {MAX_LEAVES} conditions")
	extra = set(d) - {"field", "op", "value"}
	if extra:
		raise InvalidFilterError(f"Unknown filter keys: {sorted(extra)}")
	return _parse_leaf(d)


@dataclass(frozen=True)
class FilterSpec:
	root: Node | None = None

	@property
	def is_empty(self) -> bool:
		return self.root is None

	@classmethod
	def parse(cls, raw: Any) -> FilterSpec:
		"""Parse a spec dict, a JSON string, a legacy flat dict, a FilterSpec, or None."""
		if raw is None or raw == {} or raw == "":
			return cls(None)
		if isinstance(raw, FilterSpec):
			return raw
		if isinstance(raw, str):
			try:
				raw = json.loads(raw)
			except json.JSONDecodeError as e:
				raise InvalidFilterError(f"Filters are not valid JSON: {e.msg}") from e
			if not raw:
				return cls(None)
		if not isinstance(raw, dict):
			raise InvalidFilterError("Filters must be an object")
		if _is_spec_dict(raw):
			return cls(_parse_node(raw, 1, _Counter()))
		# Legacy flat dict: AND of eq.
		if len(raw) > MAX_LEAVES:
			raise InvalidFilterError(f"Filter exceeds {MAX_LEAVES} conditions")
		leaves = []
		for key, value in raw.items():
			_check_field(key)
			if isinstance(value, dict | list | tuple):
				raise InvalidFilterError(f"Legacy filter value for {key!r} must be a scalar")
			leaves.append(Leaf(key, "eq", _coerce_scalar(value)))
		return cls(leaves[0] if len(leaves) == 1 else Group("and", tuple(leaves)))

	def depth(self) -> int:
		def d(n: Node) -> int:
			return 1 if isinstance(n, Leaf) else 1 + max(d(c) for c in n.children)
		return 0 if self.root is None else d(self.root)

	def operators_used(self) -> set[str]:
		out: set[str] = set()
		def walk(n: Node):
			if isinstance(n, Leaf):
				out.add(n.op)
			else:
				out.add(n.kind)
				for c in n.children:
					walk(c)
		if self.root is not None:
			walk(self.root)
		return out

	def is_flat_equality(self) -> bool:
		if self.root is None:
			return True
		leaves = [self.root] if isinstance(self.root, Leaf) else (
			list(self.root.children) if self.root.kind == "and" else [self.root])
		return all(isinstance(x, Leaf) and x.op == "eq" for x in leaves)

	def to_flat_dict(self) -> dict[str, Any]:
		if not self.is_flat_equality():
			raise UnsupportedFilterError("Filter is not a flat equality filter")
		if self.root is None:
			return {}
		leaves = [self.root] if isinstance(self.root, Leaf) else list(self.root.children)
		return {x.field: x.value for x in leaves}


def and_specs(*specs: FilterSpec | None) -> FilterSpec:
	"""AND specs together (scope first). Used to add mandatory scope to user filters."""
	nodes = [s.root for s in specs if s is not None and s.root is not None]
	if not nodes:
		return FilterSpec(None)
	if len(nodes) == 1:
		return FilterSpec(nodes[0])
	return FilterSpec(Group("and", tuple(nodes)))


def combine_scope(scope: Any, user_filters: Any) -> FilterSpec:
	"""Return ``scope AND user_filters``. The scope can only be narrowed, never widened.

	The result is built structurally (not re-parsed), so a user filter such as
	``{"or": [...]}`` stays nested under the scope AND and cannot escape it. The
	combined depth may therefore exceed ``MAX_DEPTH`` by one; that is intentional.
	"""
	return and_specs(FilterSpec.parse(scope), FilterSpec.parse(user_filters))


def check_supported(spec: FilterSpec, caps: FilterCapabilities, backend: str = "backend") -> None:
	"""Raise UnsupportedFilterError when ``spec`` exceeds ``caps``."""
	if spec.is_empty:
		return
	if not caps.supports_filters:
		raise UnsupportedFilterError(f"{backend} does not support metadata filters")
	used = spec.operators_used()
	if "or" in used and not caps.supports_or:
		raise UnsupportedFilterError(f"{backend} does not support 'or' filters")
	if "not" in used and not caps.supports_not:
		raise UnsupportedFilterError(f"{backend} does not support 'not' filters")
	bad = sorted(used - {"and", "or", "not"} - set(caps.operators))
	if bad:
		raise UnsupportedFilterError(f"{backend} does not support filter operators: {', '.join(bad)}")
	if spec.depth() > caps.max_depth + 1:
		raise UnsupportedFilterError(f"{backend} supports filter depth up to {caps.max_depth}")


# --- SQLite compiler -------------------------------------------------------

def _col(name: str, alias: str, top_level: tuple[str, ...]) -> str:
	# ``name`` is validated against [A-Za-z0-9_]+ at parse time, so interpolation is safe.
	_check_field(name)
	if name in top_level:
		return f"{alias}.{name}"
	return f"json_extract({alias}.metadata, '$.{name}')"


def _type_guard(expr: str, value: Any) -> str:
	"""SQLite orders TEXT after numbers, so range ops must only compare like types."""
	if isinstance(value, bool | int | float):
		return f"typeof({expr}) IN ('integer', 'real')"
	return f"typeof({expr}) = 'text'"


def _leaf_sql(leaf: Leaf, expr: str, params: list) -> str:
	op, v = leaf.op, leaf.value
	if op == "eq":
		if v is None:
			return f"{expr} IS NULL"
		params.append(v)
		return f"{expr} = ?"
	if op == "ne":
		if v is None:
			return f"{expr} IS NOT NULL"
		params.append(v)
		return f"{expr} IS NOT ?"
	if op in _LIST_OPS:
		params.extend(v)
		marks = ", ".join("?" * len(v))
		if op == "in":
			return f"{expr} IN ({marks})"
		return f"COALESCE({expr} NOT IN ({marks}), 1)"
	if op in _RANGE_OPS:
		params.append(v)
		sym = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}[op]
		return f"({_type_guard(expr, v)} AND {expr} {sym} ?)"
	if op == "between":
		params.extend(v)
		return f"({_type_guard(expr, v[0])} AND {expr} BETWEEN ? AND ?)"
	if op == "exists":
		return f"{expr} IS NOT NULL" if v else f"{expr} IS NULL"
	if op == "contains":
		params.append(v)
		return f"instr(CAST({expr} AS TEXT), ?) > 0"
	raise InvalidFilterError(f"Unknown filter operator: {op!r}")


def compile_sqlite(
	spec: FilterSpec | Any, alias: str = "c", top_level: tuple[str, ...] = SQLITE_TOP_LEVEL_COLUMNS
) -> tuple[str, list]:
	"""Compile to ``(sql_fragment, params)``; empty spec gives ``("", [])``.

	Params are in placeholder order. The fragment is a single parenthesised boolean
	expression (no leading AND).
	"""
	spec = FilterSpec.parse(spec)
	if spec.root is None:
		return "", []
	params: list = []

	def walk(n: Node) -> str:
		if isinstance(n, Leaf):
			return _leaf_sql(n, _col(n.field, alias, top_level), params)
		if n.kind == "not":
			return f"NOT COALESCE(({walk(n.children[0])}), 0)"
		joiner = " AND " if n.kind == "and" else " OR "
		return "(" + joiner.join(walk(c) for c in n.children) + ")"

	return walk(spec.root), params


SQLITE_CAPABILITIES = FULL_FILTERS


# --- LlamaIndex compiler ---------------------------------------------------

def compile_llamaindex(
	spec: FilterSpec | Any,
	*,
	scope_pairs: Any = (),
	backend: str = "backend",
	typed_date: bool = False,
	emulate_in: bool = False,
	guard: Any = None,
):
	"""Translate the shared filter contract to LlamaIndex ``MetadataFilters``.

	``scope_pairs`` are equality pairs AND-ed in first (mandatory scope). A flat AND of
	leaves stays a flat list; OR groups stay nested under the scope AND so they cannot
	escape it. ``emulate_in`` expands IN/NIN for adapters that lack them. ``guard`` is an
	optional ``(field, value)`` callable that may raise for values an adapter cannot bind.
	``not`` groups and the ``exists``/``contains`` operators raise ``UnsupportedFilterError``.
	Returns ``None`` when there is neither scope nor filter. Imports LlamaIndex lazily.
	"""
	from llama_index.core.vector_stores.types import (
		ExactMatchFilter,
		FilterCondition,
		FilterOperator,
		MetadataFilter,
		MetadataFilters,
	)

	spec = FilterSpec.parse(spec)

	def leaf(lf: Leaf):
		op, value = lf.op, lf.value
		values = value if isinstance(value, tuple) else (value,)
		for v in values:
			if v is None:
				raise UnsupportedFilterError(f"{backend} does not support null filter values")
			if guard is not None:
				guard(lf.field, v)
		if op in _RANGE_OPS or op == "between":
			for v in values:
				if isinstance(v, str) and not typed_date:
					raise UnsupportedFilterError(
						f"{backend} range filters require numeric values (got text for '{lf.field}')"
					)
				if isinstance(v, bool):
					raise UnsupportedFilterError("Range filters do not accept booleans")
		key = lf.field
		if op == "eq":
			return ExactMatchFilter(key=key, value=value)
		if op in ("ne", "gt", "gte", "lt", "lte"):
			operator = {
				"ne": FilterOperator.NE, "gt": FilterOperator.GT, "gte": FilterOperator.GTE,
				"lt": FilterOperator.LT, "lte": FilterOperator.LTE,
			}[op]
			return MetadataFilter(key=key, value=value, operator=operator)
		if op == "between":
			return MetadataFilters(
				filters=[
					MetadataFilter(key=key, value=value[0], operator=FilterOperator.GTE),
					MetadataFilter(key=key, value=value[1], operator=FilterOperator.LTE),
				],
				condition=FilterCondition.AND,
			)
		if op in _LIST_OPS:
			if emulate_in:
				if op == "in":
					return MetadataFilters(
						filters=[ExactMatchFilter(key=key, value=v) for v in value],
						condition=FilterCondition.OR,
					)
				return MetadataFilters(
					filters=[MetadataFilter(key=key, value=v, operator=FilterOperator.NE) for v in value],
					condition=FilterCondition.AND,
				)
			return MetadataFilter(
				key=key, value=list(value),
				operator=FilterOperator.IN if op == "in" else FilterOperator.NIN,
			)
		raise UnsupportedFilterError(f"{backend} does not support filter operator '{op}'")

	def node(n: Node):
		if isinstance(n, Leaf):
			return leaf(n)
		if n.kind == "not":
			raise UnsupportedFilterError(f"{backend} does not support 'not' filters")
		return MetadataFilters(
			filters=[node(c) for c in n.children],
			condition=FilterCondition.AND if n.kind == "and" else FilterCondition.OR,
		)

	out: list[Any] = [ExactMatchFilter(key=k, value=v) for k, v in scope_pairs]
	root = spec.root
	if root is not None:
		if isinstance(root, Group) and root.kind == "and":
			out.extend(node(c) for c in root.children)
		else:
			out.append(node(root))
	return MetadataFilters(filters=out) if out else None
