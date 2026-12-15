"""Realtime provider session configuration for DeskAI voice.

Split out of ``voice_actions`` to keep that module small; ``voice_actions.realtime_session_config``
delegates here. Session reads and policy go through ``voice_actions`` so there is one source.
"""

from __future__ import annotations

from typing import Any

from huf.ai.deskai import action_registry

REALTIME_RATE = 24000  # OpenAI Realtime GA: PCM16 mono at 24 kHz in both directions

ARG_HINTS = {
	"web_page_create": (
		"Create a Web Page from the Web Template on screen. args: title (string), route (lowercase, "
		"e.g. hello), published (boolean, default false), values (object mapping each template field "
		"name to the text to show, e.g. the heading)."
	),
	"desk_page_register": (
		"Register a Desk page for the module on screen. args: module, page_name, title, island, roles."
	),
	"report_builder_save": (
		"Save a Report Builder report. args: report_name, ref_doctype, fields, optional filters, "
		"order_by, page_length."
	),
	"studio_draft_text": ("Draft a text change in Studio. args: app_name, section_id, text_block_id, text."),
}
_STR = {"type": "string"}
ARG_SCHEMAS = {
	"web_page_create": {
		"type": "object",
		"properties": {
			"title": _STR,
			"route": _STR,
			"published": {"type": "boolean"},
			"values": {
				"type": "object",
				"description": 'Template field name to text, e.g. {"heading": "Hello"}.',
				"additionalProperties": _STR,
			},
		},
		"required": ["title", "route", "published", "values"],
	},
	"desk_page_register": {
		"type": "object",
		"properties": {
			"module": _STR,
			"page_name": _STR,
			"title": _STR,
			"island": _STR,
			"roles": {"type": "array", "items": _STR},
		},
		"required": ["module", "page_name", "title", "island", "roles"],
	},
	"report_builder_save": {
		"type": "object",
		"properties": {
			"report_name": _STR,
			"ref_doctype": _STR,
			"fields": {"type": "array", "items": _STR},
			"filters": {"type": "object"},
			"order_by": _STR,
			"page_length": {"type": "integer"},
		},
		"required": ["report_name", "ref_doctype", "fields"],
	},
}
INSTRUCTIONS = (
	"You are the voice assistant inside Frappe Desk. Keep replies short. You can only propose changes: "
	"call the matching function with an args object holding the values the user asked for; the target is always the record "
	"on screen. Nothing is applied until the user confirms on screen, so say that a proposal is ready "
	"for review rather than claiming the change is done. Voice always asks: the chat's Auto and Full "
	"approval modes never apply a spoken proposal."
)


def _register_action_kinds() -> None:
	"""Import the handler modules so their kinds are registered in this process.

	Kinds register when their module is imported. The Frappe web workers import them through the
	whitelisted routes; the standalone voice sidecar never does, so without this its registry holds
	only the two Studio kinds and every spoken action is rejected as unknown.
	"""
	from huf.ai.deskai import page_action_api, report_action_api, webpage_action_api


def build_session_config(session_id: str) -> dict[str, Any]:
	"""GA ``session.update`` payload for the provider: audio formats, transcription, VAD and tools.

	Tools are the registered action kinds that site policy currently allows. Declaring them lets the
	model call them; every call still becomes a proposal through ``relay_frame``.
	"""
	from huf.ai.deskai import voice_actions as va

	_register_action_kinds()
	record = va._read(session_id)
	context = (record or {}).get("context") or {}
	tools: list[dict[str, Any]] = []
	try:
		allowed = va._read_policy()["allowed_actions"]
	except Exception:  # noqa: BLE001 - voice must still connect without tools
		allowed = []
	for kind in sorted(action_registry.kinds()):
		spec = action_registry.get(kind)
		if kind not in allowed or spec.policy_capability not in allowed:
			continue
		tools.append(
			{
				"type": "function",
				"name": kind,
				"description": ARG_HINTS.get(kind, kind),
				"parameters": {
					"type": "object",
					"properties": {"args": ARG_SCHEMAS.get(kind, {"type": "object"})},
					"required": ["args"],
				},
			}
		)
	screen = (
		f" The record on screen is {context['doctype']} {context['docname']}."
		if context.get("docname")
		else ""
	)
	return {
		"type": "session.update",
		"session": {
			"type": "realtime",
			"output_modalities": ["audio"],
			"instructions": INSTRUCTIONS + screen,
			"audio": {
				"input": {
					"format": {"type": "audio/pcm", "rate": REALTIME_RATE},
					"transcription": {"model": "whisper-1"},
					"turn_detection": {"type": "server_vad"},
				},
				"output": {"format": {"type": "audio/pcm", "rate": REALTIME_RATE}, "voice": "alloy"},
			},
			"tools": tools,
			"tool_choice": "auto",
		},
	}
