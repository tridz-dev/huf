"""Knowledge Source statistics refreshed from a backend after indexing."""

import frappe


def update_source_stats(source, backend):
	"""Update knowledge source statistics from backend."""
	try:
		stats = backend.get_stats()
		source.total_chunks = stats.get("chunk_count", 0)
		source.total_inputs = stats.get("input_count", 0)
		source.index_size_bytes = stats.get("size_bytes", 0)
		source.save(ignore_permissions=True)
	except Exception as e:
		frappe.logger().warning(f"Failed to update knowledge source stats: {e!s}")
