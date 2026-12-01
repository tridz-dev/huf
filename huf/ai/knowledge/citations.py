"""Structured citation contract for knowledge_search results.

Contract (one entry per retrieved chunk, 1-based ``n`` matches the
``## Result n`` heading the model sees and the ``[n]`` marker it is told to use):

	{"n": int, "source": str, "title": str, "ref": str | None,
	 "score": float, "snippet": str}

Persisted as a JSON list on ``Agent Run.knowledge_citations`` so the chat
footer, hover card, Sources drawer and run detail can render the same data.
"""

import json

import frappe

SNIPPET_CHARS = 240
MAX_PERSISTED = 50


def build_citations(results: list[dict], start: int = 1) -> list[dict]:
	"""Map retriever results to the citation contract."""
	citations = []
	for i, result in enumerate(results, start):
		text = (result.get("text") or "").strip()
		citations.append(
			{
				"n": i,
				"source": result.get("source") or "",
				"title": result.get("title") or "Untitled",
				"ref": result.get("ref"),
				"score": round(float(result.get("score") or 0), 3),
				"snippet": text[:SNIPPET_CHARS],
			}
		)
	return citations


def merge_citations(existing: list[dict], new: list[dict]) -> list[dict]:
	"""Append ``new`` after ``existing``, keeping each ``n`` as numbered for the model."""
	return (list(existing) + list(new))[:MAX_PERSISTED]


def next_citation_start() -> int:
	"""First ``n`` for the next knowledge_search call in the current run.

	Tool output headings and persisted citations share this offset, so ``[n]``
	means the same chunk to the model and to the UI across several searches.
	"""
	run_id = getattr(frappe.flags, "huf_current_agent_run_id", None)
	if not run_id:
		return 1
	try:
		raw = frappe.db.get_value("Agent Run", run_id, "knowledge_citations")
		existing = json.loads(raw) if raw else []
		return max((int(c.get("n") or 0) for c in existing), default=0) + 1
	except Exception:
		return 1


def persist_citations(new: list[dict]) -> None:
	"""Append citations to the current Agent Run, if a run is active. Never raises."""
	run_id = getattr(frappe.flags, "huf_current_agent_run_id", None)
	if not run_id or not new:
		return
	try:
		raw = frappe.db.get_value("Agent Run", run_id, "knowledge_citations")
		existing = json.loads(raw) if raw else []
		merged = merge_citations(existing, new)
		frappe.db.set_value("Agent Run", run_id, "knowledge_citations", json.dumps(merged))
	except Exception:
		frappe.log_error(title="Knowledge citations persist failed", message=frappe.get_traceback())
