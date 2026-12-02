"""Tell "the search store failed" apart from "nothing matched", and track repeated failures."""

import time

import frappe

FAIL_LIMIT = 3
WINDOW_SECONDS = 600
UNREACHABLE = "the search store is unreachable"
FAILED = "the search failed"
_CONNECTION_HINTS = (
	"connect", "refused", "unreachable", "timed out", "timeout", "name or service", "network", "max retries",
	"unavailable", "grpc", "ssl", "reset by peer",
)


def reason_for(exc: BaseException) -> str:
	"""Plain-language cause of a search failure (never the raw message)."""
	text = f"{type(exc).__name__} {exc}".lower()
	if isinstance(exc, (ConnectionError, TimeoutError, OSError)) or any(h in text for h in _CONNECTION_HINTS):
		return UNREACHABLE
	return FAILED


def _key(source: str) -> str:
	return f"huf_ks_search_failures:{source}"


def record_failure(source: str) -> bool:
	"""Count a failed search; after FAIL_LIMIT within WINDOW_SECONDS mark the source Error. Returns True if flipped."""
	now = time.time()
	seen = [t for t in (frappe.cache.get_value(_key(source)) or []) if now - t < WINDOW_SECONDS]
	seen.append(now)
	frappe.cache.set_value(_key(source), seen, expires_in_sec=WINDOW_SECONDS)
	if len(seen) < FAIL_LIMIT:
		return False
	status = frappe.db.get_value("Knowledge Source", source, "status")
	if status != "Ready":
		return False
	frappe.db.set_value(
		"Knowledge Source",
		source,
		{"status": "Error", "error_message": "Search is failing: the search store could not be reached."},
	)
	frappe.cache.delete_value(_key(source))
	frappe.db.commit()  # noqa: PLW0108 - searches run in GET requests, which do not commit on their own
	return True


def record_success(source: str) -> None:
	try:
		frappe.cache.delete_value(_key(source))
	except Exception:  # noqa: BLE001 - bookkeeping must never fail a search that worked
		pass
