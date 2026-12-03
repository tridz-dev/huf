# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Pure rendering of inbound WhatsApp Cloud API messages into agent-readable text.

No Frappe imports: used by the adapter (``whatsapp._message_event``) and by the
frappe_whatsapp mirror (``whatsapp_bridge.record_incoming``) so both agree.
"""

from __future__ import annotations

import json
import re
from typing import Any

MAX_CONTACTS = 5
MAX_PHONES_PER_CONTACT = 3
MAX_ORDER_ITEMS = 10
MAX_FORM_BYTES = 2048
_NAME_CAP = 100
_PHONE_CAP = 32
_PLACE_CAP = 200
_URL_CAP = 500
_ID_CAP = 128
_TITLE_CAP = 200

MEDIA_TYPES = ("image", "document", "audio", "video", "sticker")
# WhatsApp Message.content_type options (frappe_whatsapp) for each inbound type.
CONTENT_TYPES = {
	"text": "text", "document": "document", "image": "image", "video": "video", "audio": "audio",
	"sticker": "image", "reaction": "reaction", "location": "location", "contacts": "contact",
	"button": "button", "interactive": "interactive", "order": "order",
}


# Conversational types the agent may see. Anything else is record-only (see ``message_kind``).
CONVERSATIONAL_TYPES = frozenset(
	{"text", "interactive", "button", "location", "contacts", "order", *MEDIA_TYPES}
)
# kinds that are logged on a Gateway Event but never reach an agent or LLM
RECORD_ONLY_KINDS = frozenset({"edit", "revoke", "system", "unknown"})


def message_kind(msg_type: Any) -> str:
	"""Gateway kind for an inbound ``type``: message | reaction | unsupported | edit | revoke | system | unknown."""
	mtype = str(msg_type or "text")
	if mtype in CONVERSATIONAL_TYPES:
		return "message"
	if mtype in ("reaction", "unsupported", "edit", "revoke", "system"):
		return mtype
	return "unknown"


def cap(value: Any, limit: int) -> str:
	text = " ".join(str(value if value is not None else "").split())
	return text if len(text) <= limit else text[: max(limit - 1, 0)] + "…"


def _dict(value: Any) -> dict:
	return value if isinstance(value, dict) else {}


def _list(value: Any) -> list:
	return value if isinstance(value, list) else []


def cap_bytes(text: str, limit: int) -> str:
	raw = text.encode("utf-8")
	if len(raw) <= limit:
		return text
	return raw[: limit - 3].decode("utf-8", "ignore") + "..."


def coordinate(value: Any, limit: float) -> float | None:
	"""The exact latitude/longitude as a float, or None when it is not valid data (not a number, NaN/inf,
	outside +-``limit`` = 90 for latitude, 180 for longitude). Never -0.0. Nothing is rounded."""
	if isinstance(value, bool):
		return None
	try:
		number = float(value)
	except (TypeError, ValueError):
		return None
	if number != number or abs(number) > limit:
		return None
	return number + 0.0 if number != 0 else 0.0


def coarse_coordinate(value: Any, limit: float = 180) -> float | None:
	"""Rounded to 2 decimals. ONLY for technical diagnostics (raw_payload debug copy, logs), never business-facing fields."""
	number = coordinate(value, limit)
	if number is None:
		return None
	return round(number, 2) + 0.0 if round(number, 2) != 0 else 0.0


def _num_text(number: float) -> str:
	text = repr(number)
	return text[:-2] if text.endswith(".0") else text


def _lat_lng(loc: dict) -> tuple[float | None, float | None]:
	return coordinate(loc.get("latitude"), 90), coordinate(loc.get("longitude"), 180)


def render_location(loc: Any) -> str:
	"""Business-facing text with the real values: ``[Location: <name>, <address> (<lat>,<lng>) <url>]``."""
	loc = _dict(loc)
	lat, lng = _lat_lng(loc)
	pin = ",".join(_num_text(n) for n in (lat, lng) if n is not None)
	place = ", ".join(p for p in (cap(loc.get("name"), _NAME_CAP), cap(loc.get("address"), _PLACE_CAP)) if p)
	url = cap(loc.get("url"), _URL_CAP)
	parts = [place] if place else []
	if pin:
		parts.append(f"({pin})" if place else pin)
	if url:
		parts.append(url)
	return f"[Location: {' '.join(parts)}]" if parts else "[Location]"


def structured_detail(msg: Any) -> tuple[str, dict] | None:
	"""(kind, full payload) of what the sender shared, for the system of record; None when there is nothing structured.

	Coordinates that are not valid numbers are left out (invalid data is not user information); everything else is kept as sent."""
	msg = _dict(msg)
	mtype = msg.get("type")
	if mtype == "location" and isinstance(msg.get("location"), dict) and msg["location"]:
		loc = msg["location"]
		lat, lng = _lat_lng(loc)
		payload = {k: v for k, v in (("latitude", lat), ("longitude", lng)) if v is not None}
		payload.update({k: loc[k] for k in ("name", "address", "url") if loc.get(k)})
		return ("location", payload) if payload else None
	if mtype == "contacts":
		cards = [c for c in _list(msg.get("contacts")) if isinstance(c, dict)]
		return ("contacts", {"contacts": cards}) if cards else None
	return None


def mask_phone(value: Any) -> str:
	"""``***`` plus the last four digits; a raw contact number never reaches text or storage."""
	digits = "".join(ch for ch in str(value or "") if ch.isdigit())
	return f"***{digits[-4:]}" if digits else ""


_MEDIA_URL_KEYS = ("url", "link", "media_url")


# A signed media URL: Meta's media hosts, or any URL carrying an access token. Ordinary links stay.
_SIGNED_URL = re.compile(
	r"https?://(?:[\w-]+\.)*(?:fbsbx\.com|fbcdn\.net|whatsapp\.net)[^\s\"'<>]*|https?://[^\s\"'<>]*[?&]access_token=[^\s\"'<>]*",
	re.IGNORECASE,
)
SIGNED_URL_PLACEHOLDER = "[media-url-removed]"


def strip_signed_media_urls(value: Any) -> Any:
	"""Copy of ``value`` with every signed media URL, at any depth and in any string, replaced by a placeholder.

	Catches media nested where the top-level ``MEDIA_TYPES`` pass does not look (edit/revoke bodies, context,
	interactive replies, unknown message shapes)."""
	if isinstance(value, str):
		return _SIGNED_URL.sub(SIGNED_URL_PLACEHOLDER, value)
	if isinstance(value, dict):
		return {k: strip_signed_media_urls(v) for k, v in value.items()}
	if isinstance(value, (list, tuple)):
		return [strip_signed_media_urls(v) for v in value]
	return value


def scrub_pii(msg: dict) -> dict:
	"""Technical DIAGNOSTIC copy (Gateway Event raw_payload): sender and contact phones masked, location pin rounded to
	2 decimals with place name/address/url left out, signed media URLs removed. Business-facing text is never built from
	this copy; the full values live in WhatsApp Inbound Detail and are written there BEFORE this copy is used."""
	out = dict(msg)
	for key in ("from", "wa_id"):
		if out.get(key):
			out[key] = mask_phone(out[key])
	ctx = out.get("context")
	if isinstance(ctx, dict) and ctx.get("from"):
		out["context"] = {**ctx, "from": mask_phone(ctx["from"])}
	for kind in MEDIA_TYPES:
		media = out.get(kind)
		if isinstance(media, dict):
			out[kind] = {k: v for k, v in media.items() if k not in _MEDIA_URL_KEYS}
	loc = out.get("location")
	if isinstance(loc, dict):
		coarse = {"latitude": coarse_coordinate(loc.get("latitude"), 90), "longitude": coarse_coordinate(loc.get("longitude"), 180)}
		out["location"] = {k: v for k, v in coarse.items() if v is not None}
	cards = out.get("contacts")
	if isinstance(cards, list):
		safe = []
		for card in cards:
			if not isinstance(card, dict):
				continue
			card = {k: v for k, v in card.items() if k in ("name",) or k == "phones"}
			card["phones"] = [
				{"phone": mask_phone(ph.get("phone") or ph.get("wa_id"))}
				for ph in _list(card.get("phones")) if isinstance(ph, dict)
			]
			safe.append(card)
		out["contacts"] = safe
	return strip_signed_media_urls(out)


def render_contacts(contacts: Any) -> str:
	cards = [c for c in _list(contacts) if isinstance(c, dict)]
	lines = []
	for card in cards[:MAX_CONTACTS]:
		name = cap(_dict(card.get("name")).get("formatted_name"), _NAME_CAP)
		phones = []
		for ph in _list(card.get("phones"))[:MAX_PHONES_PER_CONTACT]:
			if isinstance(ph, dict):
				num = cap(ph.get("phone") or ph.get("wa_id"), _PHONE_CAP)
				if num:
					phones.append(num)
		body = " ".join(p for p in [name, " ".join(phones)] if p)
		lines.append(f"[Contact: {body}]" if body else "[Contact]")
	if len(cards) > MAX_CONTACTS:
		lines.append(f"[+{len(cards) - MAX_CONTACTS} more contacts]")
	return "\n".join(lines) or "[Contact]"


def render_order(order: Any) -> str:
	order = _dict(order)
	items = [i for i in _list(order.get("product_items")) if isinstance(i, dict)]
	head = f"{len(items)} item{'' if len(items) == 1 else 's'}"
	catalog = cap(order.get("catalog_id"), _ID_CAP)
	if catalog:
		head += f", catalog {catalog}"
	lines = []
	for item in items[:MAX_ORDER_ITEMS]:
		line = f"{cap(item.get('product_retailer_id'), _ID_CAP) or '?'} x{cap(item.get('quantity'), 12) or '?'}"
		if item.get("item_price") is not None and item.get("currency"):
			line += f" @ {cap(item.get('item_price'), 16)} {cap(item.get('currency'), 8)}"
		lines.append(line)
	if len(items) > MAX_ORDER_ITEMS:
		lines.append(f"(+{len(items) - MAX_ORDER_ITEMS} more)")
	text = f"[Order: {head}]"
	if lines:
		text += " " + ", ".join(lines)
	note = cap(order.get("text"), 500)
	return f"{text} {note}" if note else text


def parse_form_response(nfm: Any) -> dict:
	"""``response_json`` of an nfm_reply as a dict (``{}`` when absent; a non-object value is kept under ``_raw``)."""
	raw = _dict(nfm).get("response_json")
	if isinstance(raw, str) and raw.strip():
		try:
			raw = json.loads(raw)
		except ValueError:
			return {"_raw": raw.strip()}
	if isinstance(raw, dict):
		return raw
	return {"_raw": raw} if raw else {}


def render_form_response(nfm: Any) -> str:
	"""Agent-readable summary: ``Form submitted: key=value, ...`` (the flow token is not shown)."""
	data = parse_form_response(nfm)
	if "_raw" in data:
		body = str(data["_raw"]) if not isinstance(data["_raw"], (dict, list)) else json.dumps(data["_raw"], ensure_ascii=False)
	else:
		body = ", ".join(
			f"{k}={v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, separators=(',', ':'))}"
			for k, v in data.items()
			if k != "flow_token"
		)
	head = "Form submitted:"
	return f"{head} {cap_bytes(body, MAX_FORM_BYTES)}" if body else "Form submitted"


def render_interactive(interactive: Any) -> str:
	interactive = _dict(interactive)
	for key in ("button_reply", "list_reply"):
		if key in interactive:
			reply = _dict(interactive[key])
			return str(reply.get("title") or reply.get("id") or "")
	if "nfm_reply" in interactive or interactive.get("type") == "nfm_reply":
		return render_form_response(interactive.get("nfm_reply"))
	if "product" in interactive:
		product = _dict(interactive["product"])
		label = " ".join(
			p for p in [cap(product.get("title"), _TITLE_CAP), f"({cap(product.get('retailer_id'), _ID_CAP)})" if product.get("retailer_id") else ""] if p
		)
		return f"[Product: {label}]" if label else "[Product]"
	return "[interactive message]"


_REF_RE = re.compile(r"(?<![A-Za-z0-9_-])ref:([A-Za-z0-9_-]{1,64})", re.IGNORECASE)


def extract_referral_tag(message: dict, text: str) -> str:
	"""Routing tag for an inbound message, or "".

	Convention: the Click-to-WhatsApp ad id (``referral.source_id``) wins; otherwise the
	first ``ref:<tag>`` token in the text (case-insensitive, tag chars ``[A-Za-z0-9_-]``,
	1-64 long). ``#tag`` is not a tag. The token is left in the text.
	"""
	referral = _dict(_dict(message).get("referral"))
	source_id = str(referral.get("source_id") or "").strip()
	if source_id:
		return source_id
	match = _REF_RE.search(text or "")
	return match.group(1) if match else ""


def extract_button_payload(msg: Any) -> str:
	"""Structured payload of a template quick-reply button or an interactive button/list reply."""
	msg = _dict(msg)
	if msg.get("type") == "button":
		return str(_dict(msg.get("button")).get("payload") or "")
	if msg.get("type") == "interactive":
		interactive = _dict(msg.get("interactive"))
		for key in ("button_reply", "list_reply"):
			if key in interactive:
				return str(_dict(interactive[key]).get("id") or "")
	return ""


def parse_button_payload(raw: str) -> dict | None:
	"""Parse ``sol:<solution>|<free>`` into ``{"solution", "free"}``; None for any other format.

	Only the first ``|`` splits; ``free`` may be empty or contain further ``|``.
	"""
	if not isinstance(raw, str) or not raw.startswith("sol:"):
		return None
	solution, _, free = raw[4:].partition("|")
	solution = solution.strip()
	if not solution:
		return None
	return {"solution": solution, "free": free}


def render_system(system: Any) -> str:
	body = cap(_dict(system).get("body"), 300)
	return f"[system message] {body}" if body else "[system message]"


def render_unsupported(msg: dict) -> str:
	utype = cap(_dict(msg.get("unsupported")).get("type"), 40)
	errors = _list(msg.get("errors"))
	first = _dict(errors[0]) if errors else {}
	title = cap(first.get("title") or first.get("message"), 200)
	head = f"[unsupported message: {utype}]" if utype else "[unsupported message]"
	return f"{head} {title}" if title else head


def render_reaction(msg: dict) -> tuple[str, str, str]:
	"""Return (text, emoji, target message id). A removed reaction has no emoji."""
	reaction = _dict(msg.get("reaction"))
	emoji = cap(reaction.get("emoji"), 16)
	target = cap(reaction.get("message_id"), _ID_CAP)
	if emoji:
		return f"[Reaction: {emoji} to {target}]" if target else f"[Reaction: {emoji}]", emoji, target
	return (f"[Reaction removed from {target}]" if target else "[Reaction removed]"), "", target


def render_message_text(msg: Any) -> str:
	"""Agent-readable text for any inbound message dict ("" when nothing to say)."""
	msg = _dict(msg)
	mtype = msg.get("type") or "text"
	if mtype == "text":
		body = msg.get("text")
		return (_dict(body).get("body") if isinstance(body, dict) else body) or ""
	if mtype == "interactive":
		return render_interactive(msg.get("interactive"))
	if mtype == "button":
		button = _dict(msg.get("button"))
		return button.get("text") or button.get("payload") or ""
	if mtype == "location":
		return render_location(msg.get("location"))
	if mtype == "contacts":
		return render_contacts(msg.get("contacts"))
	if mtype == "order":
		return render_order(msg.get("order"))
	if mtype == "reaction":
		return render_reaction(msg)[0]
	if mtype == "system":
		return render_system(msg.get("system"))
	if mtype == "unsupported":
		return render_unsupported(msg)
	if mtype in MEDIA_TYPES:
		return _dict(msg.get(mtype)).get("caption") or f"[{mtype} message]"
	return f"[{cap(mtype, 40)} message]"
