"""Runner protocol client (HMAC-signed HTTP). Standard library only, no ``frappe`` imports.

Mirrors the server contract in ``huf.ai.runtime.runners`` / ``dispatcher``: every request carries
``X-Huf-Runner-Token`` (token id), ``X-Huf-Timestamp``, ``X-Huf-Nonce`` and ``X-Huf-Signature``
(hex HMAC-SHA256 keyed by ``sha256(secret)`` over ``METHOD\\nPATH\\nTS\\nNONCE\\nsha256(body)``),
plus ``X-Huf-Runner-Protocol``. Run-scoped calls also carry the per-claim ``lease_token``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

PROTOCOL = 1
STREAM_TIMEOUT_S = 120.0
API_PREFIX = "/api/method/huf.api.runner."


class ApiError(Exception):
	def __init__(self, status: int, message: str):
		super().__init__(f"HTTP {status}: {message}")
		self.status = status
		self.message = message


class LeaseFenced(ApiError):
	"""409: lease expired, fenced, or for another run/attempt. The runner must stop the run."""


class AuthError(ApiError):
	"""401/403: bad or revoked runner token."""


def sign(verifier: str, method: str, path: str, ts, nonce: str, body: bytes = b"") -> str:
	msg = "\n".join([method.upper(), path, str(ts), nonce, hashlib.sha256(body or b"").hexdigest()])
	return hmac.new(verifier.encode(), msg.encode(), hashlib.sha256).hexdigest()


def signed_headers(token: str, method: str, path: str, body: bytes = b"") -> dict:
	token_id, sep, secret = token.partition(".")
	if not sep or not token_id or not secret:
		raise ValueError("runner token must look like '<token_id>.<secret>'")
	ts = int(time.time())
	nonce = secrets.token_hex(12)
	verifier = hashlib.sha256(secret.encode()).hexdigest()
	return {
		"X-Huf-Runner-Token": token_id,
		"X-Huf-Timestamp": str(ts),
		"X-Huf-Nonce": nonce,
		"X-Huf-Signature": sign(verifier, method, path, ts, nonce, body),
		"X-Huf-Runner-Protocol": str(PROTOCOL),
		"Content-Type": "application/json",
	}


def check_base_url(base_url: str, insecure_dev: bool = False) -> str:
	"""TLS is required unless ``insecure_dev`` is set (then plain http is allowed)."""
	parsed = urllib.parse.urlparse(base_url)
	if parsed.scheme == "https":
		pass
	elif parsed.scheme == "http" and insecure_dev:
		pass
	elif parsed.scheme == "http":
		raise ValueError("refusing plain http: use https, or --insecure-dev for local development")
	else:
		raise ValueError("base url must start with https://")
	if not parsed.netloc:
		raise ValueError("base url has no host")
	return base_url.rstrip("/")


class HufClient:
	def __init__(
		self,
		base_url: str,
		token: str,
		*,
		insecure_dev: bool = False,
		timeout: float = 30.0,
		transport=None,
		stream_transport=None,
	):
		self.base_url = check_base_url(base_url, insecure_dev)
		self.token = token
		self.timeout = timeout
		# transport(method, path, headers, body) -> (status, text); injectable for tests.
		self._transport = transport or self._http
		# stream_transport(method, path, headers, body) -> (status, iterator of text lines); injectable.
		self._stream_transport = stream_transport or self._http_stream

	def _http(self, method, path, headers, body, timeout=None):
		req = urllib.request.Request(self.base_url + path, data=body, method=method, headers=headers)  # noqa: S310
		try:
			with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:  # noqa: S310
				return resp.status, resp.read().decode()
		except urllib.error.HTTPError as e:
			return e.code, e.read().decode(errors="replace")

	def _http_stream(self, method, path, headers, body):
		req = urllib.request.Request(self.base_url + path, data=body, method=method, headers=headers)  # noqa: S310
		try:
			resp = urllib.request.urlopen(req, timeout=STREAM_TIMEOUT_S)  # noqa: S310
		except urllib.error.HTTPError as e:
			return e.code, iter([e.read().decode(errors="replace")])

		def lines():
			with resp:
				for raw in resp:
					yield raw.decode(errors="replace").rstrip("\r\n")

		return resp.status, lines()

	def call(self, method_name: str, payload: dict | None = None, timeout: float | None = None):
		path = API_PREFIX + method_name
		body = json.dumps(payload or {}, separators=(",", ":")).encode()
		headers = signed_headers(self.token, "POST", path, body)
		if timeout is not None and self._transport == self._http:
			status, text = self._http("POST", path, headers, body, timeout=timeout)
		else:
			status, text = self._transport("POST", path, headers, body)
		return self._parse(status, text)

	@staticmethod
	def _parse(status: int, text: str):
		try:
			data = json.loads(text) if text else {}
		except ValueError:
			data = {}
		if 200 <= status < 300:
			return data.get("message", data) if isinstance(data, dict) else data
		msg = _error_message(data) or (text or "")[:300]
		if status == 409:
			raise LeaseFenced(status, msg)
		if status in (401, 403):
			raise AuthError(status, msg)
		raise ApiError(status, msg)

	# -- registry ---------------------------------------------------------
	def register(self, capabilities: dict, version: str):
		return self.call("register", {"capabilities": capabilities, "version": version})

	def heartbeat(self):
		return self.call("heartbeat")

	# -- job protocol -----------------------------------------------------
	def claim_job(self, max_jobs: int = 1, wait_s: int = 10):
		return self.call("claim_job", {"max_jobs": max_jobs, "wait_s": wait_s}, timeout=wait_s + 20)

	def renew_lease(self, run_id, lease_token):
		return self.call("renew_lease", {"run_id": run_id, "lease_token": lease_token})

	def lease_state(self, run_id, lease_token):
		return self.call("lease_state", {"run_id": run_id, "lease_token": lease_token})

	def post_events(self, run_id, lease_token, events, idempotency_key):
		return self.call(
			"post_events",
			{
				"run_id": run_id,
				"lease_token": lease_token,
				"events": events,
				"idempotency_key": idempotency_key,
			},
		)

	def request_tool(self, run_id, lease_token, call):
		return self.call("request_tool", {"run_id": run_id, "lease_token": lease_token, "call": call})

	def checkpoint(self, run_id, lease_token, state_blob_ref):
		return self.call(
			"checkpoint", {"run_id": run_id, "lease_token": lease_token, "state_blob_ref": state_blob_ref}
		)

	def lease_credential(self, run_id, lease_token):
		return self.call("lease_credential", {"run_id": run_id, "lease_token": lease_token})

	# -- model proxy (default model path: the provider key never reaches the runner) --
	def model_completion(self, run_id, lease_token, request, timeout: float = STREAM_TIMEOUT_S):
		return self.call(
			"model_completion",
			{"run_id": run_id, "lease_token": lease_token, "request": request},
			timeout=timeout,
		)

	def model_stream(self, run_id, lease_token, request):
		"""Yield the proxy's SSE events as dicts (``delta`` ..., then ``done`` or ``error``)."""
		path = API_PREFIX + "model_stream"
		body = json.dumps(
			{"run_id": run_id, "lease_token": lease_token, "request": request}, separators=(",", ":")
		).encode()
		headers = signed_headers(self.token, "POST", path, body)
		headers["Accept"] = "text/event-stream"
		status, lines = self._stream_transport("POST", path, headers, body)
		if not 200 <= status < 300:
			self._parse(status, "".join(lines))  # raises the mapped ApiError
			raise ApiError(status, "model stream refused")
		for line in lines:
			if line.startswith("data:"):
				try:
					yield json.loads(line[5:].strip())
				except ValueError:
					continue

	def complete(self, run_id, lease_token, result, usage=None):
		return self.call(
			"complete", {"run_id": run_id, "lease_token": lease_token, "result": result, "usage": usage or {}}
		)


def _error_message(data) -> str:
	if not isinstance(data, dict):
		return ""
	for key in ("exception", "_server_messages", "message", "exc_type"):
		if data.get(key):
			return str(data[key])[:300]
	return ""
