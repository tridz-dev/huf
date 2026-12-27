# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Keep the text of what a sandbox gateway sent, so ``get_conversation`` shows both sides.

The Graph API keeps no copy of a message and Huf stored none for a flow step's send or a tool's send, so the outbound half
of a conversation read empty. A sandbox gateway (its Graph API is on the site's emulator allowlist) now writes one
``Channel Sent Message`` row per message it sent: the message id, a conversation link (never the phone number), the text and
the flow run and step when a step sent it. A live gateway keeps nothing: customers' real chats are not copied. Rows are
deleted after ``huf_sent_log_retention_days`` (default 14). Nothing here raises: a log that cannot be written never fails a send.
"""

from __future__ import annotations

from typing import Any

import frappe

DOCTYPE = "Channel Sent Message"
MAX_TEXT = 4096
DEFAULT_DAYS = 14
CONF = "huf_sent_log_retention_days"


def text_of(payload: Any) -> tuple[str, str]:
	"""``(kind, text)`` for a Graph ``/messages`` body; the text is what a customer would read ('' when there is none)."""
	if not isinstance(payload, dict):
		return "", ""
	kind = str(payload.get("type") or "")
	block = payload.get(kind) if isinstance(payload.get(kind), dict) else {}
	if kind == "text":
		return kind, str(block.get("body") or "")
	if kind == "interactive":
		parts = [
			(block.get("header") or {}).get("text") if isinstance(block.get("header"), dict) else None,
			(block.get("body") or {}).get("text") if isinstance(block.get("body"), dict) else None,
			(block.get("footer") or {}).get("text") if isinstance(block.get("footer"), dict) else None,
		]
		return f"interactive:{block.get('type') or ''}".rstrip(":"), "\n".join(str(p) for p in parts if p)
	if kind == "template":
		return kind, f"[template] {block.get('name') or ''}".strip()
	if kind in ("image", "video", "document", "audio", "sticker"):
		return kind, str(block.get("caption") or f"[{kind}]")
	if kind == "location":
		return kind, str(block.get("name") or block.get("address") or "[location]")
	if kind == "reaction":
		return kind, str(block.get("emoji") or "")
	return kind, f"[{kind}]" if kind else ""


def record(gateway: str | None, payload: Any, wamid: Any, sandbox: bool) -> None:
	"""Write the sent text of a sandbox gateway's message; a live gateway, an unknown id or any failure writes nothing.

	``sandbox`` is the caller's answer (the gateway adapter's ``is_sandbox()``): this module knows no provider.
	"""
	if not gateway or not wamid or not sandbox:
		return
	try:
		from huf.ai.channels import conversation as conv

		kind, text = text_of(payload)
		to = str((payload or {}).get("to") or "").strip()
		conversation = conv._open_name(gateway, to) if to else None
		run_id, node_id = _step()
		doc = frappe.get_doc(
			{
				"doctype": DOCTYPE, "gateway": gateway, "conversation": conversation, "provider_message_id": str(wamid)[:255],
				"kind": kind[:40], "text": text[:MAX_TEXT], "run_id": run_id or None, "node_id": node_id or None,
			}
		)
		doc.flags.ignore_permissions = True
		doc.flags.ignore_links = True
		doc.insert()
	except Exception:  # noqa: BLE001 - a log must never fail a send
		try:
			frappe.logger("huf").warning("sent message not logged", exc_info=True)
		except Exception:  # noqa: BLE001
			pass


def _step() -> tuple[str, str]:
	try:
		from huf.ai.flow.tool_executor import _ambient_run_context

		extra = getattr(_ambient_run_context.get(), "extra", None) or {}
		return str(extra.get("flow_run") or ""), str(extra.get("flow_node_id") or "")
	except Exception:  # noqa: BLE001
		return "", ""


def for_conversation(conversation: str) -> list[dict]:
	"""The logged outbound messages of one conversation, oldest first."""
	return frappe.get_all(
		DOCTYPE, filters={"conversation": conversation},
		fields=["name", "provider_message_id", "kind", "text", "run_id", "node_id", "creation", "gateway"],
		order_by="creation asc, name asc", limit_page_length=500,
	)


def purge_expired() -> int:
	"""Delete rows older than ``huf_sent_log_retention_days`` (default 14; ``0`` keeps everything). Daily job."""
	days = int(frappe.conf.get(CONF) if frappe.conf.get(CONF) is not None else DEFAULT_DAYS)
	if days <= 0:
		return 0
	cutoff = frappe.utils.add_to_date(frappe.utils.now_datetime(), days=-days)
	count = frappe.db.count(DOCTYPE, {"creation": ["<", cutoff]})
	if count:
		frappe.db.delete(DOCTYPE, {"creation": ["<", cutoff]})
	return count
