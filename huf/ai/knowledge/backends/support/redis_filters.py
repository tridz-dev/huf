"""Typed-filter translation for the Redis backend (mixed into ``RedisBackend``)."""

from typing import Any

import frappe

from huf.ai.knowledge.filters import (
	FilterCapabilities,
	FilterSpec,
	Leaf,
	UnsupportedFilterError,
	check_supported,
	combine_scope,
)

try:
	from redisvl.query.filter import Tag
except ImportError:  # the backend reports missing dependencies itself
	pass

# Only these are RediSearch TAG fields; anything else is not indexed and cannot be filtered.
_TAG_FILTER_FIELDS = frozenset({"input_id", "input_type", "chunk_id", "source_title"})
REDIS_FILTER_CAPABILITIES = FilterCapabilities(
	operators=frozenset({"eq", "ne", "in", "nin"}), supports_or=True,
)


class RedisFilterMixin:
	def _build_filter_expression(self, filters: dict[str, Any] | None) -> Any:
		"""Build the redisvl filter expression scoping every query to this source."""
		expression = (Tag("site_name") == frappe.local.site) & (
			Tag("knowledge_source") == self.knowledge_source
		)
		if filters:
			for key, value in filters.items():
				expression &= Tag(key) == value
		return expression

	def filter_capabilities(self) -> FilterCapabilities:
		return REDIS_FILTER_CAPABILITIES

	def _leaf_expression(self, leaf: Leaf) -> Any:
		if leaf.field not in _TAG_FILTER_FIELDS:
			raise UnsupportedFilterError(
				f"redis cannot filter on '{leaf.field}'. "
				f"Filterable fields: {', '.join(sorted(_TAG_FILTER_FIELDS))}"
			)
		values = leaf.value if isinstance(leaf.value, tuple) else (leaf.value,)
		if not all(isinstance(v, str) and v for v in values):
			raise UnsupportedFilterError("redis tag filters require non-empty text values")
		tag = Tag(leaf.field)
		value = list(leaf.value) if isinstance(leaf.value, tuple) else leaf.value
		return (tag == value) if leaf.op in ("eq", "in") else (tag != value)

	def _spec_expression(self, spec: FilterSpec) -> Any:
		"""Mandatory site/source tags AND the typed user spec (AND/OR nest under the scope)."""
		expression = (Tag("site_name") == frappe.local.site) & (
			Tag("knowledge_source") == self.knowledge_source
		)
		if spec.root is None:
			return expression

		def walk(node) -> Any:
			if isinstance(node, Leaf):
				return self._leaf_expression(node)
			if node.kind == "not":
				raise UnsupportedFilterError("redis does not support 'not' filters")
			parts = [walk(c) for c in node.children]
			out = parts[0]
			for part in parts[1:]:
				out = (out & part) if node.kind == "and" else (out | part)
			return out

		return expression & walk(spec.root)

	def search_with_filter(self, query: str, top_k: int = 5, spec: Any = None, scope: Any = None):
		combined = combine_scope(scope, spec)
		check_supported(combined, self.filter_capabilities(), type(self).__name__)
		return self._run_search(query, top_k, self._spec_expression(combined))
