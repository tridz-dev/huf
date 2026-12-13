# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Telegram Bot API adapter.

This adapter owns only Telegram's native webhook verification, update
normalization, and outbound ``sendMessage`` delivery. It has no Frappe
persistence and no knowledge of routing or admission policy.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any, Callable, Mapping

from huf.ai.gateway_adapters.adapter import GatewayAdapter
from huf.ai.gateway_adapters.types import (
	GatewayAttachment,
	GatewayCapabilities,
	GatewayCredentialField,
	GatewayCredentialSchema,
	GatewayInboundRequest,
	GatewayReply,
	NormalizedGatewayEvent,
	OutboundDelivery,
)

# Telegram update fields that carry a downloadable file, mapped to the
# GatewayAttachment.kind label and the mime type Telegram itself doesn't
# always report (voice/video_note are always ogg/mp4 per the Bot API).
_ATTACHMENT_FIELDS: tuple[tuple[str, str], ...] = (
	("photo", "photo"),
	("document", "document"),
	("voice", "voice"),
	("audio", "audio"),
	("video", "video"),
	("video_note", "video_note"),
	("sticker", "sticker"),
	("animation", "animation"),
)


TELEGRAM_API_BASE = "https://api.telegram.org"
WEBHOOK_SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"


def _requests_post(url: str, *, json_data: Mapping[str, Any], timeout: int) -> Any:
	"""Lazily import requests so the SDK itself has no import-time dependency."""
	import requests

	return requests.post(url, json=json_data, timeout=timeout)


def _requests_get(url: str, *, params: Mapping[str, Any] | None = None, timeout: int) -> Any:
	"""Lazily import requests so the SDK itself has no import-time dependency."""
	import requests

	return requests.get(url, params=params, timeout=timeout)


