"""Hold inbound webhooks for a gateway that is still being set up, so the sender retries (Q-48).

A config apply that creates a gateway writes the Gateway row first and its flows, bindings and tables after it (and a
table write commits mid-apply). A message that arrived in between used to be answered 404 (gateway unknown) or ingested
with nothing to route it to, and was lost. While such an apply runs, the gateway's name is held: a POST to its webhook is
answered ``503`` with ``Retry-After``, which Meta (and the emulator) treat as "deliver again later"; nothing is stored.

The hold lives in the shared cache with a TTL, so a crashed apply cannot hold a gateway for ever. Only gateways the
apply creates are held; an update to a live gateway never stops its traffic. GET (callback verification) is not held.
"""

from __future__ import annotations

from contextlib import contextmanager

import frappe

HOLD_TTL_SECONDS = 15 * 60
RETRY_AFTER_SECONDS = 20


def _key(gateway_name: str) -> str:
	return f"huf:gateway_setup_hold:{gateway_name}"


def hold(names) -> None:
	for name in names:
		frappe.cache.set_value(_key(name), 1, expires_in_sec=HOLD_TTL_SECONDS)


def release(names) -> None:
	for name in names:
		frappe.cache.delete_value(_key(name))


def is_held(gateway_name: str) -> bool:
	# Exactly the marker `hold` writes: a stand-in cache that answers any truthy object must not hold every gateway.
	return bool(gateway_name) and frappe.cache.get_value(_key(gateway_name)) == 1


@contextmanager
def holding(names):
	"""Hold ``names`` for the duration of the block (released even when the block raises)."""
	names = [n for n in names if n]
	hold(names)
	try:
		yield names
	finally:
		release(names)


def held_response(gateway_name: str) -> dict | None:
	"""The webhook answer for a POST to a held gateway, or None when it is not held (or the request is not a POST)."""
	try:
		method = str(frappe.request.method or "")
	except (AttributeError, RuntimeError):  # no request bound (a job, a test)
		method = ""
	if method.upper() != "POST" or not is_held(gateway_name):
		return None
	frappe.local.response.http_status_code = 503
	try:
		frappe.local.response_headers["Retry-After"] = str(RETRY_AFTER_SECONDS)
	except Exception:
		pass
	return {"success": False, "error": "Gateway is being set up; retry later", "retry_after": RETRY_AFTER_SECONDS}
