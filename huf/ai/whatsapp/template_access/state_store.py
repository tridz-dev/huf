"""Writes of Huf's ``WhatsApp Template State`` (the webhook/sync state kept beside a bridge template row), Q-66.

The state row is upserted by the create call, the status webhook, a sync, an edit and the FIN-1 re-read. A create and
the review webhook of the same template can run at the same time (an emulator, or a fast Meta review, answers before
the create has committed). Each side then saw no state row and inserted one: the second insert waited on the first
one's key and failed with a duplicate entry, which was swallowed, so that update was lost. When the webhook lost, the
template row became APPROVED (frappe_whatsapp's ``UPDATE ... WHERE id=`` waits for the create and then matches) while
the state kept the create's PENDING with no event, and every ``send.message`` step was refused
``template_not_approved``.

:func:`record` therefore retries a failed insert as an update of the row that won, read with a locking read (a plain
read in the same transaction would not see it). A write from the create call never replaces a review result that
already arrived (``last_event`` set): the create only knows the PENDING that the create response returned.
"""

from __future__ import annotations

import json
from typing import Any

import frappe

_RESULT_SOURCES_THAT_MAY_BE_LATE = frozenset({"create"})


def record(
	*,
	template_id: Any = None,
	name: Any = None,
	language: Any = None,
	docname: str | None = None,
	account: str | None = None,
	status: str | None = None,
	event: str | None = None,
	category: str | None = None,
	previous_category: str | None = None,
	correct_category: str | None = None,
	reason: Any = None,
	recommendation: str | None = None,
	other_info: Any = None,
	quality: Any = None,
	components: Any = None,
	source: str = "webhook",
) -> str | None:
	"""Upsert the state of a template; best effort. Returns the template docname.

	Never raises, except a deadlock or lock wait timeout: then the database has rolled back the caller's whole
	transaction (with a create, the template row it had just written), and swallowing it let the caller carry on
	as if its writes were kept.

	``None`` leaves a field untouched, ``""`` clears it. ``event`` is a webhook event: it sets ``last_event`` and, when
	it is a template status, ``status``. Publishes the ``whatsapp_template_status`` realtime event when the status
	changed.
	"""
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	try:
		if not frappe.db.exists("DocType", bridge.STATE_DOCTYPE):
			return None
		account = str(account or "").strip()
		docname = docname or bridge._resolve_state_name(template_id, name, language, account)
		if not docname:
			return None
		key = bridge.state_key(account, docname)
		event_u = str(event or "").strip().upper()
		new_status = str(status or "").strip().upper() or (event_u if event_u in bridge.TEMPLATE_STATUSES else "")
		values = dict(
			template_id=template_id, account=account, new_status=new_status, event_u=event_u, category=category,
			previous_category=previous_category, correct_category=correct_category, reason=reason,
			recommendation=recommendation, other_info=other_info, quality=quality, components=components, source=source,
		)
		existing = frappe.db.exists(bridge.STATE_DOCTYPE, key)
		doc = frappe.get_doc(bridge.STATE_DOCTYPE, key) if existing else frappe.new_doc(bridge.STATE_DOCTYPE)
		if not existing:
			doc.state_key = key
			doc.template = docname
		old_status = (doc.get("status") or "") if existing else ""
		_apply(doc, **values)
		doc.flags.ignore_permissions = True
		if existing:
			doc.save()
		else:
			try:
				doc.insert()
			except frappe.DuplicateEntryError:
				# Another writer inserted this state since our read: update its row instead of losing this write.
				doc = frappe.get_doc(bridge.STATE_DOCTYPE, key, for_update=True)
				old_status = doc.get("status") or ""
				_apply(doc, **values)
				doc.flags.ignore_permissions = True
				doc.save()
		if doc.get("status") and doc.get("status") != old_status:
			bridge._publish_status(docname, doc.get("status"), doc.get("rejected_reason") or "")
		return docname
	except (frappe.QueryDeadlockError, frappe.QueryTimeoutError):
		raise  # the database rolled the caller's transaction back: going on would hide that (Q-67, a vanished template row)
	except Exception:
		try:
			frappe.logger("huf").warning("WhatsApp template state update failed", exc_info=True)
		except Exception:
			pass
		return None


def _apply(doc, *, template_id, account, new_status, event_u, category, previous_category, correct_category, reason,
		recommendation, other_info, quality, components, source) -> None:
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge
	from huf.ai.gateway_adapters.whatsapp_parts.bridge_utils import _clean_reason

	now = frappe.utils.now_datetime()
	same_template = str(doc.get("template_id") or "") == str(template_id or "")
	if source in _RESULT_SOURCES_THAT_MAY_BE_LATE and doc.get("last_event") and same_template:
		new_status = ""  # a review result for this template already arrived; the create's PENDING is older news
	if template_id not in (None, ""):
		doc.template_id = str(template_id)
	if account:
		doc.whatsapp_account = account
	if new_status:
		doc.status = new_status
	if category not in (None, "") and category != doc.get("category"):
		if previous_category in (None, "") and doc.get("category"):
			previous_category = doc.get("category")
		doc.category = category
	if previous_category is not None:
		doc.previous_category = previous_category
	if correct_category is not None:
		doc.correct_category = correct_category
	cleaned = _clean_reason(reason)
	if cleaned:
		doc.rejected_reason = cleaned[:255]
	elif new_status in ("APPROVED", "PENDING") and (reason is not None or event_u):
		doc.rejected_reason = ""
		doc.rejection_recommendation = ""
	if recommendation:
		doc.rejection_recommendation = str(recommendation)
	if other_info:
		if isinstance(other_info, dict):
			bits = [str(other_info.get(k)) for k in ("title", "description") if other_info.get(k)]
			other_info = ": ".join(bits)
		doc.other_info = str(other_info)
	elif new_status == "APPROVED":
		doc.other_info = ""
	if quality is not None:
		doc.quality_raw = json.dumps(quality, default=str)
		doc.quality_score = bridge.derive_quality(quality)
	elif not doc.get("quality_score"):
		doc.quality_score = "UNKNOWN"
	if isinstance(components, list):
		doc.components = json.dumps(components)
	if event_u:
		doc.last_event = event_u
		doc.last_event_at = now
	doc.last_meta_update = now
