# ruff: noqa: S101, S105, S310, S603, TRY003, RUF012, B007
"""Stdlib stub of a decision provider: ``/v1/systemone`` and ``/v1/decisions``.

Test-only. It answers the documented request shapes with deterministic answers and can be
scripted to misbehave: a queue of ``Behavior`` objects is consumed one per request, then the
server falls back to a well-formed success. Binds to 127.0.0.1 on an ephemeral port.

    with MockDecisionServer(api_keys={"k"}) as server:
        server.script(Behavior.status(503), Behavior.ok())
        ...
        server.requests  # every request seen: path, headers, parsed JSON body
"""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

SYSTEMONE_PATH = "/v1/systemone"
DECISIONS_PATH = "/v1/decisions"


@dataclass(frozen=True)
class Behavior:
	"""One scripted reaction to a single request."""

	kind: str  # ok | status | hang | malformed | slow_stream
	status: int = 200
	headers: tuple[tuple[str, str], ...] = ()
	body: bytes | None = None
	seconds: float = 0.0

	@classmethod
	def ok(cls) -> Behavior:
		return cls("ok")

	@classmethod
	def http_status(cls, status: int, *, retry_after: str | None = None, body: dict | None = None) -> Behavior:
		headers = (("Retry-After", retry_after),) if retry_after is not None else ()
		return cls("status", status, headers, json.dumps(body or {"error": {"message": "scripted"}}).encode())

	@classmethod
	def hang(cls, seconds: float = 5.0) -> Behavior:
		"""Accept the request, send nothing for ``seconds`` (a read timeout on the client)."""
		return cls("hang", seconds=seconds)

	@classmethod
	def malformed(cls, raw: bytes = b"<html>not json</html>", status: int = 200) -> Behavior:
		return cls("malformed", status, body=raw)

	@classmethod
	def slow_stream(cls, seconds: float = 5.0) -> Behavior:
		"""Promise a full body, send a few bytes, then stall."""
		return cls("slow_stream", seconds=seconds)


@dataclass
class Recorded:
	path: str
	headers: dict[str, str]
	body: Any
	raw: bytes = b""


def answer_systemone(body: dict) -> dict:
	"""Deterministic System One answers for the questions in ``body``."""
	answers: dict[str, Any] = {}
	for qid, question in (body.get("questions") or {}).items():
		kind = question.get("type")
		if kind == "noul":
			answers[qid] = {"noul": 1.0, "confidence": 0.9}
		elif kind == "choice":
			first = next(iter(question.get("criteria") or {"x": ""}))
			answers[qid] = {"choice": first, "probabilities": {first: 1.0}, "confidence": 0.9}
		elif kind == "score":
			answers[qid] = {"score": 0, "probabilities": {"0": 1.0}, "confidence": 0.9}
	return {"answers": answers, "usage": {"input_tokens": 11, "output_tokens": 3}}


def answer_decisions(body: dict) -> dict:
	"""Deterministic OpenAI ``/v1/decisions`` answers (``predicate | choice | score | box``)."""
	answers = []
	for question in body.get("questions") or []:
		kind, name = question.get("type"), question.get("name")
		if kind == "predicate":
			answers.append({"name": name, "type": "predicate", "probability": 1.0})
		elif kind == "choice":
			choices = question.get("choices") or [{"value": "x"}]
			answers.append({"name": name, "type": "choice", "choice": choices[0]["value"], "probabilities": [{"value": choices[0]["value"], "probability": 1.0}], "confidence": 0.9})
		elif kind == "score":
			answers.append({"name": name, "type": "score", "score": 0})
		else:
			answers.append({"name": name, "type": "box", "box": []})
	return {"answers": answers, "usage": {"input_tokens": 11, "output_tokens": 3}}


