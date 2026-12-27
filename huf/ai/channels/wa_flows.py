"""WhatsApp Flows: list/cache the WABA's Flows, send a flow message, record nfm_reply form responses."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from typing import Any, Callable

import frappe
from frappe import _
from frappe.utils import add_to_date, get_datetime, now_datetime

from huf.ai.channels import run_as
from huf.ai.channels.pipeline import Decision
from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.gateway_adapters import whatsapp_inbound as inbound
from huf.ai.whatsapp.setup import token_check
from huf.ai.api_support import require_gateway_admin_or

ADMIN_ROLES = ("System Manager", "Huf Admin")
TOKEN_PREFIX = "huf:"


def _require_flows_manage() -> None:
	"""An admin, ``system.integrations.manage`` or the ``whatsapp.flows.manage`` capability."""
	require_gateway_admin_or("whatsapp.flows.manage", "Not permitted to manage WhatsApp Flows")


def _graph_get(url: str, params=None, headers=None):
	import requests

	return requests.get(url, params=params, headers=headers, timeout=token_check.HTTP_TIMEOUT, allow_redirects=False)


def fetch_flows(gateway: str, http_get: Callable[..., Any] | None = None) -> list[dict]:
	"""Flows of the gateway's WABA from Graph (``/{waba_id}/flows``). Raises frappe.ValidationError (no token in text)."""
	creds = token_check.resolve_credentials(gateway)
	if not creds.get("waba_id"):
		frappe.throw(_("This gateway has no WhatsApp Business Account ID."))
	url = f"{creds['base']}/{creds['waba_id']}/flows"
	rows: list[dict] = []
	params: dict | None = {"fields": "id,name,status,categories", "limit": 100}
	for _page in range(20):
		try:
			status, body = token_check._call(
				http_get or _graph_get, url, params=params, headers={"Authorization": f"Bearer {creds['token']}"}
			)
		except Exception as exc:
			frappe.throw(_unreachable(exc))
		err = token_check._error_of(status, body)
		if err:
			frappe.throw(_("Meta refused the Flows request ({0}).").format(err.get("code")))
		rows += [r for r in body.get("data") or [] if isinstance(r, dict) and r.get("id")]
		after = ((body.get("paging") or {}).get("cursors") or {}).get("after")
		if not (body.get("paging") or {}).get("next") or not after:
			break
		params = {"fields": "id,name,status,categories", "limit": 100, "after": after}
	return rows


@frappe.whitelist(methods=["POST"])
def list_wa_flows(gateway: str, refresh: int | str = 1) -> list[dict]:
	"""Flows managers: sync the WABA's Flows into the ``WhatsApp Flow Cache`` doctype and return them (``refresh=0`` = cache only)."""
	return sync_flows(gateway, refresh)


GONE_STATUS = "DELETED"  # a Flow that left Meta but still has answers recorded against it


def _forget_flow(name: str) -> None:
	"""A Flow gone from Meta: drop its cache row, or keep it marked ``DELETED`` while form answers still link to it
	(deleting would fail with a link error and stop the whole sync). A DELETED row is never listed or sent."""
	if frappe.db.exists("WhatsApp Flow Response", {"flow": name}):
		frappe.db.set_value("WhatsApp Flow Cache", name, "status", GONE_STATUS)
	else:
		frappe.delete_doc("WhatsApp Flow Cache", name, ignore_permissions=True)


def _unreachable(exc: Exception) -> str:
	"""What failed, in words, without echoing the error text (it could carry the token)."""
	import requests

	if isinstance(exc, token_check._Timeout) or isinstance(exc, requests.Timeout):
		return _("Meta did not answer in time.")
	if isinstance(exc, (token_check._Transport, requests.RequestException)):
		return _("Couldn't reach Meta.")
	return _("The request to Meta failed ({0}).").format(type(exc).__name__)


