"""Stub of the HUF v1 API for the Temporal spike (stdlib only; no LLM, no Frappe).

Mimics the shapes of: POST /responses, GET /runs/{id}, GET /runs/{id}/events,
POST /runs/{id}/resume, POST /runs/{id}/cancel, plus GET /_stub/stats for assertions.

Run script by the input text:
  default        run -> approval.required event at +APPROVE_AFTER s (status stays "running", as the real API does)
                 -> resume(approve) completes after COMPLETE_AFTER s, resume(deny) fails
  "noapproval"   completes by itself after RUN_SECS s
  "slow"         runs SLOW_SECS s (default 40) with no approval; for cancel and crash tests

Faithful quirks (checked against huf/api/v1/endpoints):
  * Idempotency-Key is honoured only on /resume (24 h replay). /responses ignores it.
  * Run status is one of queued/running/completed/failed/cancelled; there is no requires_action.
  * The run shape carries `output`, not `response`.
  * approval.required is listed only while the approval is pending; after a decision it disappears.
  * cancel answers status "cancel_requested" and the run turns "cancelled" CANCEL_AFTER s later.

Fault injection: STUB_FAIL_FIRST_RESPONSES=1 creates the run but answers the first POST /responses with HTTP 500
(a lost reply), to show what an activity retry does without server-side idempotency on /responses.
"""

import json
import os
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APPROVE_AFTER = float(os.environ.get("STUB_APPROVE_AFTER", "2"))
COMPLETE_AFTER = float(os.environ.get("STUB_COMPLETE_AFTER", "1"))
RUN_SECS = float(os.environ.get("STUB_RUN_SECS", "4"))
SLOW_SECS = float(os.environ.get("STUB_SLOW_SECS", "40"))
CANCEL_AFTER = float(os.environ.get("STUB_CANCEL_AFTER", "1"))

LOCK = threading.Lock()
RUNS: dict[str, dict] = {}
RESUME_CACHE: dict[tuple, dict] = {}
STATS = {"responses_calls": 0, "runs_created": 0, "resume_calls": 0, "resume_effective": 0, "cancel_calls": 0}
FAIL_FIRST = int(os.environ.get("STUB_FAIL_FIRST_RESPONSES", "0"))


def now() -> float:
	return time.monotonic()


def status_of(run: dict) -> str:
	"""Derive the public status from the script and elapsed time (lock held by caller)."""
	t = now()
	if run["cancelled_at"] is not None:
		return "cancelled" if t >= run["cancelled_at"] + CANCEL_AFTER else "running"
	if run["decision"] == "deny":
		return "failed"
	if run["end_at"] is not None and t >= run["end_at"]:
		return "completed"
	if t - run["created"] < 0.3:
		return "queued"
	return "running"


def pending_approval(run: dict) -> str | None:
	if run["mode"] != "approval" or run["decision"] or run["cancelled_at"] is not None:
		return None
	return run["approval_id"] if now() - run["created"] >= APPROVE_AFTER else None


def run_shape(run_id: str, run: dict) -> dict:
	status = status_of(run)
	return {
		"id": run_id,
		"agent_id": run["agent_id"],
		"conversation_id": run["conv"],
		"status": status,
		"output": f"stub answer to: {run['input']}" if status == "completed" else None,
		"created_at": run["created_iso"],
	}


def events_of(run_id: str, run: dict) -> list[dict]:
	items = [{"type": "run.started", "data": {"agent_id": run["agent_id"]}}]
	if run["mode"] == "approval" and now() - run["created"] >= APPROVE_AFTER:
		items.append({"type": "tool.call", "data": {"call_id": "c1", "tool": "send_email", "arguments": {}}})
	aid = pending_approval(run)
	if aid:
		items.append({"type": "approval.required", "data": {"approval_id": aid, "tool": "send_email", "expires_at": None}})
	status = status_of(run)
	if status == "completed":
		items.append({"type": "run.completed", "data": {"output": f"stub answer to: {run['input']}"}})
	elif status in ("failed", "cancelled"):
		items.append({"type": "run.failed", "data": {"error": status, "code": None}})
	return [{"id": str(i), **e, "created_at": None} for i, e in enumerate(items, start=1)]


