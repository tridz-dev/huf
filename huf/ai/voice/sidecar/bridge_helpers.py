"""Provider-facing helpers for the realtime voice sidecar: session config, tool calls, frame codecs."""

from __future__ import annotations

import base64
import json

import aiohttp
import frappe
from fastapi import WebSocket
from fastapi.websockets import WebSocketDisconnect

# OpenAI's GA Realtime API only speaks 24 kHz PCM16 on the wire. The browser
# leg sends raw PCM16 binary frames (see useVoiceCall.ts); this sidecar wraps
# them into the JSON ``input_audio_buffer.append`` events the provider expects.
REALTIME_PCM_RATE = 24000
INPUT_TRANSCRIPTION_MODEL = "gpt-4o-mini-transcribe"


# Voices the GA Realtime API accepts. Agent.tts_voice may name a voice from
# another provider's TTS catalogue (e.g. a Gemini voice); sending that would
# make the provider reject the whole session.update, so only these pass.
REALTIME_VOICES = frozenset(
	{"alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse", "marin", "cedar"}
)


def build_session_update(
	instructions: str | None = None,
	voice: str | None = None,
	tools: list[dict] | None = None,
) -> dict:
	"""GA ``session.update`` sent once on connect.

	Pins the audio format to 24 kHz PCM16 in both directions, turns on server
	VAD (barge-in: the provider cancels its answer when the caller speaks, see
	``interrupt_response``) and enables input transcription so the user's side
	of the call can be shown and persisted. The agent's ``instructions``, a
	supported ``voice`` and its function ``tools`` are included when given.
	"""
	pcm = {"type": "audio/pcm", "rate": REALTIME_PCM_RATE}
	session: dict = {
		"type": "realtime",
		"audio": {
			"input": {
				"format": pcm,
				"transcription": {"model": INPUT_TRANSCRIPTION_MODEL},
				"turn_detection": {"type": "server_vad", "interrupt_response": True},
			},
			"output": {"format": pcm},
		},
	}
	if instructions and instructions.strip():
		session["instructions"] = instructions
	if voice and voice.lower() in REALTIME_VOICES:
		session["audio"]["output"]["voice"] = voice.lower()
	if tools:
		session["tools"] = tools
		session["tool_choice"] = "auto"
	return {"type": "session.update", "session": session}


def load_agent_realtime_config(agent_name: str | None) -> dict:
	"""Instructions, voice and function tools to configure the realtime session with.

	Best-effort: a broken agent or tool must not stop the call from
	connecting, it just falls back to the provider defaults. Tools are built
	with the same factory chat runs use (permission checks, confirmation
	gates, extra args) and are executed through ``on_invoke_tool`` when the
	model calls them. Client Side Tools are skipped: they wait on a browser
	tool-result round trip this audio socket does not carry.
	"""
	config: dict = {"instructions": None, "voice": None, "tools": [], "tool_map": {}}
	if not agent_name:
		return config
	try:
		agent = frappe.get_doc("Agent", agent_name)
	except Exception:
		return config
	config["instructions"] = agent.get("instructions")
	config["voice"] = agent.get("tts_voice")
	try:
		from huf.ai.sdk_tools import create_agent_tools

		for tool in create_agent_tools(agent, load_all_tools=True):
			if getattr(tool, "name", None) and getattr(tool, "on_invoke_tool", None):
				if frappe.db.get_value("Agent Tool Function", {"tool_name": tool.name}, "types") == "Client Side Tool":
					continue
				config["tool_map"][tool.name] = tool
				config["tools"].append(
					{
						"type": "function",
						"name": tool.name,
						"description": tool.description or "",
						"parameters": tool.params_json_schema or {"type": "object", "properties": {}},
					}
				)
	except Exception:
		config["tools"], config["tool_map"] = [], {}
	return config


async def run_tool_call(provider, event: dict, tool_map: dict, context: dict | None = None) -> None:
	"""Execute one model function call and hand the result back to the model.

	Sends ``conversation.item.create`` (``function_call_output``) followed by
	``response.create`` so the model speaks the outcome. Errors become the
	tool output instead of killing the call.
	"""
	from huf.ai.providers.litellm import _execute_tool_call

	call_id = event.get("call_id")
	name = event.get("name")
	tool = tool_map.get(name)
	if tool is None:
		output = json.dumps({"error": f"Unknown tool {name}"})
	else:
		try:
			result = await _execute_tool_call(tool, event.get("arguments") or "{}", context=context or {}, tool_call_id=call_id)
			output = result if isinstance(result, str) else json.dumps(result, default=str)
		except Exception as e:
			output = json.dumps({"error": f"Tool {name} failed: {type(e).__name__}: {e}"})
	await provider.send_str(
		json.dumps(
			{
				"type": "conversation.item.create",
				"item": {"type": "function_call_output", "call_id": call_id, "output": output},
			}
		)
	)
	await provider.send_str(json.dumps({"type": "response.create"}))


def audio_append_event(pcm16: bytes) -> str:
	"""Wrap one raw PCM16 chunk from the browser into an ``input_audio_buffer.append`` event."""
	return json.dumps({"type": "input_audio_buffer.append", "audio": base64.b64encode(pcm16).decode("ascii")})


async def _pump_browser_to_provider(browser: WebSocket, provider: aiohttp.ClientWebSocketResponse) -> None:
	"""Forward every frame the browser sends to the provider.

	Text frames (JSON realtime events) are relayed verbatim. Binary frames are
	raw PCM16 microphone audio and are wrapped into ``input_audio_buffer.append``
	events: the provider rejects raw binary frames.
	"""
	while True:
		message = await browser.receive()
		if message["type"] == "websocket.disconnect":
			return
		if message.get("text") is not None:
			await provider.send_str(message["text"])
		elif message.get("bytes") is not None:
			await provider.send_str(audio_append_event(message["bytes"]))


AUDIO_DELTA_EVENTS = frozenset({"response.audio.delta", "response.output_audio.delta"})


def _audio_delta_pcm(raw: str) -> bytes | None:
	"""Decode the PCM16 payload of an audio delta event, or ``None`` for any other frame."""
	if "audio.delta" not in raw:
		return None
	try:
		event = json.loads(raw)
		if event.get("type") in AUDIO_DELTA_EVENTS and isinstance(event.get("delta"), str):
			return base64.b64decode(event["delta"])
	except (ValueError, TypeError):
		pass
	return None


def _function_call_event(raw_frame: str) -> dict | None:
	if "function_call_arguments.done" not in raw_frame:
		return None
	try:
		event = json.loads(raw_frame)
	except (TypeError, ValueError):
		return None
	if isinstance(event, dict) and event.get("type") == "response.function_call_arguments.done":
		return event
	return None


async def _safe_close(websocket: WebSocket, code: int, reason: str) -> None:
	"""Close the browser leg, tolerating a browser that already went away."""
	try:
		await websocket.close(code=code, reason=reason)
	except (RuntimeError, WebSocketDisconnect):
		# RuntimeError: already closed. WebSocketDisconnect: the browser left
		# first (hang-up), which is the normal way a call ends.
		pass
