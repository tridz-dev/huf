"""Standalone ASGI sidecar that bridges a browser to a realtime voice provider.

Why this is a separate process
------------------------------
HUF's Frappe backend is served by gunicorn (WSGI). WSGI cannot hold a
long-lived duplex WebSocket, which is exactly what OpenAI-style Realtime APIs
require. So the duplex leg lives here, in a small standalone ASGI process
(uvicorn + FastAPI) that is started separately from the bench web workers and
speaks to the same site database/Redis via a normal frappe context.

Install with the optional dependency group::

    pip install -e ".[realtime]"

Run with::

    FRAPPE_SITE=<site> REALTIME_SIDECAR_PORT=8091 \\
        python -m huf.ai.voice.sidecar.app

It binds 127.0.0.1 (override with ``REALTIME_SIDECAR_HOST``) and must be reached
through the site's reverse proxy. Each connection must send an Origin whose host is
the site, its ``host_name`` or one listed in ``REALTIME_SIDECAR_ALLOWED_ORIGINS``
(comma separated), plus the single-use token issued by ``start_session``, carried in
``Sec-WebSocket-Protocol: huf-voice, <token>`` (or, for older clients, ``?token=``).

``FRAPPE_SITE`` is required - it names the Frappe site whose database, Redis
cache and encryption key this sidecar uses. It must be the same site the
browser minted its voice session against, because the session lookup below
goes through ``frappe.cache()``, which namespaces keys per site.

The session handoff contract
----------------------------
The sidecar never accepts provider credentials, model ids or agent names from
the browser. All the browser supplies is an opaque ``session_id`` in the URL.
Everything else is read from a Redis stash written server-side by
``huf.ai.voice.engines.litellm_realtime.LitellmRealtimeEngine.start_session``.

That stash IS the contract between the engine and this sidecar:

- Key: ``huf:voice:realtime:session:{session_id}``, written and read via
  ``frappe.cache().set_value`` / ``get_value`` (both run the key through
  Frappe's ``make_key``, so the site prefix is applied consistently on both
  sides - do not mix these with raw redis-py calls, see the caveat documented
  in ``huf/ai/client_side_tool.py``).
- Value: a dict shaped::

      {
          "agent": <Agent docname>,
          "model": <AI Model docname>,
          "api_key_provider": <AI Provider docname>,
          "conversation_id": <Agent Conversation docname or None>,
          "user": <Frappe user authenticated at start_session, None if anonymous>,
      }

  ``conversation_id`` is optional: when present the sidecar joins that
  existing Agent Conversation for transcript persistence, otherwise it
  starts a fresh one at connect time.

- TTL: short (the engine uses 300s). An expired or missing stash means the
  session was never minted, already ended, or timed out - the WebSocket is
  closed with code ``4404``.

Providers
---------
Only OpenAI's Realtime API is implemented today. A second provider (e.g.
Gemini Live) should be added as a sibling ``_connect_*`` handler selected off
the resolved AI Provider, not by branching inside the proxy pump.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
from urllib.parse import urlsplit

import aiohttp
import frappe
from fastapi import FastAPI, WebSocket
from fastapi.websockets import WebSocketDisconnect

from huf.ai.deskai import voice_actions
from huf.ai.voice.history import resolve_writer
from huf.ai.voice.persistence import get_or_create_voice_conversation, record_voice_turn
from huf.ai.voice.turn_order import TurnOrderer

app = FastAPI(title="HUF Realtime Voice Sidecar")

SESSION_CACHE_KEY_PREFIX = "huf:voice:realtime:session:"
TOKEN_CACHE_KEY_PREFIX = "huf:voice:realtime:token:"  # noqa: S105
SUBPROTOCOL = "huf-voice"

OPENAI_REALTIME_URL = "wss://api.openai.com/v1/realtime"

# OpenAI's GA Realtime API only speaks 24 kHz PCM16 on the wire. The browser
# leg sends raw PCM16 binary frames (see useVoiceCall.ts); this sidecar wraps
# them into the JSON ``input_audio_buffer.append`` events the provider expects.
REALTIME_PCM_RATE = 24000
INPUT_TRANSCRIPTION_MODEL = "gpt-4o-mini-transcribe"

# Close codes used towards the browser leg.
CLOSE_MISCONFIGURED = 4500  # sidecar itself is not configured (no FRAPPE_SITE)
CLOSE_SESSION_NOT_FOUND = 4404  # unknown/expired session_id
CLOSE_FORBIDDEN = 4403  # voice session belongs to another user
CLOSE_UNAUTHORIZED = 4401  # missing/invalid/used connection token or disallowed Origin
CLOSE_UPSTREAM_FAILED = 4502  # could not reach or authenticate with the provider


def _site() -> str:
	"""Return the Frappe site this sidecar is bound to.

	Raises ``KeyError`` if ``FRAPPE_SITE`` is unset - the caller turns that
	into an explicit close code rather than letting the connection hang.
	"""
	return os.environ["FRAPPE_SITE"]


def _allowed_hosts() -> set[str]:
	"""Hostnames a browser may open the voice socket from: the site, its host_name, and env extras."""
	hosts = {_site().lower()}
	host_name = frappe.conf.get("host_name") or ""
	if host_name:
		hosts.add(urlsplit(host_name if "//" in host_name else f"//{host_name}").hostname or "")
	for extra in os.environ.get("REALTIME_SIDECAR_ALLOWED_ORIGINS", "").split(","):
		extra = extra.strip()
		if extra:
			hosts.add(urlsplit(extra if "//" in extra else f"//{extra}").hostname or "")
	hosts.discard("")
	return {h.lower() for h in hosts}


def _origin_allowed(origin: str | None) -> bool:
	"""A browser always sends Origin on a WebSocket; a missing or foreign one is refused."""
	if not origin:
		return False
	return (urlsplit(origin).hostname or "").lower() in _allowed_hosts()


def _consume_token(token: str | None, session_id: str, session: dict) -> bool:
	"""Spend the one-time connection token and require it to match this session and its user.

	Spending is atomic: the redis ``DEL`` return value decides the single winner, so two
	connections racing with the same token cannot both pass.
	"""
	if not token or len(token) < 32:
		return False
	cache = frappe.cache()
	key = f"{TOKEN_CACHE_KEY_PREFIX}{token}"
	record = cache.get_value(key)
	if not isinstance(record, dict):
		return False
	if cache.delete(cache.make_key(key)) != 1:  # single use: only the connection that deleted it wins
		return False
	frappe.local.cache.pop(cache.make_key(key), None)
	return record.get("session_id") == session_id and record.get("user") == session.get("user")


def _connection_token(websocket) -> str | None:
	"""Token from ``Sec-WebSocket-Protocol: huf-voice, <token>`` (kept out of URLs and access logs),
	falling back to the legacy ``?token=`` query for clients that cannot send a subprotocol yet."""
	offered = [p.strip() for p in websocket.headers.get("sec-websocket-protocol", "").split(",") if p.strip()]
	if SUBPROTOCOL in offered:
		rest = [p for p in offered if p != SUBPROTOCOL]
		return rest[0] if rest else None
	return websocket.query_params.get("token")


def _load_session(session_id: str) -> dict | None:
	"""Read the session stash written by the engine's ``start_session``.

	Runs inside an established frappe context (see ``_realtime_bridge``).
	"""
	return frappe.cache().get_value(f"{SESSION_CACHE_KEY_PREFIX}{session_id}")


def _resolve_provider_credentials(session: dict) -> tuple[str | None, str | None]:
	"""Return ``(api_key, model_id)`` for a stashed session.

	The API key is read from the linked ``AI Provider`` with
	``get_password("api_key")`` - the same accessor used by
	``huf.ai.voice.engines.elevenlabs.ElevenLabsConvaiEngine._get_api_key`` and
	``huf.ai.providers.elevenlabs_convai_api._get_settings``. It is never
	logged and never sent to the browser.

	``session["model"]`` is an ``AI Model`` docname; the wire-level model id
	lives in its ``model_name`` field. Any LiteLLM-style ``provider/`` prefix
	is stripped, since the OpenAI Realtime endpoint wants the bare model id.
	"""
	provider_name = session.get("api_key_provider")
	model_docname = session.get("model")
	if not provider_name or not model_docname:
		return None, None

	api_key = frappe.get_doc("AI Provider", provider_name).get_password("api_key")

	model_id = frappe.db.get_value("AI Model", model_docname, "model_name") or model_docname
	if "/" in model_id:
		model_id = model_id.split("/", 1)[1]

	return api_key, model_id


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

		for tool in create_agent_tools(agent):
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


async def _pump_provider_to_browser(
	browser: WebSocket,
	provider: aiohttp.ClientWebSocketResponse,
	*,
	agent_name: str | None = None,
	cm=None,
	conversation=None,
	session_id: str | None = None,
	json_audio: bool = False,
	tool_map: dict | None = None,
	tool_context: dict | None = None,
) -> None:
	"""Forward every provider frame back to the browser.

	Frames are relayed verbatim first. Then, best-effort: completed turns are
	persisted in spoken order (``TurnOrderer``), and model function calls
	(``response.function_call_arguments.done``) are executed as background
	tasks so a slow tool never stalls the audio relay. Unrecognized events are
	a non-event, so no event type can crash this pump.
	"""
	orderer = TurnOrderer()
	tasks: set[asyncio.Task] = set()
	try:
		async for frame in provider:
			if frame.type == aiohttp.WSMsgType.TEXT:
				pcm = None if json_audio else _audio_delta_pcm(frame.data)
				if pcm is not None:
					# Legacy clients (the Desk voice panel) play binary PCM16 frames at 24 kHz.
					await browser.send_bytes(pcm)
				else:
					# JSON audio deltas pass through for clients that need the item id (barge-in truncate).
					await browser.send_text(frame.data)
				if cm and conversation and agent_name:
					turns = orderer.feed(frame.data)
					if turns:
						# Off the event loop: the DB write + commit must not hold up the audio relay.
						await asyncio.to_thread(_persist_turns, turns, cm, conversation, agent_name)
				call = _function_call_event(frame.data)
				if call and tool_map and call.get("name") in tool_map:
					task = asyncio.create_task(run_tool_call(provider, call, tool_map, tool_context))
					tasks.add(task)
					task.add_done_callback(tasks.discard)
				elif session_id:
					# Everything else (state frames, DeskAI function calls) goes through the DeskAI relay:
					# calls become proposals only and are never executed here.
					extra = voice_actions.relay_frame(session_id, frame.data)
					for text in extra["to_browser"]:
						await browser.send_text(text)
					for text in extra["to_provider"]:
						await provider.send_str(text)
			elif frame.type == aiohttp.WSMsgType.BINARY:
				await browser.send_bytes(frame.data)
			elif frame.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
				return
	finally:
		for task in tasks:
			task.cancel()
		if cm and conversation and agent_name:
			_persist_turns(orderer.flush(), cm, conversation, agent_name)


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


@app.websocket("/voice/realtime/{session_id}")
async def realtime_bridge(websocket: WebSocket, session_id: str) -> None:
	"""Bridge one browser WebSocket to one provider realtime WebSocket.

	Lifecycle: accept -> establish frappe context -> resolve the session stash,
	the Agent Conversation to persist into, and credentials -> dial the
	provider -> pump both directions until either side closes -> tear the
	frappe context down.
	"""
	offered = websocket.headers.get("sec-websocket-protocol", "")
	await websocket.accept(
		subprotocol=SUBPROTOCOL if SUBPROTOCOL in [p.strip() for p in offered.split(",")] else None
	)

	try:
		site = _site()
	except KeyError:
		await websocket.close(code=CLOSE_MISCONFIGURED, reason="FRAPPE_SITE is not set")
		return

	# Establish a frappe context on this (non-request) thread, same pattern as
	# the code-execution broker thread in huf/ai/tools/code_execution.py.
	# These frappe.* calls are synchronous and block the event loop briefly;
	# they only run once per connection, at connect time, before any audio
	# flows - the steady-state proxy below touches frappe not at all.
	#
	# frappe.init() and frappe.connect() are INSIDE the try: if connect()
	# raises (DB unreachable, bad site), frappe.init() has already set up
	# thread-local state that must still be torn down via frappe.destroy(),
	# or every failed connection attempt leaks a thread-local context.
	opened = False
	try:
		frappe.init(site=site)
		frappe.connect()
		if not _origin_allowed(websocket.headers.get("origin")):
			await websocket.close(code=CLOSE_UNAUTHORIZED, reason="Origin not allowed")
			return
		session = _load_session(session_id)
		if not session:
			await websocket.close(code=CLOSE_SESSION_NOT_FOUND, reason="Unknown or expired voice session")
			return
		if not _consume_token(_connection_token(websocket), session_id, session):
			await websocket.close(code=CLOSE_UNAUTHORIZED, reason="Invalid or used voice connection token")
			return

		agent_name = session.get("agent")
		conversation_id = session.get("conversation_id")
		cm, conversation = None, None
		if agent_name:
			try:
				# Save as the user recorded server-side at start_session (re-checked
				# here); anonymous embed calls are saved as Administrator.
				writer = resolve_writer(frappe.get_doc("Agent", agent_name), session.get("user"))
				if writer:
					frappe.set_user(writer)
					cm, conversation = get_or_create_voice_conversation(agent_name, conversation_id)
			except Exception:
				# Persistence is best-effort: a broken/inaccessible conversation_id
				# must never block the call itself from connecting.
				cm, conversation = None, None

		try:
			voice_actions.open_session(session_id, user=session.get("user"), agent=agent_name)
			frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit  (sidecar has no request to auto-commit)
			opened = True
		except frappe.PermissionError:
			await websocket.close(code=CLOSE_FORBIDDEN, reason="Voice session belongs to another user")
			return
		except voice_actions.ContractError:
			await websocket.close(code=CLOSE_SESSION_NOT_FOUND, reason="Voice session is not available")
			return

		api_key, model_id = _resolve_provider_credentials(session)
		if not api_key or not model_id:
			await websocket.close(
				code=CLOSE_UPSTREAM_FAILED, reason="Voice session is missing provider credentials"
			)
			return

		agent_config = load_agent_realtime_config(agent_name)
		await _proxy_openai_realtime(
			websocket,
			api_key=api_key,
			model_id=model_id,
			agent_name=agent_name,
			cm=cm,
			conversation=conversation,
			session_id=session_id,
			agent_config=agent_config,
			json_audio=websocket.query_params.get("frames") == "json",
		)
	finally:
		if opened:
			with contextlib.suppress(Exception):
				voice_actions.end_call(session_id)
		frappe.destroy()


async def _proxy_openai_realtime(
	websocket: WebSocket,
	*,
	api_key: str,
	model_id: str,
	agent_name: str | None = None,
	cm=None,
	conversation=None,
	session_id: str | None = None,
	agent_config: dict | None = None,
	json_audio: bool = False,
) -> None:
	"""Dial OpenAI's Realtime API and pump frames both ways until either closes.

	``aiohttp`` is used for the upstream leg because it is already a declared
	huf dependency; no extra websocket client library is introduced.
	"""
	# No ``OpenAI-Beta: realtime=v1`` header: the beta protocol is retired and
	# OpenAI closes such sessions with ``beta_api_shape_disabled``.
	headers = {"Authorization": f"Bearer {api_key}"}

	try:
		async with aiohttp.ClientSession() as http:
			async with http.ws_connect(
				f"{OPENAI_REALTIME_URL}?model={model_id}",
				headers=headers,
				heartbeat=30,
			) as provider:
				agent_config = agent_config or {}
				desk = voice_actions.realtime_session_config(session_id)["session"] if session_id else {}
				desk_tools = desk.get("tools") or []
				desk_names = {tool.get("name") for tool in desk_tools}
				agent_tools = [t for t in (agent_config.get("tools") or []) if t.get("name") not in desk_names]
				tool_map = agent_config.get("tool_map")
				if tool_map and len(agent_tools) != len(agent_config.get("tools") or []):
					# A name clash would let the agent tool run instead of the on-screen proposal: DeskAI wins.
					agent_config["tool_map"] = {k: v for k, v in tool_map.items() if k not in desk_names}
				update = build_session_update(
					# Agent instructions first; the DeskAI prompt (proposal-only actions) is always appended.
					instructions="\n\n".join(filter(None, [agent_config.get("instructions"), desk.get("instructions")])) or None,
					voice=agent_config.get("voice"),
					# Agent tools run in the sidecar; DeskAI action tools only ever become on-screen proposals.
					tools=[*agent_tools, *desk_tools],
				)
				await provider.send_str(json.dumps(update))
				pumps = [
					asyncio.create_task(_pump_browser_to_provider(websocket, provider)),
					asyncio.create_task(
						_pump_provider_to_browser(
							websocket,
							provider,
							agent_name=agent_name,
							cm=cm,
							conversation=conversation,
							session_id=session_id,
							json_audio=json_audio,
							tool_map=agent_config.get("tool_map"),
							tool_context={"conversation_id": getattr(conversation, "name", None)},
						)
					),
				]
				try:
					# Either direction finishing means the call is over; cancel
					# the other pump rather than leaving it parked on a read.
					await asyncio.wait(pumps, return_when=asyncio.FIRST_COMPLETED)
				finally:
					for pump in pumps:
						pump.cancel()
					await asyncio.gather(*pumps, return_exceptions=True)
	except WebSocketDisconnect:
		return
	except aiohttp.ClientError as e:
		# Upstream refused/dropped us (bad key, bad model, network). Report it
		# on the browser leg instead of dying silently.
		await _safe_close(
			websocket, CLOSE_UPSTREAM_FAILED, f"Realtime provider unavailable: {type(e).__name__}"
		)
		return

	await _safe_close(websocket, 1000, "Session ended")


async def _safe_close(websocket: WebSocket, code: int, reason: str) -> None:
	"""Close the browser leg, tolerating a browser that already went away."""
	try:
		await websocket.close(code=code, reason=reason)
	except (RuntimeError, WebSocketDisconnect):
		# RuntimeError: already closed. WebSocketDisconnect: the browser left
		# first (hang-up), which is the normal way a call ends.
		pass


def _persist_turns(turns: list[tuple[str, str]], cm, conversation, agent_name: str) -> None:
	"""Best-effort: persist completed spoken turns, in the order given.

	Never raises - a persistence error here must never affect the live audio
	relay, which has already happened by the time this runs.
	"""
	turns = [(role, text) for role, text in turns if (text or "").strip()]
	if not turns:
		return
	try:
		for role, text in turns:
			record_voice_turn(cm, conversation, agent_name, role=role, content=text)
		# This process has no request lifecycle, so nothing commits for us:
		# without this the turns are rolled back by frappe.destroy() at hang-up.
		frappe.db.commit()
	except Exception:
		try:
			frappe.db.rollback()
		except Exception:
			pass


if __name__ == "__main__":
	import uvicorn

	# Loopback by default: expose it only through the site's reverse proxy.
	host = os.environ.get("REALTIME_SIDECAR_HOST", "127.0.0.1")
	port = int(os.environ.get("REALTIME_SIDECAR_PORT", 8091))
	if host in ("127.0.0.1", "localhost", "::1"):
		print(
			f"huf voice sidecar: binding loopback {host}:{port}; expose it only through the site's "
			"reverse proxy (WebSocket upgrade for /voice/realtime/). Set REALTIME_SIDECAR_HOST to change.",
			flush=True,
		)
	else:
		print(
			f"huf voice sidecar: WARNING binding non-loopback {host}:{port}; put it behind the proxy "
			"and a firewall, never directly on the internet.",
			flush=True,
		)
	uvicorn.run(app, host=host, port=port)