class Handler(BaseHTTPRequestHandler):
	protocol_version = "HTTP/1.1"

	def log_message(self, fmt, *args):  # quiet; the spike logs what matters
		sys.stderr.write("stub %s %s\n" % (self.command, self.path))

	def _send(self, code: int, body: dict) -> None:
		raw = json.dumps(body).encode()
		self.send_response(code)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(raw)))
		self.end_headers()
		self.wfile.write(raw)

	def _body(self) -> dict:
		n = int(self.headers.get("Content-Length") or 0)
		return json.loads(self.rfile.read(n) or b"{}") if n else {}

	def _auth(self) -> bool:
		if self.headers.get("X-Huf-Api-Key"):
			return True
		self._send(401, {"error": {"code": "unauthenticated"}})
		return False

	def do_GET(self):
		path = self.path.split("?")[0]
		if path == "/_stub/stats":
			with LOCK:
				return self._send(200, {**STATS, "runs": {k: {"resumes": v["resumes"], "cancels": v["cancels"], "input": v["input"]} for k, v in RUNS.items()}})
		if not self._auth():
			return
		parts = path.removeprefix("/huf/api/v1").strip("/").split("/")
		if len(parts) in (2, 3) and parts[0] == "runs":
			with LOCK:
				run = RUNS.get(parts[1])
				if not run:
					return self._send(404, {"error": {"code": "not_found"}})
				if len(parts) == 2:
					return self._send(200, run_shape(parts[1], run))
				items = events_of(parts[1], run)
				return self._send(200, {"run_id": parts[1], "items": items, "last_event_id": items[-1]["id"], "terminal": status_of(run) in ("completed", "failed", "cancelled")})
		self._send(404, {"error": {"code": "not_found"}})

	def do_POST(self):
		path = self.path.split("?")[0]
		if not self._auth():
			return
		body = self._body()
		parts = path.removeprefix("/huf/api/v1").strip("/").split("/")
		global FAIL_FIRST
		if parts == ["responses"]:
			text = body.get("input_text") or ""
			if not body.get("agent_id") or not text:
				return self._send(422, {"error": {"code": "validation_error"}})
			with LOCK:
				STATS["responses_calls"] += 1
				STATS["runs_created"] += 1
				rid = f"run-{uuid.uuid4().hex[:8]}"
				mode = "slow" if "slow" in text else "auto" if "noapproval" in text else "approval"
				end_at = {"slow": now() + SLOW_SECS, "auto": now() + RUN_SECS}.get(mode)
				RUNS[rid] = {
					"agent_id": body["agent_id"], "input": text, "conv": f"conv-{rid}", "mode": mode, "created": now(),
					"created_iso": time.strftime("%Y-%m-%dT%H:%M:%S"), "end_at": end_at, "decision": None,
					"cancelled_at": None, "approval_id": f"appr-{rid}", "resumes": 0, "cancels": 0,
				}
				if FAIL_FIRST > 0:
					FAIL_FIRST -= 1
					return self._send(500, {"error": {"code": "lost_reply"}})
				return self._send(200, {"response_id": rid, "conversation_id": RUNS[rid]["conv"], "status": "queued", "output": None})
		if len(parts) == 3 and parts[0] == "runs" and parts[2] in ("resume", "cancel"):
			with LOCK:
				run = RUNS.get(parts[1])
				if not run:
					return self._send(404, {"error": {"code": "not_found"}})
				if parts[2] == "cancel":
					STATS["cancel_calls"] += 1
					run["cancels"] += 1
					if run["cancelled_at"] is None and status_of(run) not in ("completed", "failed"):
						run["cancelled_at"] = now()
					shape = run_shape(parts[1], run)
					shape["cancel_requested"] = run["cancelled_at"] is not None
					if shape["cancel_requested"] and shape["status"] in ("queued", "running"):
						shape["status"] = "cancel_requested"
					return self._send(200, shape)
				STATS["resume_calls"] += 1
				key = self.headers.get("Idempotency-Key")
				if key and (parts[1], key) in RESUME_CACHE:
					return self._send(200, {**RESUME_CACHE[(parts[1], key)], "idempotent_replay": True})
				decision = str(body.get("decision", "")).lower()
				if decision not in ("approve", "deny"):
					return self._send(422, {"error": {"code": "validation_error"}})
				if not pending_approval(run):
					return self._send(409, {"error": {"code": "conflict", "message": "not waiting for an approval"}})
				run["decision"] = decision
				run["resumes"] += 1
				STATS["resume_effective"] += 1
				run["end_at"] = now() + COMPLETE_AFTER
				shape = run_shape(parts[1], run)
				shape.update(approval_id=run["approval_id"], approval_state="Approved" if decision == "approve" else "Denied", resumed=True)
				if key:
					RESUME_CACHE[(parts[1], key)] = shape
				return self._send(200, shape)
		self._send(404, {"error": {"code": "not_found"}})


if __name__ == "__main__":
	port = int(sys.argv[1]) if len(sys.argv) > 1 else 8110
	ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
