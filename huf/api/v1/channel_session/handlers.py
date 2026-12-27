"""Reset one customer's session on one gateway: POST /gateways/{gateway}/contacts/{contact}/reset.

Scope `channels:reset`. The caller must also be allowed to write the gateway (Frappe permission or
`system.integrations.manage`). Sandbox gateways reset freely; a live gateway needs `"allow_live": true`.
Body (all optional): `conversation` (`reset` default, `close`, `keep`), `state_keys` (exact Flow State keys instead of the
key-contains-the-contact match), `tables` (`[{"table", "field"}]` rows to delete), `allow_live`.
"""

from __future__ import annotations

import frappe

from huf.ai.channels.reset import clock, session as session_reset
from huf.api.v1.context import RequestContext
from huf.api.v1.errors import AuthorizationError, NotFoundError, ValidationError
from huf.api.v1.scopes import require_scope


def _list(value, label):
	if value in (None, ""):
		return None
	if isinstance(value, str):
		import json

		try:
			value = json.loads(value)
		except ValueError as exc:
			raise ValidationError(f"{label} must be a list.") from exc
	if not isinstance(value, list):
		raise ValidationError(f"{label} must be a list.")
	return value


def handle_reset_contact(context: RequestContext, gateway: str, contact: str) -> dict:
	"""POST /gateways/{gateway}/contacts/{contact}/reset - forget one customer's flow state, runs, window and test rows."""
	require_scope(context, "channels:reset")
	form = frappe.local.form_dict
	try:
		return session_reset.reset_contact(
			gateway,
			contact,
			conversation=str(form.get("conversation") or "reset"),
			state_keys=_list(form.get("state_keys"), "state_keys"),
			tables=_list(form.get("tables"), "tables"),
			allow_live=form.get("allow_live"),
		)
	except frappe.DoesNotExistError as exc:
		raise NotFoundError(str(exc)) from exc
	except frappe.PermissionError as exc:
		raise AuthorizationError(str(exc)) from exc
	except frappe.ValidationError as exc:
		raise ValidationError(str(exc)) from exc


def handle_advance_clock(context: RequestContext, gateway: str) -> dict:
	"""POST /gateways/{gateway}/clock/advance - move a sandbox gateway's waits, 24h window and saved-data expiry forward."""
	require_scope(context, "gateways:sandbox")
	form = frappe.local.form_dict
	try:
		return clock.advance(gateway, form.get("seconds"), wake=form.get("wake") not in (False, 0, "0", "false"))
	except frappe.DoesNotExistError as exc:
		raise NotFoundError(str(exc)) from exc
	except frappe.PermissionError as exc:
		raise AuthorizationError(str(exc)) from exc
	except frappe.ValidationError as exc:
		raise ValidationError(str(exc)) from exc
