"""Flow ids, flow links and the "not found" answer for the Hub flow builder.

A flow has an id (``Flow Definition.name``, from create_flow_draft) and a human name (``flow_name``). Models
often pass the name where the id belongs; the error then names the id, but only when the caller can read that
flow, so nothing is revealed about flows the caller cannot see.
"""

from __future__ import annotations

from urllib.parse import quote

import frappe
from frappe import _

FLOW_PATH = "/huf/flows"


def flow_url(flow_id: str) -> str:
	"""Site path of the flow canvas. Always ``/huf/flows/<id>``; never an agent page."""
	return f"{FLOW_PATH}/{quote(str(flow_id), safe='')}"


def _readable(flow_id: str) -> bool:
	from huf.ai.flow.builder.discovery import _flow_readable

	return _flow_readable(flow_id)


def readable_ids_named(value) -> list[str]:
	"""Ids of flows the caller may read whose name is exactly ``value``."""
	if not value or not isinstance(value, str):
		return []
	rows = frappe.get_all("Flow Definition", filters={"flow_name": value}, pluck="name", limit_page_length=5)
	return [name for name in rows if _readable(name)]


def not_found_message(flow_id) -> str:
	"""Sentence for a flow_id that is no flow's id. Names the real id when ``flow_id`` is a readable flow's name."""
	ids = readable_ids_named(flow_id)
	if len(ids) == 1:
		return _(
			"Flow not found: '{0}' is the NAME of a flow, not its flow_id. Use flow_id='{1}'. "
			"A flow id is returned by create_flow_draft (confirm=true) and listed by list_flows."
		).format(flow_id, ids[0])
	if len(ids) > 1:
		return _(
			"Flow not found: '{0}' is the NAME of several flows, not a flow_id. Matching flow_ids: {1}. "
			"Pick one; ids are listed by list_flows."
		).format(flow_id, ", ".join(ids))
	return _("Flow not found. flow_id is the id returned by create_flow_draft (confirm=true) or listed by list_flows, not the flow name.")


def throw_not_found(flow_id) -> None:
	frappe.throw(not_found_message(flow_id), frappe.DoesNotExistError)
