"""Step and edge diff between two flow graphs for the publish preview (T06-PR5). Pure, no database.

Steps come from ``huf.ai.flow.versions.diff.diff_graphs`` (Flow Version history); this module adds the
edge diff that module does not report. If that module is ever missing, a minimal step diff stands in.
"""

from __future__ import annotations

from huf.ai.flow.builder import patch


def _edge_key(edge: dict) -> tuple:
	return (edge.get("from"), edge.get("port"), edge.get("to"))


def _edges(graph) -> dict[tuple, dict]:
	graph = graph if isinstance(graph, dict) else {}
	return {_edge_key(e): e for e in patch.summarize(graph)["edges"]}


def _step_diff(before, after) -> dict:
	try:
		from huf.ai.flow.versions.diff import diff_graphs
	except ImportError:  # minimal stand-in
		def ids(g):
			return {n.get("id"): n for n in (g or {}).get("nodes") or [] if isinstance(n, dict)}

		old, new = ids(before), ids(after)
		changed = [{"id": i, "fields": ["config"]} for i in old.keys() & new.keys() if old[i] != new[i]]
		added = [{"id": i, "type": new[i].get("type")} for i in sorted(new.keys() - old.keys())]
		removed = [{"id": i, "type": old[i].get("type")} for i in sorted(old.keys() - new.keys())]
		return {"added": added, "removed": removed, "changed": sorted(changed, key=lambda c: c["id"]), "meta_changed": []}
	return diff_graphs(before or {}, after or {})


def diff_flow(before, after) -> dict:
	"""``{identical, added, removed, changed, meta_changed, edges: {added, removed}, summary}``; ``before`` may be empty."""
	result = dict(_step_diff(before, after))
	old, new = _edges(before), _edges(after)
	edges = {
		"added": [new[k] for k in sorted(new.keys() - old.keys(), key=str)],
		"removed": [old[k] for k in sorted(old.keys() - new.keys(), key=str)],
	}
	result["edges"] = edges
	result["identical"] = bool(result.get("identical", True)) and not (edges["added"] or edges["removed"])
	summary = dict(result.get("summary") or {})
	summary.update(
		added=len(result["added"]),
		removed=len(result["removed"]),
		changed=len(result["changed"]),
		edges_added=len(edges["added"]),
		edges_removed=len(edges["removed"]),
	)
	result["summary"] = summary
	return result