def sync_flows(gateway: str, refresh: int | str = 1, http_get: Callable[..., Any] | None = None) -> list[dict]:
	_require_flows_manage()
	if not gateway or not frappe.db.exists("Gateway", gateway):
		frappe.throw(_("Gateway not found."))
	if str(refresh) not in ("0", "false", "False"):
		now = now_datetime()
		seen = set()
		for row in fetch_flows(gateway, http_get):
			seen.add(str(row["id"]))
			values = {
				"flow_name": str(row.get("name") or "")[:255],
				"status": str(row.get("status") or "")[:32],
				"categories": ",".join(str(c) for c in (row.get("categories") or [])),
				"last_synced": now,
			}
			name = frappe.db.get_value("WhatsApp Flow Cache", {"gateway": gateway, "flow_id": str(row["id"])})
			if name:
				frappe.db.set_value("WhatsApp Flow Cache", name, values)
			else:  # the cache is Huf's own bookkeeping: whoever passed _require_flows_manage may refresh it
				frappe.get_doc({"doctype": "WhatsApp Flow Cache", "gateway": gateway, "flow_id": str(row["id"]), **values}).insert(ignore_permissions=True)
		for name, fid in frappe.get_all("WhatsApp Flow Cache", {"gateway": gateway}, ["name", "flow_id"], as_list=True):
			if fid not in seen:
				_forget_flow(name)
	return frappe.get_all(
		"WhatsApp Flow Cache", {"gateway": gateway, "status": ["!=", GONE_STATUS]},
		["name", "flow_id", "flow_name", "status", "categories", "last_synced"], order_by="flow_name asc",
	)


FLOW_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,199}$")
FLOW_CATEGORIES = (
	"SIGN_UP", "SIGN_IN", "APPOINTMENT_BOOKING", "LEAD_GENERATION", "CONTACT_US", "CUSTOMER_SUPPORT", "SURVEY", "OTHER",
)


def _graph_post(url: str, data=None, files=None, headers=None):
	import requests

	return requests.post(url, data=data, files=files, headers=headers, timeout=token_check.HTTP_TIMEOUT, allow_redirects=False)


def _post(gateway: str, path: str, data=None, files=None, http_post=None) -> dict:
	"""POST to Graph under the WABA/flow id; error text never carries the token. Returns the JSON body."""
	_require_flows_manage()
	creds = token_check.resolve_credentials(gateway)
	url = f"{creds['base']}/{path.format(waba=creds.get('waba_id'))}"
	try:
		resp = (http_post or _graph_post)(url, data=data, files=files, headers={"Authorization": f"Bearer {creds['token']}"})
		body = resp.json()
		status = int(getattr(resp, "status_code", 0) or 0)
	except Exception as exc:
		frappe.throw(_unreachable(exc))
	body = body if isinstance(body, dict) else {}
	err = token_check._error_of(status, body)
	if err:
		frappe.throw(_("Meta refused the Flows request ({0}).").format(err.get("code")))
	return body


def create_flow_api(gateway: str, name: str, categories: list[str], http_post=None) -> dict:
	"""Create a draft Flow on the gateway's WABA. Returns ``{"id": ...}``."""
	if not FLOW_NAME_RE.match(name or ""):
		frappe.throw(_("Flow name must be lowercase letters, digits and underscores."))
	bad = [c for c in categories or [] if c not in FLOW_CATEGORIES]
	if not categories or bad:
		frappe.throw(_("Flow categories must be from: {0}.").format(", ".join(FLOW_CATEGORIES)))
	body = _post(gateway, "{waba}/flows", data={"name": name, "categories": json.dumps(list(categories))}, http_post=http_post)
	return {"id": str(body.get("id") or "")}


def upload_flow_json_api(gateway: str, flow_id: str, flow_json: dict | str, http_post=None) -> dict:
	"""Upload (replace) the Flow JSON of a DRAFT flow; returns ``{"success", "validation_errors"}``."""
	if isinstance(flow_json, dict):
		flow_json = json.dumps(flow_json, ensure_ascii=False)
	body = _post(
		gateway, f"{flow_id}/assets", data={"name": "flow.json", "asset_type": "FLOW_JSON"},
		files={"file": ("flow.json", flow_json, "application/json")}, http_post=http_post,
	)
	return {"success": bool(body.get("success")), "validation_errors": body.get("validation_errors") or []}


def fetch_flow_validation(gateway: str, flow_id: str, http_get: Callable[..., Any] | None = None) -> list[dict]:
	"""Validation errors of the flow's current JSON (``GET /{flow}?fields=validation_errors``)."""
	_require_flows_manage()
	creds = token_check.resolve_credentials(gateway)
	status, body = token_check._call(
		http_get or _graph_get, f"{creds['base']}/{flow_id}", params={"fields": "validation_errors,status"},
		headers={"Authorization": f"Bearer {creds['token']}"},
	)
	err = token_check._error_of(status, body)
	if err:
		frappe.throw(_("Meta refused the Flows request ({0}).").format(err.get("code")))
	return body.get("validation_errors") or []


