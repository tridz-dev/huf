"""Template status webhooks that arrive before Huf has committed the template they are about (Q-67).

Meta, or a test emulator, can send ``message_template_status_update`` while the request that created the template is
still open: a config apply writes every template of a bundle in one transaction and commits at the end. Handling the
update right away went wrong three ways (all seen on a bench and reproduced with two connections):

* the row did not exist yet, so frappe_whatsapp's ``UPDATE ... WHERE id=`` changed nothing and the row stayed PENDING
  while Huf's state said APPROVED;
* that ``UPDATE`` scans the whole table (``id`` has no index) and waited on the apply's uncommitted rows while holding
  the webhook's new state row, which the apply then wanted: a deadlock. When the webhook lost, the review was dropped;
* when the apply lost, its whole transaction was rolled back without a word, and the template row vanished.

So ``create_template`` marks the template (name and language) as being created, in the cache, before it calls Meta;
the mark goes when its transaction commits or rolls back (at the latest after 15 minutes). A status update for a marked
template whose row no committed transaction holds yet is parked as a delayed job
(:func:`huf.ai.resilience.delayed_jobs.enqueue_after`) and handled once the row is committed. It is tried again after
5, 15, 30, 60 and 120 s; after that it is handled as before, so it is only late, never lost. Until then a send that
needs the template reads its status from Meta (``status_refresh``). Any other update is handled at once, as before.
"""

from __future__ import annotations

from typing import Any

import frappe

RETRY_DELAYS = (5, 15, 30, 60, 120)
_REPLAY = "huf.ai.whatsapp.template_access.webhook_order.replay"
CREATING_TTL_SECONDS = 15 * 60


def _creating_key(name: Any, language: Any) -> str:
	return f"huf_wa_tpl_creating:{str(name or '').strip()}:{str(language or '').strip()}"


def mark_creating(name: str, language: str) -> None:
	"""Before ``create_template`` calls Meta: its review webhook may arrive before the row is committed. Never raises."""
	key = _creating_key(name, language)
	try:
		frappe.cache().set(key, "1", ex=CREATING_TTL_SECONDS)

		def clear():
			try:
				frappe.cache().delete(key)
			except Exception:  # noqa: BLE001, S110 - the mark expires
				pass

		frappe.db.after_commit.add(clear)
		frappe.db.after_rollback.add(clear)
	except Exception:  # noqa: BLE001, S110 - without the mark the webhook is handled at once, as before
		pass


def _being_created(update: dict[str, Any]) -> bool:
	name = update.get("message_template_name") or update.get("name")
	language = update.get("message_template_language") or update.get("language")
	try:
		return bool(name and language and frappe.cache().get(_creating_key(name, language)))
	except Exception:  # noqa: BLE001
		return False


def _unseen(update: dict[str, Any]) -> bool:
	"""A status update for a template Huf is creating right now, whose row no committed transaction holds yet."""
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	if str(update.get("kind") or "status") != "status":
		return False
	template_id = str(update.get("message_template_id") or "").strip()
	if not template_id or not bridge.is_available() or not _being_created(update):
		return False
	return not frappe.db.exists("WhatsApp Templates", {"id": template_id})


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
