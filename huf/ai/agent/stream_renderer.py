"""SSE Page Renderer for Agent Streaming.

This module provides Server-Sent Events (SSE) streaming for Huf agents.
Allows real-time streaming of agent responses without modifying existing DocTypes.
"""

import asyncio
import json
from typing import Generator
import urllib.parse

import frappe
from frappe.website.page_renderers.base_renderer import BaseRenderer
from werkzeug.wrappers import Response

from huf.ai.agent.integration import (
	_client_safe_error,
	_has_queued_runs,
	_resolve_effective_model,
	run_agent_stream,
)

# Idle seconds after which the stream emits an SSE comment (keeps proxies from cutting it).
SSE_KEEPALIVE_S = 15
# Data heartbeat (not an SSE comment) so clients that only count `data:` chunks as activity stay alive.
HEARTBEAT_SSE = 'data: {"type": "heartbeat"}\n\n'
# Before run_started has been yielded, use a plain SSE comment so clients never see an early unknown type.
PRESTART_KEEPALIVE_SSE = ': keep-alive\n\n'


class AgentStreamRenderer(BaseRenderer):
	"""Page renderer that handles SSE streaming for agents.

	Routes:
	- `/huf/stream/<agent_name>` - SSE endpoint that streams agent responses
	- `/huf/stream` - HTML page with EventSource client for testing
	"""

	def can_render(self) -> bool:
		"""Determine if this renderer should handle the current path."""
		return self.path == "huf/stream" or self.path.startswith("huf/stream/") or self.path == "huf/stream/ping"

	def render(self):
		"""Render either HTML page or SSE stream based on path."""
		# Handle ping endpoint first
		if self.path == "huf/stream/ping":
			return self._render_ping()

		# Check if agent_name is in form_dict (from rule /huf/stream/<path:agent_name>)
		agent_name = frappe.form_dict.get("agent_name")

		# Fallback: Extract from path
		if not agent_name and self.path.startswith("huf/stream/"):
			parts = self.path.split("/")
			if len(parts) >= 3:
				agent_name = parts[2]
				# Don't treat "ping" as agent name
				if agent_name == "ping":
					return self._render_ping()

		if agent_name:
			try:
				agent_name = urllib.parse.unquote(agent_name)
			except (ValueError, TypeError):
				pass
			return self._render_agent_stream(agent_name)
			
		elif self.path == "huf/stream":
			return self._render_html_page()
		else:
			return self._render_error("Invalid path format. Expected: /huf/stream/<agent_name>")

	def _sse_error_response(self, error_message: str):
		"""Return a single-event SSE error response (same chunk shape the stream uses for errors)."""
		def error_generator() -> Generator[str, None, None]:
			error_data = {"type": "error", "error": error_message, "message_saved": False}
			yield f"data: {json.dumps(error_data)}\n\n"

		return Response(
			error_generator(),
			mimetype="text/event-stream",
			headers={
				"Cache-Control": "no-cache",
				"Connection": "keep-alive",
				"X-Accel-Buffering": "no",
			},
		)

	def _render_agent_stream(self, agent_name: str):
		"""Generate SSE stream for agent response."""
		# Parse the JSON body once (if present) and merge it with form_dict so
		# overrides from the POST body are picked up reliably.
		body = {}
		if frappe.request.method == "POST":
			try:
				body = frappe.request.get_json(force=True) or {}
			except (json.JSONDecodeError, TypeError, ValueError):
				pass

		def _get_param(key: str, default=None):
			return frappe.form_dict.get(key) or body.get(key) or default

		# Agent lookup and permission check happen first, before any other
		# validation, and use a single uniform error message regardless of
		# whether the agent does not exist or the caller lacks permission —
		# this avoids leaking agent names or existence to unauthorized callers
		# (SSE enumeration oracle).
		try:
			agent_doc = frappe.get_doc("Agent", agent_name)
			if not frappe.has_permission("Agent", ptype="read", doc=agent_doc):
				return self._sse_error_response("Agent not found")
		except frappe.DoesNotExistError:
			return self._sse_error_response("Agent not found")
		except frappe.PermissionError:
			return self._sse_error_response("Agent not found")
		except Exception:
			frappe.log_error(frappe.get_traceback(), "Agent Stream Renderer Error")
			return self._sse_error_response("Agent not found")

		# Get prompt from query parameters or request body
		prompt = _get_param("prompt") or _get_param("message", "")
		from huf.ai.agent import regenerate as regenerate_turns

		regenerate = regenerate_turns.is_truthy(_get_param("regenerate", False))
		regenerate_conversation = _get_param("conversation_id") or _get_param("conversation")
		if regenerate and not (regenerate_conversation and not _get_param("create_new")):
			return self._sse_error_response("Regenerate needs an existing conversation")
		if regenerate:
			prompt = prompt or "(regenerate)"  # replaced by the stored user message below

		# Optional Overrides
		provider = _get_param("provider")
		model = _get_param("model") or _get_param("model_override")
		prompt_template = _get_param("prompt_template")
		prompt_version = _get_param("prompt_version")
		prompt_cache_options = _get_param("prompt_cache_options")

		if not prompt:
			def error_generator() -> Generator[str, None, None]:
				error_data = {"type": "error", "error": "Prompt parameter required", "message_saved": False}
				yield f"data: {json.dumps(error_data)}\n\n"

			return Response(
				error_generator(),
				mimetype="text/event-stream",
				headers={
					"Cache-Control": "no-cache",
					"Connection": "keep-alive",
					"X-Accel-Buffering": "no",
				},
			)

		# B-15: same rule as the REST endpoints. A model equal to the agent's
		# (or the one inherited by the conversation) is not an override.
		if frappe.session.user == "Guest":
			provider = None
			model = None
		else:
			from huf.ai.agent.integration import is_model_override_allowed

			_cid = None if _get_param("create_new") else (_get_param("conversation_id") or _get_param("conversation"))
			_inherited = bool(
				model
				and _cid
				and frappe.db.get_value("Agent Conversation", _cid, ["model", "owner"], as_dict=True)
				== {"model": model, "owner": frappe.session.user}
			)
			if not _inherited and not is_model_override_allowed(
				agent_doc, provider, model, user=frappe.session.user
			):
				return self._sse_error_response("Model override not allowed for this agent")

		if not model:
			model = agent_doc.model
		# If a model override was supplied but no explicit provider, resolve
		# the provider from the override model so the right API key/base URL
		# is used for cross-provider switches.
		if model and model != agent_doc.model:
			try:
				resolved_provider, _, _ = _resolve_effective_model(
					agent_doc, model=model, provider=provider
				)
				provider = resolved_provider
			except Exception:
				pass
		if not provider:
			provider = agent_doc.provider

		# Queue-first policy: streaming is a direct-execution compatibility path,
		# allowed only when the agent opts in via the 'Run Immediately' policy.
		if not getattr(agent_doc, "run_immediately", 0):
			return self._sse_error_response(
				"Streaming requires the agent's 'Run Immediately' policy. "
				"This agent runs queue-first; use the standard chat API instead."
			)

		# Get optional parameters
		channel_id = _get_param("channel_id", "sse_stream")
		external_id = _get_param("external_id") or frappe.session.user

		conversation_id = _get_param("conversation_id") or _get_param("conversation")
		create_new = bool(_get_param("create_new", False))
		skip_user_message = bool(_get_param("skip_user_message", False))
		project = _get_param("project")
		desktop_executor_id = _get_param("desktop_executor_id")
		desktop_lease_secret = _get_param("desktop_lease_secret")
		files = body.get("files")
		# Optional, new conversations only: tools_enabled=0/false starts the chat with
		# tools off. Absent = unchanged (on). Read raw because _get_param drops 0.
		_te = frappe.form_dict.get("tools_enabled")
		if _te is None:
			_te = body.get("tools_enabled")
		# An empty string counts as unset (default on).
		tools_enabled = not (
			create_new and _te is not None and str(_te).strip().lower() in ("0", "false", "no", "off")
		)

		create_new = bool(create_new)
		skip_user_message = bool(skip_user_message)

		# Queue-ordering parity with run_agent_sync's direct path: a direct
		# stream must not jump ahead of queued runs for the same conversation.
		# If no conversation id is available here the stream starts a brand-new
		# conversation, which by definition has no queued runs — skip the check.
		stream_conversation_id = None if create_new else conversation_id
		if stream_conversation_id and _has_queued_runs(stream_conversation_id):
			return self._sse_error_response(
				"This conversation has queued runs pending. "
				"Wait for them to complete before using the direct-execution override."
			)
		
		if regenerate:
			try:
				turn = regenerate_turns.prepare_regenerate(stream_conversation_id)
			except (frappe.ValidationError, frappe.PermissionError, frappe.DoesNotExistError) as e:
				return self._sse_error_response(_client_safe_error(e))
			regenerate_turns.apply_regenerate(turn)
			prompt = turn.prompt
			skip_user_message = True

		# Create async generator wrapper
		def stream_generator() -> Generator[str, None, None]:
			"""Wrapper to convert async generator to sync generator for Werkzeug Response."""
			loop = None
			created_loop = False
			async_gen = None
			pending_chunk = None
			delivered = False  # True once a non-error chunk shows the run was persisted
			try:
				# Try to get existing event loop
				try:
					loop = asyncio.get_event_loop()
					if loop.is_closed():
						loop = None
				except RuntimeError:
					loop = None
					
				if loop is None:
					loop = asyncio.new_event_loop()
					asyncio.set_event_loop(loop)
					created_loop = True
				
				# Create async generator
				async_gen = run_agent_stream(
					agent_name=agent_name,
					prompt=prompt,
					provider=provider,
					model=model,
					channel_id=channel_id,
					external_id=external_id,
					conversation_id=None if create_new else conversation_id,
					create_new=create_new,
					prompt_template=prompt_template,
					prompt_version=prompt_version,
					prompt_cache_options=prompt_cache_options,
					skip_user_message=skip_user_message,
					files=files,
					project=project,
					client_idempotency_key=_get_param("client_idempotency_key"),
					desktop_executor_id=desktop_executor_id,
					desktop_lease_secret=desktop_lease_secret,
					tools_enabled=tools_enabled,
				)
				
				# Convert async generator to sync. While a chunk is pending (e.g. a Huf Desktop
				# tool call waiting for approval, or a long model "thinking" gap) emit a real data
				# heartbeat every SSE_KEEPALIVE_S so a proxy read timeout does not cut the stream and
				# clients' idle watchdogs see activity. Clients skip unknown chunk types.
				async def _next_chunk():
					return await async_gen.__anext__()

				run_started_sent = False
				while True:
					try:
						pending_chunk = loop.create_task(_next_chunk())
						while True:
							done, _pending = loop.run_until_complete(
								asyncio.wait({pending_chunk}, timeout=SSE_KEEPALIVE_S)
							)
							if done:
								break
							yield HEARTBEAT_SSE if run_started_sent else PRESTART_KEEPALIVE_SSE
						chunk = pending_chunk.result()
						if chunk.get("type") == "run_started":
							run_started_sent = True
						if chunk.get("type") != "error":
							delivered = True
						yield f"data: {json.dumps(chunk)}\n\n"
						
						# Check if stream is complete
						if chunk.get("type") in ("complete", "error"):
							break
					except StopAsyncIteration:
						break
					except Exception as e:
						frappe.log_error(frappe.get_traceback(), "Agent Stream Chunk Error")
						error_data = {"type": "error", "error": _client_safe_error(e), "message_saved": delivered}
						yield f"data: {json.dumps(error_data)}\n\n"
						break
			except Exception as e:
				frappe.log_error(frappe.get_traceback(), "Agent Stream Setup Error")
				error_data = {"type": "error", "error": _client_safe_error(e), "message_saved": delivered}
				yield f"data: {json.dumps(error_data)}\n\n"
			finally:
				# Always finalize the async generator (client disconnect = GeneratorExit here, or a break after
				# a terminal chunk): without aclose() its finalizer (run status, tool rows) never runs.
				if loop is not None and async_gen is not None and not loop.is_running():
					try:
						if pending_chunk is not None and not pending_chunk.done():
							pending_chunk.cancel()
							loop.run_until_complete(asyncio.wait({pending_chunk}, timeout=10))
						loop.run_until_complete(asyncio.wait_for(async_gen.aclose(), timeout=30))
					except BaseException as close_err:  # noqa: BLE001
						frappe.logger("huf").warning(f"stream finalize failed: {close_err!r}")
				# Close the loop if we created it AND unset it to prevent leaking closed loops!
				if created_loop and loop:
					try:
						# Clean up pending tasks
						pending = asyncio.all_tasks(loop)
						for task in pending:
							task.cancel()
						if pending:
							loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
						loop.close()
					except (RuntimeError, ValueError, TypeError, AttributeError, KeyError):
						pass
					finally:
						asyncio.set_event_loop(None)
		
		response = Response(
			stream_generator(),
			mimetype="text/event-stream",
			headers={
				"Cache-Control": "no-cache",
				"Connection": "keep-alive",
				"X-Accel-Buffering": "no",
			},
		)
		
		return response

	def _render_ping(self):
		"""Render lightweight ping response for streaming availability check."""
		response_data = {"ok": True, "status": "ok"}
		json_response = json.dumps(response_data)
		headers = {"Content-Type": "application/json; charset=utf-8"}
		return self.build_response(json_response, headers=headers)

	def _render_error(self, error_message: str):
		"""Render error response."""
		error_data = {"error": error_message}
		json_response = json.dumps(error_data, indent=2)
		headers = {"Content-Type": "application/json; charset=utf-8"}
		return self.build_response(json_response, headers=headers, http_status_code=400)

	def _render_html_page(self):
		"""Render HTML page with EventSource client for testing."""
		html_content = """<!DOCTYPE html>
<html lang="en">
<head>
	<meta charset="UTF-8">
	<meta name="viewport" content="width=device-width, initial-scale=1.0">
	<title>Huf Streaming Demo</title>
	<style>
		body {
			font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
			max-width: 900px;
			margin: 0 auto;
			padding: 20px;
			background-color: #f5f5f5;
		}
		.container {
			background: white;
			padding: 2rem;
			border-radius: 8px;
			box-shadow: 0 2px 8px rgba(0,0,0,0.1);
		}
		h1 {
			margin-top: 0;
			color: #333;
		}
		.form-group {
			margin-bottom: 15px;
		}
		label {
			display: block;
			margin-bottom: 5px;
			font-weight: bold;
			color: #555;
		}
		input, textarea {
			width: 100%;
			padding: 10px;
			font-size: 16px;
			border: 1px solid #ddd;
			border-radius: 4px;
			box-sizing: border-box;
		}
		textarea {
			min-height: 100px;
			resize: vertical;
		}
		button {
			background-color: #007bff;
			color: white;
			border: none;
			padding: 10px 20px;
			border-radius: 4px;
			cursor: pointer;
			font-size: 16px;
			margin-right: 10px;
		}
		button:hover {
			background-color: #0056b3;
		}
		button:disabled {
			background-color: #6c757d;
			cursor: not-allowed;
		}
		#response {
			margin-top: 20px;
			padding: 15px;
			border: 1px solid #ddd;
			border-radius: 4px;
			min-height: 200px;
			background-color: #f9f9f9;
			white-space: pre-wrap;
			font-family: 'Courier New', monospace;
			font-size: 14px;
			line-height: 1.6;
		}
		.status {
			padding: 10px;
			margin-bottom: 10px;
			border-radius: 4px;
			font-weight: bold;
		}
		.status.streaming {
			background-color: #d4edda;
			color: #155724;
		}
		.status.error {
			background-color: #f8d7da;
			color: #721c24;
		}
		.status.complete {
			background-color: #d1ecf1;
			color: #0c5460;
		}
	</style>
</head>
<body>
	<div class="container">
		<h1>Huf Streaming Demo</h1>
		
		<div id="status"></div>
		
		<div class="form-group">
			<label for="agent-name">Agent Name:</label>
			<input type="text" id="agent-name" placeholder="Enter agent name..." />
		</div>
		
		<div class="form-group">
			<label for="prompt-input">Message:</label>
			<textarea id="prompt-input" placeholder="Enter your message...">Hello! Can you help me?</textarea>
		</div>
		
		<button id="stream-btn" onclick="streamResponse()">Stream Response</button>
		<button onclick="stopStream()">Stop</button>
		
		<div id="response"></div>
	</div>

	<script>
		let eventSource = null;
		const responseDiv = document.getElementById('response');
		const statusDiv = document.getElementById('status');
		const promptInput = document.getElementById('prompt-input');
		const agentNameInput = document.getElementById('agent-name');
		const streamBtn = document.getElementById('stream-btn');

		function updateStatus(message, type = '') {
			statusDiv.textContent = message;
			statusDiv.className = 'status ' + type;
		}

		function streamResponse() {
			const agentName = agentNameInput.value.trim();
			const prompt = promptInput.value.trim();
			
			if (!agentName) {
				alert('Please enter an agent name');
				return;
			}
			
			if (!prompt) {
				alert('Please enter a message');
				return;
			}

			// Close existing connection
			if (eventSource) {
				eventSource.close();
			}

			// Clear previous response
			responseDiv.textContent = '';
			updateStatus('Connecting...', 'streaming');
			streamBtn.disabled = true;

			// Create SSE connection
			const encodedPrompt = encodeURIComponent(prompt);
			const url = `/huf/stream/${encodeURIComponent(agentName)}?prompt=${encodedPrompt}`;
			eventSource = new EventSource(url);

			// Handle streaming deltas
			eventSource.onmessage = function(event) {
				try {
					const data = JSON.parse(event.data);
					
					if (data.type === 'delta') {
						// Update response with accumulated content
						responseDiv.textContent = data.full_response || '';
						updateStatus('Streaming...', 'streaming');
					} else if (data.type === 'tool_call') {
						// Show tool call info
						const toolName = data.tool_call?.function?.name || 'Unknown';
					} else if (data.type === 'complete') {
						// Handle completion
						responseDiv.textContent = data.full_response || responseDiv.textContent;
						updateStatus('Completed', 'complete');
						eventSource.close();
						streamBtn.disabled = false;
					}
				} catch (e) {
					console.error('Error parsing event:', e);
				}
			};

			// Handle errors
			eventSource.onerror = function(error) {
				console.error('SSE Error:', error);
				
				// Try to parse error from last message
				try {
					const lastEvent = eventSource.lastEventId;
					// Error might be in the data
				} catch (e) {
					// Ignore
				}
				
				updateStatus('Connection error', 'error');
				eventSource.close();
				streamBtn.disabled = false;
			};
		}

		function stopStream() {
			if (eventSource) {
				eventSource.close();
				eventSource = null;
				updateStatus('Stopped', '');
				streamBtn.disabled = false;
			}
		}
	</script>
</body>
</html>"""

		headers = {"Content-Type": "text/html; charset=utf-8"}
		return self.build_response(html_content, headers=headers)