def publish_flow_api(gateway: str, flow_id: str, http_post=None) -> dict:
	"""Publish a flow. Permanent: the JSON is immutable afterwards. Refused while validation errors exist."""
	_require_flows_manage()
	if fetch_flow_validation(gateway, flow_id):
		frappe.throw(_("Flow has validation errors; fix them before publishing."))
	return {"success": bool(_post(gateway, f"{flow_id}/publish", http_post=http_post).get("success"))}


@frappe.whitelist(methods=["POST"])
def create_wa_flow(gateway: str, name: str, categories: str, flow_json: str | None = None) -> dict:
	_require_flows_manage()
	cats = json.loads(categories) if isinstance(categories, str) else categories
	out = create_flow_api(gateway, name, cats)
	if flow_json and out["id"]:
		out["upload"] = upload_flow_json_api(gateway, out["id"], flow_json)
	return out


@frappe.whitelist(methods=["POST"])
def publish_wa_flow(gateway: str, flow_id: str) -> dict:
	return publish_flow_api(gateway, flow_id)


@frappe.whitelist(methods=["POST"])
def upload_wa_flow_json(gateway: str, flow_id: str, flow_json: str) -> dict:
	"""Replace the JSON of a draft Flow on the gateway's WABA. Returns ``{success, validation_errors}``."""
	_require_flows_manage()
	return upload_flow_json_api(gateway, flow_id, flow_json)


@frappe.whitelist()
def get_wa_flow_validation(gateway: str, flow_id: str) -> list[dict]:
	"""Validation errors of a Flow's current JSON, as reported by Meta."""
	_require_flows_manage()
	return fetch_flow_validation(gateway, flow_id)


SIGNED_TOKEN_TTL_HOURS = 24


def _token_sig(flow_id: str, event: str, sender_hash: str, exp: int) -> str:
	from frappe.utils.password import get_encryption_key

	key = str(get_encryption_key()).encode()
	return hmac.new(key, f"{flow_id}|{event}|{sender_hash}|{exp}".encode(), hashlib.sha256).hexdigest()[:24]


def _sender_hash(sender: str) -> str:
	digits = "".join(ch for ch in str(sender or "") if ch.isdigit()) or str(sender or "")
	return hashlib.sha256(digits.encode()).hexdigest()[:10]


def sign_flow_token(flow_id: str, event: str, sender: str, ttl_hours: int = SIGNED_TOKEN_TTL_HOURS, now=None) -> str:
	"""Flow token bound to the Gateway Event and sender (hashed, never the number) that expires after ``ttl_hours``:
	``huf:<flow_id>:<event>.<sender_hash>.<expiry_epoch>.<hmac>``."""
	exp = int(get_datetime(add_to_date(now or now_datetime(), hours=ttl_hours)).timestamp())
	sh = _sender_hash(sender)
	return f"{TOKEN_PREFIX}{flow_id}:{event}.{sh}.{exp}.{_token_sig(flow_id, event, sh, exp)}"


def verify_flow_token(token: str, sender: str | None = None, now=None) -> dict | None:
	"""``{"flow_id", "event", "expires"}`` for an authentic, unexpired signed token (and, when ``sender`` is given,
	one issued for that sender), else None. The sender identity must come from this check, never from the form."""
	token = str(token or "")
	if not token.startswith(TOKEN_PREFIX):
		return None
	flow_id, sep, rest = token[len(TOKEN_PREFIX):].partition(":")
	parts = rest.rsplit(".", 3)
	if not sep or len(parts) != 4 or not parts[2].isdigit():
		return None
	event, sh, exp, sig = parts[0], parts[1], int(parts[2]), parts[3]
	if not hmac.compare_digest(sig, _token_sig(flow_id, event, sh, exp)):
		return None
	if exp < int(get_datetime(now or now_datetime()).timestamp()):
		return None
	if sender is not None and not hmac.compare_digest(sh, _sender_hash(sender)):
		return None
	return {"flow_id": flow_id, "event": event, "expires": exp}


