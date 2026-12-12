"""Compact view of a flow graph for previews."""


def summarize(graph: dict) -> dict:
	"""Compact view of a graph for a preview: step list, edges and the entry."""
	nodes = [n for n in graph.get("nodes") or [] if isinstance(n, dict)]
	id_keys = {
		"on_true",
		"on_false",
		"fallback_next",
		"default",
		"approve_next",
		"reject_next",
		"timeout_next",
	}
	edges = []
	for node in nodes:
		if node.get("next"):
			edges.append({"from": node["id"], "to": node["next"], "port": "next"})
		if node.get("on_error"):
			edges.append({"from": node["id"], "to": node["on_error"], "port": "error"})
		for key, value in (node.get("config") or {}).items():
			if key in id_keys and isinstance(value, str) and value:
				edges.append({"from": node["id"], "to": value, "port": key})
			elif key == "body" and isinstance(value, list):
				edges.extend({"from": node["id"], "to": v, "port": key} for v in value if isinstance(v, str))
	return {
		"entry": graph.get("entry"),
		"nodes": [{"id": n.get("id"), "type": n.get("type"), "label": n.get("_label", "")} for n in nodes],
		"edges": edges,
	}
