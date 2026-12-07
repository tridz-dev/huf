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

app = FastAPI(title="HUF Realtime Voice Sidecar")

SESSION_CACHE_KEY_PREFIX = "huf:voice:realtime:session:"
TOKEN_CACHE_KEY_PREFIX = "huf:voice:realtime:token:"  # noqa: S105
SUBPROTOCOL = "huf-voice"

OPENAI_REALTIME_URL = "wss://api.openai.com/v1/realtime"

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


async def _pump_browser_to_provider(browser: WebSocket, provider: aiohttp.ClientWebSocketResponse) -> None:
	"""Forward every frame the browser sends straight through to the provider.

	Frames are relayed verbatim - the sidecar deliberately does not parse or
	rewrite the realtime event protocol on this leg.
	"""
	while True:
		message = await browser.receive()
		if message["type"] == "websocket.disconnect":
			return
		if message.get("text") is not None:
			await provider.send_str(message["text"])
		elif message.get("bytes") is not None:
			# Browsers send raw PCM16; the OpenAI Realtime API only accepts JSON events with
			# base64 audio, so a binary frame is wrapped rather than forwarded as binary.
			audio = base64.b64encode(message["bytes"]).decode("ascii")
			await provider.send_str(json.dumps({"type": "input_audio_buffer.append", "audio": audio}))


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
) -> None:
	"""Forward every provider frame back to the browser.

	Tool-call events (``response.function_call_arguments.done`` and friends)
	pass through untouched along with everything else: bridging them to the
	existing Redis handoff in ``huf/ai/client_side_tool.py`` is a follow-up and
	is explicitly not attempted here. Unrecognized event types are therefore a
	non-event for the sidecar - it never inspects the payload, so no event type
	can crash this pump.
	"""
	async for frame in provider:
		if frame.type == aiohttp.WSMsgType.TEXT:
			pcm = _audio_delta_pcm(frame.data)
			if pcm is not None:
				# Output audio is PCM16 at 24 kHz; the browser plays binary frames.
				await browser.send_bytes(pcm)
			else:
				await browser.send_text(frame.data)
			if cm and conversation and agent_name:
				_try_persist_agent_turn(frame.data, cm, conversation, agent_name)
			if session_id:
				# Function calls become DeskAI proposals only; never executed here.
				extra = voice_actions.relay_frame(session_id, frame.data)
				for text in extra["to_browser"]:
					await browser.send_text(text)
				for text in extra["to_provider"]:
					await provider.send_str(text)
		elif frame.type == aiohttp.WSMsgType.BINARY:
			await browser.send_bytes(frame.data)
		elif frame.type in (
			aiohttp.WSMsgType.CLOSE,
			aiohttp.WSMsgType.CLOSING,
			aiohttp.WSMsgType.CLOSED,
			aiohttp.WSMsgType.ERROR,
		):
			return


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

		await _proxy_openai_realtime(
			websocket,
			api_key=api_key,
			model_id=model_id,
			agent_name=agent_name,
			cm=cm,
			conversation=conversation,
			session_id=session_id,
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
) -> None:
	"""Dial OpenAI's Realtime API and pump frames both ways until either closes.

	``aiohttp`` is used for the upstream leg because it is already a declared
	huf dependency; no extra websocket client library is introduced.
	"""
	headers = {
		# GA Realtime API: the "OpenAI-Beta: realtime=v1" header is rejected (beta_api_shape_disabled).
		"Authorization": f"Bearer {api_key}",
	}

	try:
		async with aiohttp.ClientSession() as http:
			async with http.ws_connect(
				f"{OPENAI_REALTIME_URL}?model={model_id}",
				headers=headers,
				heartbeat=30,
			) as provider:
				if session_id:
					# Declare audio formats, transcription, VAD and the DeskAI proposal tools.
					await provider.send_str(json.dumps(voice_actions.realtime_session_config(session_id)))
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
		pass


def _try_persist_agent_turn(raw_frame: str, cm, conversation, agent_name: str) -> None:
	"""Best-effort: persist an agent-spoken turn if this frame is a completed transcript event.

	Never raises - a parse failure or persistence error here must never affect
	the live audio relay, which has already happened by the time this runs
	(see the call site in _pump_provider_to_browser).
	"""
	import json as _json

	try:
		event = _json.loads(raw_frame)
		if event.get("type") in ("response.audio_transcript.done", "response.output_audio_transcript.done"):
			record_voice_turn(cm, conversation, agent_name, role="agent", content=event.get("transcript", ""))
	except Exception:
		pass


if __name__ == "__main__":
	import uvicorn

	# Loopback by default: expose it only through the site's reverse proxy.
	host = os.environ.get("REALTIME_SIDECAR_HOST", "127.0.0.1")
	port = int(os.environ.get("REALTIME_SIDECAR_PORT", 8091))
	if host in ("127.0.0.1", "localhost", "::1"):
		print(  # noqa: T201 - startup notice for operators
			f"huf voice sidecar: binding loopback {host}:{port}; expose it only through the site's "
			"reverse proxy (WebSocket upgrade for /voice/realtime/). Set REALTIME_SIDECAR_HOST to change.",
			flush=True,
		)
	else:
		print(  # noqa: T201
			f"huf voice sidecar: WARNING binding non-loopback {host}:{port}; put it behind the proxy "
			"and a firewall, never directly on the internet.",
			flush=True,
		)
	uvicorn.run(app, host=host, port=port)