def build_flow_spec(flow_id: str, cta: str, body: str = "", screen: str | None = None, data: Any = None,
	draft: bool = False, flow_token: str | None = None) -> dict[str, Any]:
	spec = {
		"body": body or cta, "flow_id": flow_id, "flow_cta": cta,
		"flow_token": flow_token or f"{TOKEN_PREFIX}{flow_id}:{frappe.generate_hash(length=10)}",
		"screen": screen, "flow_data": data if isinstance(data, dict) else None,
		"flow_action": "navigate" if (screen or data) else None,
	}
	if draft:
		spec["mode"] = "draft"
	return spec


def parsed_response(nfm: dict) -> dict:
	"""Parsed ``response_json`` of an nfm_reply (flow_token included)."""
	return inbound.parse_form_response(nfm)


def _refused(code: str, message: str) -> str:
	return json.dumps({"success": False, "error": code, "message": message})


def _send_direct(gateway: str, to: str, spec: dict) -> dict[str, Any]:
	"""Send a ``flow`` message straight to the Graph API with the gateway's own credentials (no WhatsApp Account).

	The caller has applied the recipient, opt-out and window checks."""
	from huf.ai.gateway_webhook import get_gateway_adapter

	payload, errors = bridge.wm.build_interactive_payload(bridge.normalize_phone(to), "flow", spec, None)
	if errors or not payload:
		return {"success": False, "error": "invalid_params", "message": "; ".join(e.get("message", "") for e in errors or [])}
	try:
		delivery = get_gateway_adapter(frappe.get_doc("Gateway", gateway))._graph_send(payload)
	except Exception as exc:  # the adapter raises its own send error with a readable message
		return {"success": False, "error": "send_failed", "message": str(exc)}
	return {"success": True, "message_id": delivery.provider_message_id}


def send_flow(gateway: str, to: str, flow_name: str, cta: str, body: str = "", screen: str | None = None,
	data: Any = None, send: Callable[..., Any] | None = None, draft: bool = False, flow_token: str | None = None,
	event: str | None = None, trusted: bool = False) -> dict[str, Any]:
	"""Send an interactive ``flow`` message from ``gateway`` to ``to`` (opt-out, allow-list and 24h gate apply).

	With ``event`` the flow_token is signed with that Gateway Event and the recipient and expires
	(``verify_flow_token``); ``flow_token`` overrides it with a caller-built token. ``trusted`` is for the gateway's
	own automatic replies, which run as Guest: it skips only the WhatsApp Message create permission, never the
	opt-out, allow-list, window or pre-send gates above."""
	flow = frappe.db.get_value(
		"WhatsApp Flow Cache", {"gateway": gateway, "flow_name": flow_name}, ["name", "flow_id", "status"], as_dict=True
	)
	if not flow:
		return {"success": False, "error": "flow_not_found", "message": f"Unknown flow {flow_name!r}; sync flows first."}
	if (flow.status or "").upper() != ("DRAFT" if draft else "PUBLISHED"):
		return {"success": False, "error": "flow_not_sendable", "message": f"Flow status is {flow.status}."}
	from huf.ai.whatsapp import management as mgmt, outbound_policy as policy

	try:
		policy.check_recipient(gateway, to)
	except policy.OutboundRefused as exc:
		return {"success": False, "error": exc.code, "message": str(exc)}
	gated = mgmt._free_form_gate(gateway, bridge.normalize_phone(to))
	if gated:
		return gated
	if not flow_token and event:
		flow_token = sign_flow_token(flow.flow_id, event, to)
	spec = build_flow_spec(flow.flow_id, cta, body, screen, data, draft, flow_token)
	account = mgmt._resolve_account_name(mgmt._gateway_whatsapp_account(gateway))
	if isinstance(account, dict):
		if send is not None or mgmt._gateway_whatsapp_account(gateway):
			return account  # a linked account that cannot be used is a real error; only direct mode sends without one
		res = _send_direct(gateway, to, spec)  # direct mode: no WhatsApp Account to send through
		return {**res, "flow_token": spec["flow_token"]} if res.get("success") else res
	try:
		res = (
			send(account, to, "flow", spec) if send
			else bridge.send_interactive(account, to, "flow", spec, trusted=trusted, gateway_name=gateway)
		)
	except bridge.BridgeError as exc:
		return dict(exc.payload, success=False)
	return {"success": True, "flow_token": spec["flow_token"], "message_id": (res or {}).get("message_id")}


