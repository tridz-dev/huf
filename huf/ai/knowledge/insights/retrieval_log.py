"""Knowledge Retrieval Log: writer and search-mode capability map."""

import hashlib
import re

import frappe

# Search modes a backend natively runs. A backend not listed here (or a mode it
# does not run) is reported as "Not available for this backend", never faked.
BACKEND_MODES = {
	"sqlite_fts": ["keyword"],
	"sqlite_vec": ["vector"],
	"sqlite_hybrid": ["hybrid"],
	"chroma": ["vector"],
	"pgvector": ["vector"],
	"zvec": ["vector"],
	"faiss": ["vector"],
	"pinecone": ["vector"],
}
MODES = ("keyword", "vector", "hybrid")
NOT_AVAILABLE = "Not available for this backend"
QUERY_TEXT_LEN = 200
CHANNELS = ("agent", "playground")


def normalize_query(query: str) -> str:
	return re.sub(r"\s+", " ", (query or "").strip().lower())


def display_query(query: str) -> str:
	"""The query as typed (whitespace collapsed), so the missed list shows its original casing."""
	return re.sub(r"\s+", " ", (query or "").strip())


def group_key(query: str) -> str:
	"""Case, punctuation and whitespace insensitive form: 'Refund timing?' == 'refund timing'."""
	return " ".join(re.sub(r"[\W_]+", " ", (query or "").lower()).split())


def query_hash(query: str) -> str:
	return hashlib.sha1(group_key(query).encode("utf-8")).hexdigest()[:16]  # noqa: S324


def modes_for(knowledge_type: str | None) -> list[str]:
	return list(BACKEND_MODES.get(knowledge_type or "", []))


def resolve_mode(knowledge_type: str | None, requested: str | None) -> tuple[str | None, str | None]:
	"""Return ``(applied, note)``. ``applied`` is None when the mode cannot be honoured."""
	supported = modes_for(knowledge_type)
	requested = (requested or "").strip().lower() or None
	if requested is None:
		return (supported[0] if len(supported) == 1 else None), None
	if requested in supported:
		return requested, None
	return (supported[0] if len(supported) == 1 else None), NOT_AVAILABLE


def write_log(
	*,
	query: str,
	source: str,
	result_count: int,
	top_score: float | None,
	latency_ms: int,
	below_threshold: int = 0,
	min_score: float | None = None,
	top_k: int | None = None,
	agent: str | None = None,
	run_id: str | None = None,
	channel: str = "agent",
) -> None:
	"""Insert one log row. Logging must never break a search, so every error is swallowed."""
	try:
		frappe.get_doc(
			{
				"doctype": "Knowledge Retrieval Log",
				"knowledge_source": source,
				"agent": agent,
				"run_id": run_id,
				"channel": channel if channel in CHANNELS else "agent",
				"query_hash": query_hash(query),
				"query_text": display_query(query)[:QUERY_TEXT_LEN],
				"result_count": int(result_count),
				"top_score": top_score,
				"below_threshold": int(below_threshold),
				"latency_ms": int(latency_ms),
				"min_score": min_score,
				"top_k": top_k,
			}
		).insert(ignore_permissions=True)
	except Exception:  # noqa: BLE001
		frappe.log_error(title="Knowledge Retrieval Log write failed", message=frappe.get_traceback())
