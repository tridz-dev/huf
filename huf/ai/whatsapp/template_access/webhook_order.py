"""Template status webhooks that arrive before Huf has committed the template they are about (Q-67).

Meta, or a test emulator, can send ``message_template_status_update`` while the request that created the template is
still open: a config apply writes every template of a bundle in one transaction and commits at the end. Handling the
update right away went wrong three ways (all seen on a bench and reproduced with two connections):

* the row did not exist yet, so frappe_whatsapp's ``UPDATE ... WHERE id=`` changed nothing and the row stayed PENDING
  while Huf's state said APPROVED;
* that ``UPDATE`` scans the whole table (``id`` has no index) and waited on the apply's uncommitted rows while holding
  the webhook's new state row, which the apply then wanted: a deadlock. When the webhook lost, the review was dropped;
* when the apply lost, its whole transaction was rolled back without a word, and the template row vanished.

So a status update whose bridge template is not visible yet is parked as a delayed job
(:func:`huf.ai.resilience.delayed_jobs.enqueue_after`) and handled once the row is committed. It is tried again after
5, 15, 30, 60 and 120 s; after that it is handled as before, so an update for a template Huf will never hold is only
late, not lost. Until then a send that needs the template reads its status from Meta (``status_refresh``).
"""

from __future__ import annotations

from typing import Any

import frappe

RETRY_DELAYS = (5, 15, 30, 60, 120)
_REPLAY = "huf.ai.whatsapp.template_access.webhook_order.replay"


def _unseen(update: dict[str, Any]) -> bool:
	"""A status update for a template id no committed bridge row (and no direct-store row) has yet."""
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	if str(update.get("kind") or "status") != "status":
		return False
	template_id = str(update.get("message_template_id") or "").strip()
	if not template_id or not bridge.is_available():
		return False
	if frappe.db.exists("WhatsApp Templates", {"id": template_id}):
		return False
	direct = "Huf WhatsApp Template"
	return not (frappe.db.exists("DocType", direct) and frappe.db.exists(direct, {"template_id": template_id}))


def defer(update: dict[str, Any], gateway_name: str, attempt: int = 0) -> bool:
	"""Park the update when its template is not visible yet. True when parked; never raises (False: handle it now)."""
	try:
		if attempt >= len(RETRY_DELAYS) or not _unseen(update):
			return False
		from huf.ai.resilience.delayed_jobs import enqueue_after

		enqueue_after(_REPLAY, RETRY_DELAYS[attempt], queue="default", update=update, gateway_name=gateway_name,
			attempt=attempt + 1)
		return True
	except Exception:  # noqa: BLE001 - handling it now is the old behaviour
		frappe.logger("huf.whatsapp").warning("template webhook could not be parked", exc_info=True)
		return False


def replay(update: dict[str, Any], gateway_name: str, attempt: int) -> bool:
	"""Background job: handle a parked update as the webhook would have (state, then the template row)."""
	if defer(update, gateway_name, attempt):
		return False
	from huf.ai import gateway_webhook as gw
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	if not gw._record_template_update(update, gateway_name):
		return False
	field = gw._TEMPLATE_KIND_FIELDS.get(update.get("kind"), "message_template_status_update")
	bridge.forward_status({"field": field, "value": {k: v for k, v in update.items() if k not in ("kind", "waba_id")}})
	return True
