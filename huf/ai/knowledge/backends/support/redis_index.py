"""Shared-index safety for the Redis backend.

The index name is shared by every site using it, so a dimension change is refused while
documents of other sites or sources remain.
"""

import frappe
from frappe import _


def _escape_tag(value: str) -> str:
	from ..redis_backend import _escape_tag as escape

	return escape(value)


class RedisIndexMixin:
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
