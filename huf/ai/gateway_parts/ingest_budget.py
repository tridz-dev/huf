"""What a verified webhook delivery costs against the per-gateway ingest rate limit (Q-43).

Meta redelivers a webhook it thinks was missed, from several hosts at once, byte for byte with the same signature.
Ingest is idempotent per message id, so a verified redelivery of messages Huf already stored does no work; charging it
against the 100/60 s budget made Huf answer 429 to real traffic after a retry storm (3 of 25 concurrent deliveries in
the hard1 storm run). Only a delivery that carries at least one message Huf has not stored yet is charged.

The limit itself is ``huf_gateway_ingest_rate_limit`` in site config (requests per 60 s per gateway; default 100).
"""

import frappe

from huf.ai.gateway_core.event_helpers import _idempotency_key

DEFAULT_INGEST_LIMIT = 100


def ingest_limit() -> int:
	"""Per-gateway ingest budget per 60 s (site config ``huf_gateway_ingest_rate_limit``)."""
	try:
		value = int(frappe.conf.get("huf_gateway_ingest_rate_limit") or DEFAULT_INGEST_LIMIT)
	except (TypeError, ValueError):
		value = DEFAULT_INGEST_LIMIT
	return value if value > 0 else DEFAULT_INGEST_LIMIT


def has_new_messages(gateway_name: str, messages) -> bool:
	"""True when any message in a verified delivery is not stored yet (or has no id to deduplicate on)."""
	keys = []
	for event in messages:
		provider_id = getattr(event, "provider_event_id", None)
		if not provider_id:
			return True
		keys.append(_idempotency_key(gateway_name, provider_id))
	if not keys:
		return False
	stored = frappe.get_all("Gateway Event", filters={"idempotency_key": ["in", keys]}, pluck="idempotency_key")
	return len(set(stored)) < len(set(keys))
