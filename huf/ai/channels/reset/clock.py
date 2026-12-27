"""Fast-forward one sandbox gateway's time.

A journey with a three day wait or a 24 hour window cannot be tested in real time. ``advance`` moves what depends on
"now" for one gateway back by ``seconds``, as if that much time had passed:

- flow runs of that gateway's customers that wait on a timer are due earlier (and the ones now due are woken at once),
  including document-event runs started by rows those runs wrote (``flow/engine_parts/lineage.py``, Q-54);
- the 24h window of the gateway's conversations (last inbound / outbound stamps);
- the expiry of saved flow data (``Flow State``) of the gateway's flows.

Nothing else moves: the site clock, other gateways and live gateways are untouched. Only a sandbox gateway can be
advanced (``GatewayAdapter.is_sandbox()``); a live number refuses.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import frappe
from frappe import _
from frappe.utils import get_datetime

from huf.ai.channels.reset.session import _is_sandbox, gateway_flows
from huf.ai.flow import state as flow_state
from huf.ai.flow.engine_parts import lineage
from huf.ai.flow.gateways.authority import may_write_gateway

MAX_ADVANCE_SECONDS = 90 * 24 * 3600


def _check(gateway: str, seconds) -> int:
	if not gateway or not frappe.db.exists("Gateway", gateway):
		frappe.throw(_("Gateway {0} was not found.").format(gateway), frappe.DoesNotExistError)
	if not may_write_gateway(gateway):
		frappe.throw(_("You need write access to Gateway {0} to move its clock.").format(gateway), frappe.PermissionError)
	try:
		seconds = int(seconds)
	except (TypeError, ValueError):
		frappe.throw(_("seconds must be a whole number."), frappe.ValidationError)
	if seconds <= 0 or seconds > MAX_ADVANCE_SECONDS:
		frappe.throw(_("seconds must be between 1 and {0}.").format(MAX_ADVANCE_SECONDS), frappe.ValidationError)
	if not _is_sandbox(gateway):
		frappe.throw(_("Gateway {0} is not a sandbox gateway: its clock cannot be moved.").format(gateway), frappe.PermissionError)
	return seconds


def _waiting_runs(gateway: str) -> list[dict]:
	"""Timer-waiting runs of the gateway's customers, and runs started by rows those runs (or their descendants) wrote."""
	rows = frappe.db.sql(
		"""select r.name, r.resume_at, r.waiting from `tabAgent Flow Run` r
		join `tabGateway Event` e on e.name = r.gateway_event
		where e.gateway = %s and r.status = 'Waiting Timer' and r.resume_at is not null""",
		(gateway,),
		as_dict=True,
	)
	descended = frappe.db.sql(
		"""select name, resume_at, waiting, trigger_payload from `tabAgent Flow Run`
		where status = 'Waiting Timer' and resume_at is not null and ifnull(gateway_event, '') = ''
		and trigger_type = 'Doc Event' and trigger_payload like %s""",
		(f"%{gateway}%",),  # a wildcard in the name only widens the match; the exact check is below
		as_dict=True,
	)
	return rows + [r for r in descended if lineage.origin_gateway(r.trigger_payload) == gateway]


def _shift_waiting_runs(gateway: str, delta: timedelta) -> list[tuple[str, datetime]]:
	rows = _waiting_runs(gateway)
	moved = []
	for row in rows:
		resume_at = get_datetime(row.resume_at) - delta
		try:
			waiting = json.loads(row.waiting or "{}")
		except ValueError:
			waiting = {}
		if isinstance(waiting, dict) and waiting.get("resume_at"):
			waiting["resume_at"] = resume_at.isoformat()
		frappe.db.set_value(
			"Agent Flow Run", row.name, {"resume_at": resume_at, "waiting": json.dumps(waiting, default=str)}, update_modified=False
		)
		moved.append((row.name, resume_at))
	return moved


def _shift_conversations(gateway: str, delta: timedelta) -> int:
	count = 0
	for row in frappe.get_all(
		"Channel Conversation", filters={"gateway": gateway}, fields=["name", "last_inbound_at", "last_outbound_at"], limit_page_length=0
	):
		values = {key: get_datetime(row[key]) - delta for key in ("last_inbound_at", "last_outbound_at") if row.get(key)}
		if values:
			frappe.db.set_value("Channel Conversation", row.name, values, update_modified=False)
			count += 1
	return count


def _shift_saved_data(flows: list[str], delta: timedelta) -> int:
	count = 0
	for flow_id in flows:
		for row in frappe.get_all(flow_state.DOCTYPE, filters={"flow_id": flow_id, "expires_at": ["is", "set"]}, fields=["name", "expires_at"], limit_page_length=0):
			frappe.db.set_value(flow_state.DOCTYPE, row.name, "expires_at", get_datetime(row.expires_at) - delta, update_modified=False)
			count += 1
	return count


def advance(gateway: str, seconds, *, wake: bool = True) -> dict:
	"""Move ``gateway``'s clock forward by ``seconds``; returns what moved and which runs were woken."""
	seconds = _check(gateway, seconds)
	delta = timedelta(seconds=seconds)
	moved = _shift_waiting_runs(gateway, delta)
	result = {
		"gateway": gateway,
		"advanced_seconds": seconds,
		"waiting_runs": len(moved),
		"conversations": _shift_conversations(gateway, delta),
		"saved_data_rows": _shift_saved_data(gateway_flows(gateway), delta),
		"woken": [],
	}
	if wake and moved:
		from huf.ai.flow.runs import park
		from huf.ai.transaction import commit_if_background

		commit_if_background()  # the workers that continue a woken run must see the moved times (a request commits at its end)

		now = datetime.now(timezone.utc).replace(tzinfo=None)
		result["woken"] = park.wake_chunk([name for name, at in moved if at <= now], now)
	return result
