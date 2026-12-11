"""Model loop driven only by the runner API. No ``frappe`` imports.

Model calls go through the HUF model proxy by default (``model_completion``, or ``model_stream``
when streaming is on): the provider key stays on the server. The raw provider key lease is used
only when ``raw_key_lease`` is set explicitly.

Unsupported vs the in-worker loop (by design): UI token streaming, prompt-cache options (the
manifest's ``local_only`` block is ignored), memory extraction (HUF runs it after ``complete``),
and local-only tools (shell/fs): every manifest tool is proxied to HUF via ``request_tool``.
"""

from __future__ import annotations

import json
import threading
import time

from .client import ApiError, LeaseFenced

DEFAULT_MAX_TURNS = 10
# Request params the proxy accepts; anything else is dropped here (the server rejects it with 422).
PROXY_PARAMS = frozenset(
	{
		"temperature",
		"top_p",
		"max_tokens",
		"stop",
		"seed",
		"tool_choice",
		"response_format",
		"presence_penalty",
		"frequency_penalty",
		"parallel_tool_calls",
		"reasoning_effort",
	}
)
APPROVAL_POLL_S = 2.0
MAX_EVENT_TEXT = 8000


class Cancelled(Exception):
	pass


class JobContext:
	"""Mutable per-run state shared with the lease thread (token rotates on renew)."""

	def __init__(self, job: dict):
		self.run_id = job["run_id"]
		self.attempt = int(job.get("attempt") or 1)
		self.manifest = (job.get("manifest") or {}).get("manifest") or {}
		self._token = job["lease_token"]
		self._lock = threading.Lock()
		self.cancel = threading.Event()
		self.fenced = threading.Event()
		self.seq = 0
		self.pending: list[dict] = []
		self.usage = {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0}

	@property
	def token(self) -> str:
		with self._lock:
			return self._token

	@token.setter
	def token(self, value: str) -> None:
		with self._lock:
			self._token = value


def litellm_completion(model, messages, tools, params, api_key, api_base=None):
	"""Default LLM call (litellm, imported lazily). Returns the normalised dict ``loop`` expects."""
	import litellm

	kwargs = {"model": model, "messages": messages, "api_key": api_key, **params}
	if tools:
		kwargs["tools"] = tools
	if api_base:
		kwargs["api_base"] = api_base
	resp = litellm.completion(**kwargs)
	msg = resp.choices[0].message
	usage = getattr(resp, "usage", None)
	calls = [
		{"id": c.id, "name": c.function.name, "arguments": c.function.arguments or "{}"}
		for c in (getattr(msg, "tool_calls", None) or [])
	]
	details = getattr(usage, "prompt_tokens_details", None)
	return {
		"content": msg.content or "",
		"tool_calls": calls,
		"usage": {
			"input_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
			"output_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
			"cached_tokens": int(getattr(details, "cached_tokens", 0) or 0),
		},
	}


def openai_tools(manifest_tools: list) -> list:
	return [
		{
			"type": "function",
			"function": {
				"name": t["name"],
				"description": t.get("description", ""),
				"parameters": t.get("json_schema") or {"type": "object", "properties": {}},
			},
		}
		for t in manifest_tools or []
	]


def _clip(text, n=MAX_EVENT_TEXT):
	text = text if isinstance(text, str) else json.dumps(text, default=str)
	return text if len(text) <= n else text[:n] + "...[truncated]"


