# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Hand the text of a sent WhatsApp message to the sent-copy log (``huf.ai.channels.sent_copy.log``): sandbox gateways only."""

from __future__ import annotations

from typing import Any


def keep(gateway: str | None, graph_url: str | None, payload: Any, message_id: Any) -> None:
	"""Log ``payload`` as sent through ``gateway`` when its Graph API (``graph_url``) is a sandbox host. Never raises."""
	if not gateway or not message_id or not graph_url:
		return
	try:
		from huf.ai.channels.sent_copy import log
		from huf.ai.gateway_adapters.whatsapp_parts.sandbox_graph import is_sandbox_graph_url

		log.record(gateway, payload, message_id, is_sandbox_graph_url(str(graph_url)))
	except Exception:  # noqa: BLE001 - a log must never fail a send
		pass
