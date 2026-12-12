"""Unrouted inbound media storage (moved verbatim from gateway_service.py).

Helpers from gateway_service are imported inside the functions so patches on that module still apply.
"""

from __future__ import annotations

from huf.ai.gateway_parts.service_frappe import frappe

UNROUTED_MEDIA_PENDING = "inbound media pending"


def _keep_unrouted_media(gateway, event, reason: str) -> str:
    """Inbound media on an event that matches no route is still stored (private File on the event).

    Runs on the webhook request, so it only queues the download (``store_unrouted_media``, after commit, one
    job per wamid) and returns ``reason`` with a pending note; the job rewrites the note with the outcome.
    Never raises."""
    from huf.ai.gateway_service import _inbound_media_type

    try:
        if not _inbound_media_type(event):
            return reason
        try:
            frappe.enqueue(
                "huf.ai.gateway_service.store_unrouted_media",
                queue="default",
                timeout=300,
                event_name=event.name,
                job_id=f"huf_gw_unrouted_media:{getattr(event, 'provider_event_id', '') or event.name}",
                deduplicate=True,
                enqueue_after_commit=True,
            )
            note = UNROUTED_MEDIA_PENDING
        except Exception:
            note = "inbound media not stored: could not queue the download"
        return f"{reason}; {note}"[:500] if reason else note
    except Exception:
        return reason


def _store_unrouted_media_now(gateway, event, reason: str) -> str:
    """Download and store the unrouted inbound media; returns ``reason`` plus where it went or why it was not
    stored (size/MIME checks live in the download). Never raises."""
    from huf.ai.gateway_service import _inbound_media_type, _save_event_media

    try:
        if not _inbound_media_type(event):
            return reason
        saved = _save_event_media(event, gateway)
        if saved:
            note = f"inbound media stored: {', '.join(saved)}"
        else:
            why = getattr(frappe.flags, "gateway_media_skip_reason", None) or "no download hook or no file returned"
            note = f"inbound media not stored: {why}"
        return f"{reason}; {note}"[:500] if reason else note[:500]
    except Exception:
        return reason


def store_unrouted_media(event_name: str) -> None:
    """Worker job for ``_keep_unrouted_media``. Idempotent: only an event still marked pending is processed, so a
    replay or duplicate job does nothing. A failure is recorded on the event, never raised."""
    from huf.ai.gateway_service import _commit_unless_testing, _redact_error_text

    try:
        event = frappe.get_doc("Gateway Event", event_name)
        current = str(getattr(event, "error_message", "") or "")
        if UNROUTED_MEDIA_PENDING not in current:
            return
        base = current.replace(f"; {UNROUTED_MEDIA_PENDING}", "").replace(UNROUTED_MEDIA_PENDING, "")
        gateway = frappe.get_doc("Gateway", event.gateway)
        try:
            note = _store_unrouted_media_now(gateway, event, base)
        except Exception as exc:
            note = f"{base}; inbound media not stored: {_redact_error_text(str(exc))[:100]}"[:500]
        if UNROUTED_MEDIA_PENDING in note:  # nothing was stored or explained
            note = f"{base}; inbound media not stored: no file returned"[:500]
        event.db_set("error_message", note)
        _commit_unless_testing()
    except Exception:
        try:
            frappe.logger("huf").warning(f"Unrouted media job failed for {event_name}")
        except Exception:
            pass