class RunLoop:
	def __init__(
		self,
		client,
		ctx: JobContext,
		*,
		llm=None,
		raw_key_lease: bool = False,
		stream: bool = False,
		model_prefix="",
		api_base=None,
		poll_s: float = APPROVAL_POLL_S,
		approval_timeout_s: float = 3600.0,
		sleep=time.sleep,
	):
		self.client, self.ctx = client, ctx
		self.raw_key_lease, self.stream = raw_key_lease, stream
		self.llm = llm or litellm_completion  # raw key lease mode only
		self.model_prefix, self.api_base = model_prefix, api_base
		self.poll_s, self.approval_timeout_s, self.sleep = poll_s, approval_timeout_s, sleep

	# -- events -----------------------------------------------------------
	def emit(self, etype: str, data=None) -> None:
		self.ctx.seq += 1
		self.ctx.pending.append({"seq": self.ctx.seq, "type": etype, "data": data})

	def flush(self) -> None:
		while self.ctx.pending:
			batch, self.ctx.pending = self.ctx.pending[:100], self.ctx.pending[100:]
			key = f"{self.ctx.run_id}:{self.ctx.attempt}:{batch[0]['seq']}"
			self.client.post_events(self.ctx.run_id, self.ctx.token, batch, key)

	def _check(self) -> None:
		if self.ctx.fenced.is_set():
			raise LeaseFenced(409, "lease lost")
		if self.ctx.cancel.is_set():
			raise Cancelled

	# -- main -------------------------------------------------------------
	def run(self) -> dict:
		"""Drive the run to completion. Returns the ``complete`` response (or raises LeaseFenced)."""
		m = self.ctx.manifest
		try:
			output = self._loop(m)
			status, error = "success", None
		except Cancelled:
			output, status, error = "", "cancelled", "cancelled"
		except LeaseFenced:
			raise
		except Exception as exc:  # noqa: BLE001
			output, status, error = "", "failed", f"{type(exc).__name__}: {exc}"[:500]
		if error:
			self.emit("run.error", {"error": error})
		try:
			self.flush()
		except LeaseFenced:
			raise
		except ApiError:
			pass  # events are best-effort once the outcome is decided
		result = {"status": status, "output": output}
		if error:
			result["error"] = error
		return self.client.complete(self.ctx.run_id, self.ctx.token, result, self.ctx.usage)

	def _loop(self, m: dict) -> str:
		messages = [dict(x) for x in (m.get("context") or {}).get("inline_messages") or []]
		if not messages:
			raise RuntimeError(
				"manifest has no context.inline_messages: the runner cannot fetch prompts or history "
				"(not delivered by the runner protocol yet)"
			)
		tools = openai_tools(m.get("tools"))
		known = {t["name"] for t in m.get("tools") or []}
		max_turns = int(((m.get("agent") or {}).get("config") or {}).get("max_turns") or DEFAULT_MAX_TURNS)
		model_cfg = m.get("model") or {}
		model = model_cfg.get("model", "")
		if self.raw_key_lease:
			model = f"{self.model_prefix}{model}"
		params = dict(model_cfg.get("params") or {})
		self.emit("run.started", {"attempt": self.ctx.attempt, "model": model})
		for turn in range(1, max_turns + 1):
			self._check()
			if self.raw_key_lease:
				cred = self.client.lease_credential(self.ctx.run_id, self.ctx.token)
				reply = self.llm(model, messages, tools, params, cred.get("api_key"), self.api_base)
			else:
				reply = self._proxy_reply(messages, tools, params)
			self._check()  # cancelled/fenced while the model call was in flight
			for k, v in (reply.get("usage") or {}).items():
				if k in self.ctx.usage:
					self.ctx.usage[k] += int(v or 0)
			calls = reply.get("tool_calls") or []
			assistant = {"role": "assistant", "content": reply.get("content") or ""}
			if calls:
				assistant["tool_calls"] = [
					{
						"id": c["id"],
						"type": "function",
						"function": {"name": c["name"], "arguments": c["arguments"]},
					}
					for c in calls
				]
			messages.append(assistant)
			self.emit(
				"assistant.message",
				{"turn": turn, "content": _clip(assistant["content"]), "tool_calls": len(calls)},
			)
			if not calls:
				self.flush()
				return assistant["content"]
			for c in calls:
				self._check()
				messages.append(self._tool(c, known))
			self.flush()
		raise RuntimeError(f"max turns ({max_turns}) reached without a final answer")

	def _proxy_reply(self, messages: list, tools: list, params: dict) -> dict:
		"""One model turn through the HUF proxy. The run's own model is used (no ``model`` sent)."""
		request: dict = {"messages": messages}
		if tools:
			request["tools"] = tools
		allowed = {k: v for k, v in params.items() if k in PROXY_PARAMS}
		if allowed:
			request["params"] = allowed
		if not self.stream:
			return _from_proxy(self.client.model_completion(self.ctx.run_id, self.ctx.token, request))
		done = None
		for event in self.client.model_stream(self.ctx.run_id, self.ctx.token, request):
			kind = event.get("type")
			if kind == "error":
				raise RuntimeError(str(event.get("error") or "model stream failed")[:300])
			if kind == "done":
				done = event
				break
			self._check()  # cancelled/fenced while tokens arrive
		if done is None:
			raise RuntimeError("model stream ended without a result")
		return _from_proxy(done)

	def _tool(self, c: dict, known: set) -> dict:
		name = c["name"]
		try:
			args = json.loads(c.get("arguments") or "{}")
			if not isinstance(args, dict):
				raise ValueError("arguments must be an object")
		except ValueError as exc:
			out = {"status": "error", "error": f"bad tool arguments: {exc}"}
			return self._tool_msg(c, out)
		if name not in known:
			return self._tool_msg(c, {"status": "denied", "error": f"unknown tool '{name}'"})
		call = {"tool_name": name, "call_id": c["id"], "args": args}
		self.emit("tool.requested", {"tool": name, "call_id": c["id"]})
		deadline = time.monotonic() + self.approval_timeout_s
		while True:
			out = self.client.request_tool(self.ctx.run_id, self.ctx.token, call)
			if not (isinstance(out, dict) and out.get("status") == "approval_required"):
				break
			if time.monotonic() > deadline:
				out = {"status": "denied", "error": "approval timed out"}
				break
			self.flush()
			self.sleep(self.poll_s)
			self._check()
		self.emit("tool.result", {"tool": name, "call_id": c["id"], "status": _status(out)})
		return self._tool_msg(c, out)

	@staticmethod
	def _tool_msg(c: dict, out) -> dict:
		return {"role": "tool", "tool_call_id": c["id"], "name": c["name"], "content": _clip(out)}


def _from_proxy(out: dict) -> dict:
	"""Normalise a proxy ``message``/``usage`` into the dict the loop expects."""
	msg = out.get("message") or {}
	calls = [
		{
			"id": c.get("id"),
			"name": (c.get("function") or {}).get("name"),
			"arguments": (c.get("function") or {}).get("arguments") or "{}",
		}
		for c in msg.get("tool_calls") or []
	]
	return {"content": msg.get("content") or "", "tool_calls": calls, "usage": out.get("usage") or {}}


def _status(out) -> str:
	return str(out.get("status", "ok")) if isinstance(out, dict) else "ok"
