"""Parent-child hit expansion for knowledge search."""

from typing import Any, Dict, List, Optional

import frappe


DEFAULT_MAX_PARENT_CHARS = 4000
PARENT_CHILD_STRATEGY = "Parent-Child"
EXPAND_OVERRIDE_ON = "On"
EXPAND_OVERRIDE_OFF = "Off"


def expand_parents_enabled(chunking_strategy: Optional[str], override: Optional[str] = None) -> bool:
	"""Whether a source's hits are expanded to parent text.

	Parent expansion only exists for Parent-Child sources (Sentence sources have no parents, so
	this is a no-op for them). ``override`` is the agent-level Agent Knowledge setting: ``Off``
	disables expansion for that agent, blank or ``On`` inherits the source default.
	"""
	if chunking_strategy != PARENT_CHILD_STRATEGY:
		return False
	return override != EXPAND_OVERRIDE_OFF


def _agent_expand_overrides(agent_name: Optional[str]) -> Dict[str, str]:
	"""``{knowledge_source: "On"|"Off"}`` from the agent's Agent Knowledge rows (blank = inherit)."""
	if not agent_name:
		return {}
	try:
		rows = frappe.get_all(
			"Agent Knowledge",
			filters={"parent": agent_name, "parenttype": "Agent"},
			fields=["knowledge_source", "expand_parents", "idx"],
			order_by="idx asc",
		)
	except Exception:  # noqa: BLE001
		return {}
	overrides: Dict[str, str] = {}
	for r in rows:
		if r.get("expand_parents"):
			overrides.setdefault(r.knowledge_source, r.expand_parents)
	return overrides


def expand_parent_results(
	results: List[Dict[str, Any]],
	parents: Dict[tuple, Dict[str, Any]],
	max_chars: int = DEFAULT_MAX_PARENT_CHARS,
	expandable: Optional[set] = None,
) -> List[Dict[str, Any]]:
	"""Replace matched child text with its parent text (pure; no DB access).

	``results`` must be ordered best-first. ``parents`` maps ``(source, parent_id)`` to
	``{"text", "page_start", "page_end"}``. Only results from ``expandable`` sources (all when
	``None``) carrying a known ``metadata.parent_id`` are changed. Each parent is emitted once,
	at the rank of its best child (so its score is the best child's score). Citation fields
	(``chunk_id``, ``ref``, ``title``, ``score``) are unchanged; the matched child is kept in
	``metadata.matched_child_text``; the child's page refs win over the parent's.
	"""
	out: List[Dict[str, Any]] = []
	emitted: set = set()
	for item in results:
		meta = dict(item.get("metadata") or {})
		pid = meta.get("parent_id")
		source = item.get("source")
		key = (source, pid)
		if not pid or (expandable is not None and source not in expandable) or key not in parents:
			out.append(item)
			continue
		if key in emitted:
			continue
		emitted.add(key)
		parent = parents[key]
		meta.setdefault("page", parent.get("page_start"))
		meta.setdefault("page_end", parent.get("page_end"))
		meta["matched_child_text"] = item.get("text")
		meta["parent_id"] = pid
		meta["parent_expanded"] = True
		new_item = dict(item)
		new_item["text"] = (parent.get("text") or "")[:max_chars]
		new_item["metadata"] = meta
		out.append(new_item)
	return out


def fetch_parents(pairs: List[tuple]) -> Dict[tuple, Dict[str, Any]]:
	"""Load parents for ``(source, parent_id)`` pairs with one query.

	Callers must have checked read permission on each source already; parents are derived
	from that source, so they are read without a second per-row permission check.
	"""
	if not pairs:
		return {}
	sources = sorted({s for s, _ in pairs})
	pids = sorted({p for _, p in pairs})
	rows = frappe.get_all(
		"Knowledge Parent Chunk",
		filters={"knowledge_source": ["in", sources], "parent_id": ["in", pids]},
		fields=["knowledge_source", "parent_id", "text", "page_start", "page_end"],
		ignore_permissions=True,
	)
	wanted = set(pairs)
	return {
		(r.knowledge_source, r.parent_id): {"text": r.text, "page_start": r.page_start, "page_end": r.page_end}
		for r in rows
		if (r.knowledge_source, r.parent_id) in wanted
	}


def _apply_parent_expansion(results: List[Dict[str, Any]], expandable: set) -> List[Dict[str, Any]]:
	"""Expand the final hits of the ``expandable`` sources (one parent query per search)."""
	if not expandable or not results:
		return results
	pairs = []
	for r in results:
		pid = (r.get("metadata") or {}).get("parent_id")
		if pid and r.get("source") in expandable:
			pairs.append((r["source"], pid))
	if not pairs:
		return results
	parents = fetch_parents(pairs)
	return expand_parent_results(results, parents, DEFAULT_MAX_PARENT_CHARS, expandable)
