# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Proof that an outbox row belongs to a published send step of its own run (B4).

The outbox delivers as the run user. A journey run user is app-only and has no ``WhatsApp Message`` create
permission, so :func:`outbox.whatsapp_transport` posts inside ``whatsapp_bridge.run_bound_send()``. That scope
skips the bridge's DocPerm check, so it opens only after :func:`require` shows the row is the send step the
run pinned: the run exists, the node is a ``send.message`` of the pinned graph, and it sends from ``row.gateway``.
"""

import frappe

from huf.ai.graph.executor import PinnedVersion

SEND_NODE_TYPE = "send.message"


def require(row) -> None:
	"""Raise ``frappe.PermissionError("send_binding")`` unless ``row`` is bound to a pinned send step. Reads only."""
	from huf.ai.flow.nodes.send import channel_of

	pinned = frappe.db.get_value("Agent Flow Run", row.run_id, "pinned_definition") if row.run_id else None
	version = PinnedVersion.from_json(pinned)
	node = _node(version.graph, row.node_id) if version else None
	if not node or node.get("type") != SEND_NODE_TYPE:
		raise frappe.PermissionError("send_binding")
	if (node.get("config") or {}).get("gateway") != row.gateway or channel_of(row.gateway) != row.channel:
		raise frappe.PermissionError("send_binding")


def _node(graph: dict, node_id) -> dict | None:
	for node in (graph or {}).get("nodes") or []:
		if isinstance(node, dict) and node.get("id") == node_id:
			return node
	return None