def handle_send_wa_flow(flow_name: str = "", cta: str = "", screen: str = "", data: Any = None, **_ignored) -> str:
	"""Agent tool: send a Flow form to the current conversation's contact. Returns JSON; never raises."""
	try:
		if isinstance(data, str) and data.strip():
			data = json.loads(data)
		name = run_as.current_conversation()
		if not name:
			return _refused("no_conversation", "No active channel conversation.")
		conv = frappe.db.get_value("Channel Conversation", name, ["gateway", "contact_handle"], as_dict=True)
		if not conv:
			return _refused("no_conversation", "No active channel conversation.")
		if not flow_name or not cta:
			return _refused("invalid_params", "flow_name and cta are required.")
		return json.dumps(send_flow(conv.gateway, conv.contact_handle, flow_name, cta, screen=screen or None, data=data), default=str)
	except Exception:
		frappe.log_error(title="send_wa_flow failed")
		return _refused("send_failed", "Could not send the flow.")


def record_response(gateway: str, nfm: dict, conversation: str | None = None) -> str:
	"""Create a ``WhatsApp Flow Response`` from an nfm_reply dict; returns its name."""
	data = inbound.parse_form_response(nfm)
	token = str(data.get("flow_token") or "")
	flow = None
	if token.startswith(TOKEN_PREFIX):
		fid = token[len(TOKEN_PREFIX):].split(":", 1)[0]
		flow = frappe.db.get_value("WhatsApp Flow Cache", {"gateway": gateway, "flow_id": fid})
	doc = frappe.get_doc(
		{
			"doctype": "WhatsApp Flow Response", "gateway": gateway, "conversation": conversation, "flow": flow,
			"flow_token": token[:255], "received_at": now_datetime(), "response": json.dumps(data, ensure_ascii=False),
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


REDACTED_KEY = "_redacted"


def _mask_token(token: str) -> str:
	"""Masked flow_token id: keeps the ``huf:<flow_id>:`` prefix and the last 4 chars of the random part."""
	if not token:
		return ""
	head, sep, tail = token.rpartition(":")
	return f"{head}{sep}***{tail[-4:]}" if sep else f"***{token[-4:]}"


def scrub_nfm_reply(nfm: dict) -> dict:
	"""Copy of an nfm_reply safe to keep on the Gateway Event: the respondent's answers (``response_json``)
	and ``body`` are replaced by a placeholder carrying the field names only; the answers live in the
	``WhatsApp Flow Response`` record."""
	data = inbound.parse_form_response(nfm)
	token = str(data.get("flow_token") or "")
	out = {k: v for k, v in (nfm or {}).items() if k not in ("response_json", "body")}
	out["response_json"] = json.dumps(
		{
			REDACTED_KEY: "see WhatsApp Flow Response",
			"keys": sorted(k for k in data if k != "flow_token"),
			"flow_token": _mask_token(token),
		}
	)
	return out


def _is_scrubbed(nfm: dict) -> bool:
	return REDACTED_KEY in inbound.parse_form_response(nfm)


def flow_response_hook(context: dict) -> Decision | None:
	"""Pre-route hook: record nfm_reply form responses, then scrub the answers from the Gateway Event
	raw_payload (G4). Side effect only; never changes the route."""
	event = context.get("event")
	if not event or not context.get("gateway"):
		return None
	row = frappe.db.get_value("Gateway Event", event, ["raw_payload", "channel_conversation"], as_dict=True)
	if not row or not row.raw_payload:
		return None
	raw = row.raw_payload
	if isinstance(raw, str):
		raw = json.loads(raw)
	interactive = ((raw or {}).get("message") or {}).get("interactive") or {}
	nfm = interactive.get("nfm_reply")
	if interactive.get("type") == "nfm_reply" or nfm:
		if nfm and _is_scrubbed(nfm):
			return None  # redelivered hook run: already recorded and scrubbed
		name = record_response(context["gateway"], nfm or {}, row.channel_conversation)  # full response, before the scrub
		frappe.db.set_value("WhatsApp Flow Response", name, "gateway_event", event, update_modified=False)  # flow triggers read it back
		if nfm:
			raw["message"]["interactive"]["nfm_reply"] = scrub_nfm_reply(nfm)
			frappe.db.set_value("Gateway Event", event, "raw_payload", json.dumps(raw, ensure_ascii=False), update_modified=False)
	return None