class MockDecisionServer:
	def __init__(self, *, api_keys=("test-key",), forbidden_keys=(), auth_header="Authorization", auth_scheme="Bearer"):
		self.api_keys = set(api_keys)
		self.forbidden_keys = set(forbidden_keys)
		self.auth_header = auth_header
		self.auth_scheme = auth_scheme
		self.requests: list[Recorded] = []
		self._script: deque[Behavior] = deque()
		self._lock = threading.Lock()
		self._release = threading.Event()
		self._httpd: ThreadingHTTPServer | None = None
		self._thread: threading.Thread | None = None

	# lifecycle

	@property
	def base_url(self) -> str:
		assert self._httpd is not None, "server not started"
		return f"http://127.0.0.1:{self._httpd.server_address[1]}"

	def start(self) -> MockDecisionServer:
		server = self

		class Handler(BaseHTTPRequestHandler):
			protocol_version = "HTTP/1.1"

			def log_message(self, *args):  # silence stderr
				return

			def do_POST(self):
				server._handle(self)

		self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
		self._httpd.daemon_threads = True
		self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
		self._thread.start()
		return self

	def stop(self) -> None:
		self._release.set()
		if self._httpd is not None:
			self._httpd.shutdown()
			self._httpd.server_close()
			self._httpd = None

	def __enter__(self) -> MockDecisionServer:
		return self.start()

	def __exit__(self, *exc) -> bool:
		self.stop()
		return False

	# scripting

	def script(self, *behaviors: Behavior) -> None:
		with self._lock:
			self._script.extend(behaviors)

	def paths(self) -> list[str]:
		return [item.path for item in self.requests]

	# request handling

	def _next(self) -> Behavior:
		with self._lock:
			return self._script.popleft() if self._script else Behavior.ok()

	def _handle(self, handler: BaseHTTPRequestHandler) -> None:
		length = int(handler.headers.get("Content-Length") or 0)
		raw = handler.rfile.read(length) if length else b""
		try:
			body = json.loads(raw.decode("utf-8")) if raw else None
		except ValueError:
			body = None
		headers = {key.lower(): value for key, value in handler.headers.items()}
		with self._lock:
			self.requests.append(Recorded(handler.path, headers, body, raw))

		path = handler.path.split("?", 1)[0]
		if path not in (SYSTEMONE_PATH, DECISIONS_PATH):
			return self._send_json(handler, 404, {"error": {"message": "unknown route"}})

		presented = (headers.get(self.auth_header.lower()) or "").strip()
		if self.auth_scheme and presented.startswith(self.auth_scheme + " "):
			presented = presented[len(self.auth_scheme) + 1:].strip()
		if presented in self.forbidden_keys:
			return self._send_json(handler, 403, {"error": {"message": "forbidden"}})
		if presented not in self.api_keys:
			return self._send_json(handler, 401, {"error": {"message": "invalid api key"}})

		behavior = self._next()
		if behavior.kind == "status":
			return self._send(handler, behavior.status, behavior.body or b"{}", behavior.headers)
		if behavior.kind == "malformed":
			return self._send(handler, behavior.status, behavior.body or b"", ())
		if behavior.kind == "hang":
			self._release.wait(behavior.seconds)
			return
		if behavior.kind == "slow_stream":
			handler.send_response(200)
			handler.send_header("Content-Type", "application/json")
			handler.send_header("Content-Length", "4096")
			handler.end_headers()
			try:
				handler.wfile.write(b'{"answers": ')
				handler.wfile.flush()
				self._release.wait(behavior.seconds)
			except OSError:
				pass
			handler.close_connection = True
			return
		if not isinstance(body, dict):
			return self._send_json(handler, 400, {"error": {"message": "body must be a JSON object"}})
		if path == SYSTEMONE_PATH:
			if not {"model", "state", "questions"} <= set(body):
				return self._send_json(handler, 422, {"error": {"message": "model, state and questions are required"}})
			return self._send_json(handler, 200, answer_systemone(body))
		if not {"input", "questions"} <= set(body) or not ({"model", "deployment"} & set(body)) or not isinstance(body["questions"], list):
			return self._send_json(handler, 422, {"error": {"message": "model, input and questions[] are required"}})
		return self._send_json(handler, 200, answer_decisions(body))

	def _send_json(self, handler, status: int, payload: dict) -> None:
		self._send(handler, status, json.dumps(payload).encode(), ())

	def _send(self, handler, status: int, raw: bytes, extra) -> None:
		try:
			handler.send_response(status)
			handler.send_header("Content-Type", "application/json")
			handler.send_header("Content-Length", str(len(raw)))
			for name, value in extra:
				handler.send_header(name, value)
			handler.end_headers()
			handler.wfile.write(raw)
		except OSError:
			pass


def wait_until(predicate, timeout: float = 2.0) -> bool:
	end = time.monotonic() + timeout
	while time.monotonic() < end:
		if predicate():
			return True
		time.sleep(0.01)
	return False
