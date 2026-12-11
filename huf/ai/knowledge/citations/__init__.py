"""Structured citation contract for knowledge_search results.

Contract (one entry per retrieved chunk, 1-based ``n`` matches the
``## Result n`` heading the model sees and the ``[n]`` marker it is told to use):

	{"n": int, "source": str, "title": str, "ref": str | None,
	 "score": float, "snippet": str}

Persisted as a JSON list on ``Agent Run.knowledge_citations`` so the chat
footer, hover card, Sources drawer and run detail can render the same data.
"""

import json
import threading
from collections import OrderedDict

import frappe

SNIPPET_CHARS = 240
MAX_PERSISTED = 50


def clip_snippet(text: str, limit: int = SNIPPET_CHARS) -> str:
	"""Cut at a word boundary and add an ellipsis, so a passage never ends mid-word."""
	if len(text) <= limit:
		return text
	cut = text[:limit]
	if text[limit].isspace():
		return cut.rstrip() + "…"
	space = cut.rfind(" ")
	if space > limit // 2:
		cut = cut[:space]
	return cut.rstrip() + "…"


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
				"snippet": clip_snippet(text),
			}
		)
	return citations


_LOCK = threading.Lock()
_RUN_STATE: "OrderedDict[str, list[dict]]" = OrderedDict()
_MAX_TRACKED_RUNS = 64


def _load_existing(run_id: str) -> list[dict]:
	raw = frappe.db.get_value("Agent Run", run_id, "knowledge_citations")
	return json.loads(raw) if raw else []


def reserve_citations(results: list[dict]) -> list[dict]:
	"""Number ``results`` for the current run and persist them in one atomic step.

	Concurrent knowledge_search calls in one run share an in-process, per-run list guarded
	by a lock, so two calls can never read the same start number. Results past
	``MAX_PERSISTED`` are dropped here, so every ``[n]`` the model is shown has a persisted
	source. Returns the citations actually reserved (may be shorter than ``results``, or empty);
	the caller must render headings only for those. With no active run nothing is persisted and
	numbering starts at 1. Never raises.
	"""
	run_id = getattr(frappe.flags, "huf_current_agent_run_id", None)
	if not run_id:
		return build_citations(results, 1)
	with _LOCK:
		try:
			state = _RUN_STATE.get(run_id)
			if state is None:
				state = _load_existing(run_id)
			start = max((int(c.get("n") or 0) for c in state), default=0) + 1
			room = max(0, MAX_PERSISTED - len(state))
			new = build_citations(results[:room], start)
			if not new:
				return []
			state = state + new
			_RUN_STATE[run_id] = state
			_RUN_STATE.move_to_end(run_id)
			while len(_RUN_STATE) > _MAX_TRACKED_RUNS:
				_RUN_STATE.popitem(last=False)
			frappe.db.set_value("Agent Run", run_id, "knowledge_citations", json.dumps(state))
			return new  # noqa: TRY300
		except Exception:  # noqa: BLE001
			frappe.log_error(title="Knowledge citations persist failed", message=frappe.get_traceback())
			return build_citations(results, 1)
