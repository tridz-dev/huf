"""Pure structural diff of two flow definitions (no database)."""

from __future__ import annotations

from typing import Any

_META_KEYS = ("metadata", "entry", "contract", "profile", "schema_version")


def _nodes(graph) -> dict[str, dict]:
	nodes = graph.get("nodes") if isinstance(graph, dict) else None
	if isinstance(nodes, dict):
		nodes = [{"id": k, **v} if isinstance(v, dict) and "id" not in v else v for k, v in nodes.items()]
	return {str(n["id"]): n for n in (nodes or []) if isinstance(n, dict) and n.get("id") is not None}


def _changed_paths(a: Any, b: Any, prefix: str = "") -> list[str]:
	if isinstance(a, dict) and isinstance(b, dict):
		out: list[str] = []
		for key in sorted(set(a) | set(b)):
			path = f"{prefix}.{key}" if prefix else str(key)
			if key not in a or key not in b:
				out.append(path)
			else:
				out.extend(_changed_paths(a[key], b[key], path))
		return out
	return [] if a == b else [prefix]


def diff_graphs(before, after) -> dict:
	"""Step-level differences: ``added`` / ``removed`` step ids, ``changed`` steps (with the changed field paths)
	and the top-level parts (``metadata``, ``entry``, ``contract`` ...) that differ."""
	old, new = _nodes(before), _nodes(after)
	changed = []
	for node_id in old.keys() & new.keys():
		fields = _changed_paths(old[node_id], new[node_id])
		if fields:
			changed.append(
				{"id": node_id, "type_before": old[node_id].get("type"), "type_after": new[node_id].get("type"), "fields": fields}
			)
	changed.sort(key=lambda c: c["id"])
	before_d = before if isinstance(before, dict) else {}
	after_d = after if isinstance(after, dict) else {}
	meta = [k for k in _META_KEYS if before_d.get(k) != after_d.get(k)]
	added = sorted(new.keys() - old.keys())
	removed = sorted(old.keys() - new.keys())
	return {
		"identical": not (added or removed or changed or meta),
		"added": [{"id": i, "type": new[i].get("type")} for i in added],
		"removed": [{"id": i, "type": old[i].get("type")} for i in removed],
		"changed": changed,
		"meta_changed": meta,
		"summary": {"added": len(added), "removed": len(removed), "changed": len(changed), "meta": len(meta)},
	}
