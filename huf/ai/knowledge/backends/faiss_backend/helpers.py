"""Constants, filter-mode lookup and config schema for the FAISS backend."""

from typing import Any

import frappe

# Index file name inside the persist directory. Matches the LlamaIndex
# adapter's ``from_persist_dir`` convention (``default__vector_store.json``),
# so both ``from_persist_path`` and ``from_persist_dir`` can load it.
_INDEX_FILENAME = "default__vector_store.json"
_SIDECAR_FILENAME = "chunks.pkl"

_INDEX_TYPES = {"flat", "ivf"}


FILTER_MODE_KEY = "knowledge_filter_unsupported_mode"
FILTER_MODE_ERROR = "error"
FILTER_MODE_WARN_IGNORE = "warn_ignore"


def get_unsupported_filter_mode() -> str:
	"""``error`` (default) or ``warn_ignore`` (legacy, one release) from site_config."""
	mode = str(frappe.conf.get(FILTER_MODE_KEY) or FILTER_MODE_ERROR).strip().lower()
	return FILTER_MODE_WARN_IGNORE if mode == FILTER_MODE_WARN_IGNORE else FILTER_MODE_ERROR


def advanced_config_schema() -> list[dict[str, Any]]:
	return [
		{
			"key": "faiss_index_type",
			"label": "FAISS Index Type",
			"type": "select",
			"default": "flat",
			"options": ["flat", "ivf"],
			"help_text": (
				"flat: exact brute-force L2 search (best recall, slower on large data). "
				"ivf: approximate inverted-file index (faster on large data, small recall loss). "
				"Only applies when the index is first created. Note: FAISS does not support "
				"metadata filtering; searches always cover the whole knowledge source."
			),
		},
		{
			"key": "faiss_nlist",
			"label": "IVF Clusters (nlist)",
			"type": "number",
			"default": 100,
			"min": 1,
			"max": 65536,
			"help_text": (
				"Number of Voronoi cells for the IVF index. More cells speed up search on "
				"large indexes but need enough chunks to train well. Only applies when the "
				"index is first created."
			),
			"visible_when": {"faiss_index_type": "ivf"},
		},
	]
