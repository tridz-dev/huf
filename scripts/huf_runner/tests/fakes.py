"""In-memory fake of the HUF runner API, shared by the unit tests."""

import json
import time

from huf_runner.client import LeaseFenced


def job(run_id="RUN-1", messages=None, tools=None, max_turns=5, lease_s=60):
	manifest = {
		"run_id": run_id,
		"attempt": 1,
		"agent": {"name": "a", "config": {"max_turns": max_turns}},
		"model": {"provider": "P", "model": "m", "params": {}},
		"tools": tools if tools is not None else [{"name": "echo", "json_schema": {"type": "object"}}],
		"context": {
			"inline_messages": messages if messages is not None else [{"role": "user", "content": "hi"}]
		},
	}
	return {
		"run_id": run_id,
		"attempt": 1,
		"lease_token": "tok0",
		"lease_expires_at": int(time.time()) + lease_s,
		"manifest": {"header": {}, "manifest": manifest, "sig": "x"},
		"protocol": 1,
	}


class FakeApi:
	"""Duck-typed HufClient. ``tool_script`` maps call_id -> list of responses (popped in order)."""

	def __init__(self, jobs=None, tool_script=None, cancel_after_renews=None):
		self.jobs = list(jobs or [])
		self.tool_script = tool_script or {}
		self.events: list = []
		self.event_keys: list = []
		self.tool_calls: list = []
		self.completed: dict = {}
		self.registered = None
		self.heartbeats = 0
		self.credentials = 0
		self.llm = None  # scripted reply source for the model proxy (see scripted_llm)
		self.model_requests: list = []
		self.stream_requests: list = []
		self.stream_fail = None
		self.renews = 0
		self.fence = False
		self.cancel = False

	def register(self, capabilities, version):
		self.registered = (capabilities, version)
		return {"warnings": [], "heartbeat_interval_s": 30}

	def heartbeat(self):
		self.heartbeats += 1
		return {}

	def claim_job(self, max_jobs=1, wait_s=0):
		out, self.jobs = self.jobs[:max_jobs], self.jobs[max_jobs:]
		return {"jobs": out, "protocol": 1}

	def renew_lease(self, run_id, token):
		self.renews += 1
		if self.fence:
			raise LeaseFenced(409, "fenced")
		return {
			"lease_token": f"tok{self.renews}",
			"lease_expires_at": int(time.time()) + 60,
			"cancel_requested": self.cancel,
		}

	def lease_credential(self, run_id, token):
		self.credentials += 1
		return {"provider": "P", "api_key": "sk-leased", "expires_at": 0}

	def _proxy_body(self, request):
		r = self.llm("proxy", request["messages"], request.get("tools"), request.get("params"), None)
		calls = [
			{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
			for c in r["tool_calls"]
		]
		message = {"role": "assistant", "content": r["content"]}
		if calls:
			message["tool_calls"] = calls
		return {
			"model": "m",
			"message": message,
			"finish_reason": "stop",
			"usage": {**r["usage"], "cost": 0.0},
		}

	def model_completion(self, run_id, token, request):
		self.model_requests.append((run_id, token, request))
		return self._proxy_body(request)

	def model_stream(self, run_id, token, request):
		self.stream_requests.append((run_id, token, request))
		if self.stream_fail:
			yield {"type": "delta", "content": "par"}
			yield {"type": "error", "error": self.stream_fail}
			return
		body = self._proxy_body(request)
		if body["message"]["content"]:
			yield {"type": "delta", "content": body["message"]["content"]}
		yield {"type": "done", **body}

	def post_events(self, run_id, token, events, key):
		if self.fence:
			raise LeaseFenced(409, "fenced")
		self.events.extend(events)
		self.event_keys.append(key)
		return {"accepted": len(events)}

	def request_tool(self, run_id, token, call):
		self.tool_calls.append(call)
		script = self.tool_script.get(call["call_id"])
		if script:
			return script.pop(0) if len(script) > 1 else script[0]
		return {"status": "ok", "result": {"echo": call["args"]}}

	def complete(self, run_id, token, result, usage=None):
		if self.fence:
			raise LeaseFenced(409, "fenced")
		self.completed[run_id] = (result, usage)
		return {"run_id": run_id, "status": "Success" if result["status"] == "success" else "Failed"}


def scripted_llm(*replies):
	"""LLM stub returning the given replies in order; records every call."""
	calls = []
	queue = list(replies)

	def llm(model, messages, tools, params, api_key, api_base=None):
		calls.append(
			{"model": model, "messages": [dict(m) for m in messages], "api_key": api_key, "tools": tools}
		)
		return queue.pop(0)

	llm.calls = calls
	return llm


def tool_call(cid, name="echo", args=None):
	return {"id": cid, "name": name, "arguments": json.dumps(args if args is not None else {"x": 1})}


def reply(content="", calls=None, i=10, o=5, c=0):
	return {
		"content": content,
		"tool_calls": calls or [],
		"usage": {"input_tokens": i, "output_tokens": o, "cached_tokens": c},
	}
