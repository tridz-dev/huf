"""Tell "the search store failed" apart from "nothing matched", and track repeated failures."""

import time

import frappe

from huf.ai.knowledge.library.reasons import SEARCH_AUTH, SEARCH_REASONS, search_reason

FAIL_LIMIT = 3
WINDOW_SECONDS = 600


def reason_for(exc: BaseException) -> str:
	"""Plain-language cause of a search failure (never the raw message)."""
	return search_reason(exc)


def _key(source: str) -> str:
	return f"huf_ks_search_failures:{source}"


def is_search_flagged(source) -> bool:
	"""True when the source is in Error only because searching failed (so a search may probe it again)."""
	return source.status == "Error" and (source.get("error_message") or "") in SEARCH_REASONS


def record_failure(source: str, reason: str | None = None) -> bool:
	"""Count a failed search; mark the source Error after FAIL_LIMIT within WINDOW_SECONDS, or at once for a rejected key.

	Returns True if flipped.
	"""
	now = time.time()
	seen = [t for t in (frappe.cache.get_value(_key(source)) or []) if now - t < WINDOW_SECONDS]
	seen.append(now)
	frappe.cache.set_value(_key(source), seen, expires_in_sec=WINDOW_SECONDS)
	if len(seen) < FAIL_LIMIT and reason != SEARCH_AUTH:
		return False
	status = frappe.db.get_value("Knowledge Source", source, "status")
	if status != "Ready":
		return False
	frappe.db.set_value(
		"Knowledge Source",
		source,
		{"status": "Error", "error_message": reason or "This source could not be searched right now. Try again in a moment."},
	)
	frappe.cache.delete_value(_key(source))
	frappe.db.commit()
	return True


def record_success(source: str, flagged: bool = False) -> None:
	"""A search worked: reset the counter and, if a failed search had flagged the source, clear the flag."""
	try:
		frappe.cache.delete_value(_key(source))
		if flagged:
			frappe.db.set_value("Knowledge Source", source, {"status": "Ready", "error_message": ""})
			frappe.db.commit()
	except Exception:  # noqa: S110, BLE001
		pass
