"""Site- and source-scoped removal for stores that may be shared by several sites.

External servers (Chroma, Redis, Weaviate) can hold the same source name from more
than one site. Destroying a source must remove only this site's chunks, and drop the
shared container (collection / index / class) only once nothing else is left in it.
"""

import frappe

PAGE = 500


def chroma_destroy_scoped(collection, client, site: str, source: str) -> None:
	"""Delete this site's chunks of ``source``; drop the collection only when it is empty."""
	own, foreign, legacy = [], 0, []
	offset = 0
	while True:
		page = collection.get(include=["metadatas"], limit=PAGE, offset=offset)
		ids = page.get("ids") or []
		metas = page.get("metadatas") or []
		for i, chunk_id in enumerate(ids):
			meta = (metas[i] if i < len(metas) else None) or {}
			chunk_site = meta.get("site_name")
			if chunk_site is None and meta.get("knowledge_source") == source:
				legacy.append(chunk_id)  # written before chunks carried a site
			elif chunk_site == site and meta.get("knowledge_source") == source:
				own.append(chunk_id)
			else:
				foreign += 1
		if len(ids) < PAGE:
			break
		offset += PAGE
	# Site-less legacy chunks are ours only when no other site's chunks live here.
	doomed = own + ([] if foreign else legacy)
	for i in range(0, len(doomed), PAGE):
		collection.delete(ids=doomed[i : i + PAGE])
	if not foreign and collection.count() == 0:
		client.delete_collection(collection.name)


def redis_delete_scoped(redis_client, index_name: str, site: str, source: str, escape) -> int:
	"""Delete the documents of this site + source from a shared RediSearch index."""
	from redis.commands.search.query import Query

	query_text = f"@site_name:{{{escape(site)}}} @knowledge_source:{{{escape(source)}}}"
	removed = 0
	while True:
		docs = redis_client.ft(index_name).search(Query(query_text).paging(0, PAGE).no_content()).docs
		if not docs:
			return removed
		deleted = sum(int(redis_client.delete(doc.id) or 0) for doc in docs)
		if not deleted:
			# The index still lists keys that no longer exist: stop instead of looping forever.
			return removed
		removed += deleted


def redis_drop_if_empty(redis_client, index) -> bool:
	"""Drop the index only when no documents remain in it (any site/source)."""
	try:
		remaining = int(redis_client.ft(index.name).info().get("num_docs", 1))
	except Exception as exc:  # noqa: BLE001
		frappe.logger().warning(f"Redis index count failed, index kept: {exc!s}")
		return False
	if remaining:
		return False
	index.delete(drop=False)
	return True


def weaviate_drop_class_if_empty(client, class_name: str) -> bool:
	"""Delete the class only when an unfiltered aggregate shows no objects at all."""
	try:
		total = int(getattr(client.collections.get(class_name).aggregate.over_all(total_count=True), "total_count", 1) or 0)
	except Exception as exc:  # noqa: BLE001
		frappe.logger().warning(f"Weaviate count failed, class kept: {exc!s}")
		return False
	if total:
		return False
	client.collections.delete(class_name)
	return True
