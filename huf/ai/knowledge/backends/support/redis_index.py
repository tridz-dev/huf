"""Index naming and shared-index safety for the Redis backend.

The index name carries the site, so two sites on one Redis never share an index. Indexes
created before that keep their old name while they still hold this source's chunks.
"""

import frappe
from frappe import _


def _escape_tag(value: str) -> str:
	from ..redis_backend import _escape_tag as escape

	return escape(value)


class RedisIndexMixin:
	def _scoped_index_name(self) -> str:
		"""Index name unique to this site and source: two sites on one Redis never share an index."""
		return f"{self.index_prefix}_{frappe.scrub(frappe.local.site)}_{frappe.scrub(self.knowledge_source)}"

	def _legacy_index_name(self) -> str:
		return f"{self.index_prefix}_{frappe.scrub(self.knowledge_source)}"

	def _index_exists(self, name: str) -> bool:
		try:
			self.redis_client.ft(name).info()
			return True
		except Exception:
			return False

	def _holds_own_docs(self, name: str) -> bool:
		from redis.commands.search.query import Query

		try:
			res = self.redis_client.ft(name).search(
				Query(
					f"@site_name:{{{_escape_tag(frappe.local.site)}}} "
					f"@knowledge_source:{{{_escape_tag(self.knowledge_source)}}}"
				).paging(0, 0)
			)
			return int(res.total) > 0
		except Exception:
			return False

	def _resolve_index_name(self) -> str:
		"""Site-scoped name; the pre-scoping shared name only while it still holds this source's chunks."""
		scoped = self._scoped_index_name()
		legacy = self._legacy_index_name()
		if not self._index_exists(scoped) and self._index_exists(legacy) and self._holds_own_docs(legacy):
			return legacy
		return scoped

	def _refuse_shared_dimension_change(self) -> bool:
		"""True when the index must be recreated at a new width; throws when other sources still use it."""
		live_dim = self._index_dimension()
		if live_dim is None or live_dim == self.dimension:
			return False
		# The index may be shared by other sites/sources: only replace it when no document of
		# another site/source remains, and never delete documents with it.
		total = int(self.redis_client.ft(self.index_name).info().get("num_docs", 1) or 0)
		from redis.commands.search.query import Query

		own_query = (
			f"@site_name:{{{_escape_tag(frappe.local.site)}}} "
			f"@knowledge_source:{{{_escape_tag(self.knowledge_source)}}}"
		)
		own = int(self.redis_client.ft(self.index_name).search(Query(own_query).paging(0, 0)).total or 0)
		if total - own > 0:
			frappe.throw(
				_(
					"The Redis index {0} stores {1}-dimension vectors and still holds documents of other "
					"sources or sites, so it cannot change to {2}. Use a different index name for this source."
				).format(self.index_name, live_dim, self.dimension)
			)
		return True

	def check_rebuild_safe(self) -> None:
		if self._initialized and self.index:
			self._refuse_shared_dimension_change()