class TelegramGatewayAdapter(GatewayAdapter):
	"""Authenticate Telegram Bot API webhook updates and deliver text replies."""

	provider_id = "telegram"
	credential_schema = GatewayCredentialSchema(
		(
			GatewayCredentialField("token", "Telegram Bot Token"),
			GatewayCredentialField(
				"webhook_secret",
				"Webhook secret token",
				required=True,
				description=(
					"Value passed to Telegram's setWebhook secret_token; "
					"verified against the X-Telegram-Bot-Api-Secret-Token header."
				),
			),
		)
	)
	capabilities = GatewayCapabilities(
		frozenset({"webhook"}),
		supports_thread_reply=True,
		max_outbound_messages_per_second=30,
	)

	def __init__(
		self,
		credentials: Mapping[str, str],
		*,
		http_post: Callable[..., Any] = _requests_post,
		http_get: Callable[..., Any] = _requests_get,
		download_attachments: bool = True,
	) -> None:
		missing = self.credential_schema.missing_required(credentials)
		if missing:
			raise ValueError("Telegram adapter is missing required credentials: " + ", ".join(missing))
		self._token = credentials["token"]
		self._webhook_secret = credentials.get("webhook_secret", "")
		self._http_post = http_post
		self._http_get = http_get
		# Real file downloads (GW-31) hit the network and Frappe's File
		# doctype; tests that only care about event normalization can disable
		# this and assert on the bare file_id instead.
		self._download_attachments = download_attachments

	def verify_inbound(self, request: GatewayInboundRequest) -> bool:
		"""Verify webhook secret token using constant-time comparison.

		Requires webhook_secret to be configured at Gateway creation (no fallback).
		Fails closed (returns False) if:
		- webhook_secret is not configured
		- X-Telegram-Bot-Api-Secret-Token header is missing
		- provided secret does not match configured secret

		Uses hmac.compare_digest for constant-time comparison to prevent timing attacks.
		"""
		# Fail closed: webhook_secret is mandatory (schema marks it required=True)
		if not self._webhook_secret:
			return False

		# Look for secret in header
		provided = request.headers.get(WEBHOOK_SECRET_HEADER, "").strip()

		# Fail closed if header is not provided
		if not provided:
			return False

		# Use constant-time comparison to prevent timing attacks
		import hmac
		return hmac.compare_digest(provided, self._webhook_secret)

	def normalize_inbound(self, request: GatewayInboundRequest) -> NormalizedGatewayEvent:
		if not self.verify_inbound(request):
			raise ValueError("Telegram webhook secret verification failed")

		try:
			update = json.loads(request.body.decode("utf-8")) if request.body else {}
		except (UnicodeDecodeError, json.JSONDecodeError) as exc:
			raise ValueError("Invalid Telegram update payload") from exc

		message = update.get("message") or update.get("edited_message") or {}
		chat = message.get("chat") or {}
		sender = message.get("from") or {}

		provider_event_id = str(update.get("update_id") or "")
		sender_id = str(sender.get("id") or "")
		conversation_id = str(chat.get("id") or "")
		if not provider_event_id or not sender_id or not conversation_id:
			raise ValueError("Telegram update is missing update, sender, or chat identifiers")

		chat_type = str(chat.get("type") or "private")
		text = str(message.get("text") or message.get("caption") or "")
		mentioned = any(
			entity.get("type") in ("mention", "bot_command")
			for entity in (message.get("entities") or [])
		)

		username = str(sender.get("username") or "").strip()
		first_name = str(sender.get("first_name") or "").strip()
		display_name = f"@{username}" if username else first_name

		attachments = self._extract_attachments(message)
		if self._download_attachments and attachments:
			attachments = tuple(self._download_attachment(attachment) for attachment in attachments)

		return NormalizedGatewayEvent(
			provider_event_id=provider_event_id,
			sender_id=sender_id,
			conversation_id=conversation_id,
			message_text=text,
			thread_id=str(message["message_id"]) if message.get("message_id") is not None else None,
			is_room=chat_type in {"group", "supergroup"},
			mentioned=mentioned,
			raw_payload=update,
			display_name=display_name,
			attachments=attachments,
		)

	@staticmethod
	def _extract_attachments(message: Mapping[str, Any]) -> tuple[GatewayAttachment, ...]:
		"""Build GatewayAttachment entries for any media fields on the message.

		Telegram's ``photo`` field is a list of ``PhotoSize`` objects at
		increasing resolution; the largest (last) entry is used. Every other
		media field is a single object carrying ``file_id`` directly.
		"""
		attachments: list[GatewayAttachment] = []
		for field_name, kind in _ATTACHMENT_FIELDS:
			value = message.get(field_name)
			if not value:
				continue
			entry = value[-1] if isinstance(value, list) else value
			if not isinstance(entry, Mapping):
				continue
			file_id = entry.get("file_id")
			if not file_id:
				continue
			attachments.append(
				GatewayAttachment(
					kind=kind,
					file_id=str(file_id),
					mime_type=str(entry.get("mime_type") or ""),
					filename=str(entry.get("file_name") or ""),
				)
			)
		return tuple(attachments)

	def _download_attachment(self, attachment: GatewayAttachment) -> GatewayAttachment:
		"""Resolve a Telegram ``file_id`` to real content and save it as a Frappe File (GW-31).

		Best-effort: Telegram's ``getFile``/file-download calls, and the Frappe
		``File`` doctype save, can each fail independently (network blip,
		expired file_id, no Frappe request context). On any failure this
		returns the original attachment unchanged -- the bare ``file_id`` still
		reaches the Gateway Event and the prompt, so a transient failure here
		degrades to "caption/type only", never to a lost event.
		"""
		try:
			get_file_resp = self._http_get(
				f"{TELEGRAM_API_BASE}/bot{self._token}/getFile",
				params={"file_id": attachment.file_id},
				timeout=15,
			)
			if hasattr(get_file_resp, "raise_for_status"):
				get_file_resp.raise_for_status()
			get_file_body = get_file_resp.json() if hasattr(get_file_resp, "json") else get_file_resp
			if not isinstance(get_file_body, Mapping) or not get_file_body.get("ok"):
				return attachment

			file_path = (get_file_body.get("result") or {}).get("file_path")
			if not file_path:
				return attachment

			download_resp = self._http_get(
				f"{TELEGRAM_API_BASE}/file/bot{self._token}/{file_path}",
				timeout=30,
			)
			if hasattr(download_resp, "raise_for_status"):
				download_resp.raise_for_status()
			content = download_resp.content if hasattr(download_resp, "content") else download_resp
			if content is None:
				return attachment

			filename = attachment.filename or file_path.rsplit("/", 1)[-1]

			import frappe

			file_doc = frappe.get_doc(
				{
					"doctype": "File",
					"file_name": filename,
					"content": content,
					"is_private": 1,
				}
			)
			file_doc.insert(ignore_permissions=True)
			return replace(attachment, filename=filename, frappe_file=file_doc.file_url)
		except Exception:
			return attachment

	def send_reply(self, reply: GatewayReply) -> OutboundDelivery:
		"""Send a Telegram ``sendMessage`` text reply using the bot token."""
		url = f"{TELEGRAM_API_BASE}/bot{self._token}/sendMessage"
		data: dict[str, Any] = {
			"chat_id": reply.conversation_id,
			"text": reply.text,
		}
		if reply.reply_to_provider_message_id:
			try:
				data["reply_to_message_id"] = int(reply.reply_to_provider_message_id)
			except (TypeError, ValueError):
				pass

		response = self._http_post(url, json_data=data, timeout=10)
		if hasattr(response, "raise_for_status"):
			response.raise_for_status()
		body = response.json() if hasattr(response, "json") else response
		if not isinstance(body, Mapping) or not body.get("ok"):
			description = body.get("description") if isinstance(body, Mapping) else "Telegram API rejected reply"
			raise ValueError(f"Telegram sendMessage failed: {description}")

		result = body.get("result") or {}
		message_id = result.get("message_id")
		if message_id is None:
			raise ValueError("Telegram sendMessage response did not include a message_id")
		return OutboundDelivery(str(message_id), provider_response=body)
