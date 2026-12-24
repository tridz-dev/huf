import json
import os
import stat
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from huf_cli import at_login
from huf_cli.api import API_PREFIX

FAKE_CLAUDE = r'''#!{python}
"""Stand-in for the claude command: records how it was called and answers in the same JSON shape."""
import json, os, subprocess, sys, time

args = sys.argv[1:]
if args == ["--version"] or args[:2] == ["auth", "status"]:
    with open(os.path.join(os.environ["HOME"], "checks.jsonl"), "a") as f:
        f.write(json.dumps({{**os.environ, "FAKE_COMMAND": args[0]}}) + "\n")
if args == ["--version"]:
    print("9.9.9 (fake)"); sys.exit(0)
if args[:2] == ["auth", "status"]:
    status = json.load(open(os.path.join(os.environ["HOME"], "auth.json")))
    if any(name.upper().startswith("ANTHROPIC_") for name in os.environ):
        status = {{"loggedIn": True, "authMethod": "api_key", "apiKeySource": "ANTHROPIC_API_KEY"}}
    print(json.dumps(status)); sys.exit(0)

prompt = sys.stdin.read()
value = lambda flag: args[args.index(flag) + 1] if flag in args else None
system = value("--append-system-prompt-file")
record = {{
    "argv": args, "env": dict(os.environ), "cwd": os.getcwd(), "prompt": prompt,
    "system": open(system).read() if system else None,
    "system_mode": oct(os.stat(system).st_mode & 0o777) if system else None,
}}
with open(os.path.join(os.environ["HOME"], "calls.jsonl"), "a") as f:
    f.write(json.dumps(record) + "\n")
session = value("--session-id") or value("--resume")
seen = os.path.join(os.getcwd(), "session-" + session)
if "--resume" in args and not os.path.exists(seen):
    print("No conversation found with session ID: " + session, file=sys.stderr); sys.exit(1)
open(seen, "w").close()
if "HANG" in prompt:
    child = subprocess.Popen(["sleep", "60"])
    open(os.path.join(os.environ["HOME"], "child.pid"), "w").write(str(child.pid))
    time.sleep(60)
print(json.dumps({{"type": "result", "is_error": False, "result": "echo: " + prompt, "session_id": session,
                  "usage": {{"input_tokens": 3, "output_tokens": 5}}}}))
'''

SUBSCRIPTION = {"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "team"}


class FakeClaude:
	def __init__(self, home, path):
		self.home, self.path = home, str(path)
		self.sign_in(SUBSCRIPTION)

	def sign_in(self, status):
		(self.home / "auth.json").write_text(json.dumps(status))

	def _log(self, name):
		log = self.home / name
		return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

	@property
	def calls(self):
		return self._log("calls.jsonl")

	@property
	def checks(self):
		"""The environment of every sign-in and version check."""
		return self._log("checks.jsonl")


@pytest.fixture
def home(tmp_path, monkeypatch):
	path = tmp_path / "home"
	path.mkdir()
	monkeypatch.setenv("HOME", str(path))
	monkeypatch.delenv("HUF_SITE", raising=False)
	return path


# Remembers what was loaded, as launchd does, and starts nothing.
FAKE_LAUNCHCTL = r'''#!{python}
import json, os, sys

folder, args = os.path.dirname(os.path.abspath(__file__)), sys.argv[1:]
with open(os.path.join(folder, "launchctl.jsonl"), "a") as f:
    f.write(json.dumps(args) + "\n")
loaded = os.path.join(folder, "loaded-" + os.path.basename(args[-1]).replace(".plist", ""))
if args[0] == "bootstrap":
    if os.path.exists(os.path.join(folder, "refuse")):
        print("Bootstrap failed: 125: Domain does not support specified action", file=sys.stderr); sys.exit(125)
    open(loaded, "w").close()
elif args[0] in ("print", "bootout"):
    if not os.path.exists(loaded):
        print("Could not find service", file=sys.stderr); sys.exit(113)
    if args[0] == "bootout":
        os.unlink(loaded)
'''


@pytest.fixture(autouse=True)
def launchctl(tmp_path, monkeypatch):
	"""Applies to every test, so that none can reach the real launchd."""
	folder = tmp_path / "launchd"
	folder.mkdir()
	script = folder / "launchctl"
	script.write_text(FAKE_LAUNCHCTL.format(python=sys.executable))
	script.chmod(0o755)
	monkeypatch.setattr(at_login, "LAUNCHCTL", str(script))
	monkeypatch.setattr(at_login, "supported", lambda: True)
	return folder


@pytest.fixture
def fake_claude(home, tmp_path, monkeypatch):
	folder = tmp_path / "bin"
	folder.mkdir()
	script = folder / "claude"
	script.write_text(FAKE_CLAUDE.format(python=sys.executable))
	script.chmod(script.stat().st_mode | stat.S_IXUSR)
	monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
	return FakeClaude(home, script)


class StubSite:
	"""Just enough of the v1 API for the connector and the sign-in."""

	def __init__(self):
		self.requests, self.results, self.turns = [], [], []
		self.turn_state = "claimed"
		self.claim_errors = []
		self.pending_polls = 1
		self.failures = {}
		self.connects_before_errors = 0
		self.brain = {"online": False}
		self.disconnected = threading.Event()
		self.got_result = threading.Event()
		site = self

		class Handler(BaseHTTPRequestHandler):
			def log_message(self, *args):
				pass

			def _serve(self):
				size = int(self.headers.get("Content-Length") or 0)
				body = json.loads(self.rfile.read(size)) if size else None
				path = self.path[len(API_PREFIX) :]
				site.requests.append((path, body, dict(self.headers)))
				status, payload, headers = site.answer(path, body)
				data = json.dumps(payload).encode()
				self.send_response(status)
				for name, value in headers.items():
					self.send_header(name, value)
				self.send_header("Content-Length", str(len(data)))
				self.end_headers()
				self.wfile.write(data)

			do_GET = do_POST = _serve

		self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
		self.url = f"http://127.0.0.1:{self.server.server_port}"
		threading.Thread(target=self.server.serve_forever, daemon=True).start()

	def fail(self, path, *statuses):
		"""Answer the next requests to ``path`` with these HTTP statuses."""
		self.failures.setdefault(path, []).extend(statuses)

	def answer(self, path, body):
		def ok(data):
			return (200, {"data": data}, {})
		def error(status, code, **details):
			return (
					status, {"error": {"code": code, "message": code, "details": details}}, {},
				)  # fmt: skip
		if path == "/brains/connect" and self.connects_before_errors:
			self.connects_before_errors -= 1
		elif self.failures.get(path):
			return error(self.failures[path].pop(0), "planned_failure")
		if path == "/brains":
			return ok(self.brain)
		if path == "/auth/device/code":
			return ok({"device_code": "dev", "user_code": "AAAA-BBBB", "verification_uri": "u", "interval": 1, "expires_in": 60})
		if path == "/auth/device/token":
			if self.pending_polls:
				self.pending_polls -= 1
				return error(400, "authorization_pending")
			return ok({"api_key": "huf_sk_secret", "user": "me@example.com", "scopes": [], "expires_at": "x", "key_id": "k"})
		if path == "/brains/connect":
			return ok({"connector_id": "c1", "user": "me@example.com", "max_wait_seconds": 1})
		if path == "/brains/claim":
			if self.claim_errors:
				return error(409, "conflict", reason=self.claim_errors.pop(0))
			if self.turns:
				return ok({"turn": self.turns.pop(0)})
			if self.disconnected.wait(0.1):
				return error(409, "conflict", reason="disconnected")
			return ok({"turn": None})
		if path.endswith("/heartbeat"):
			return ok({"state": self.turn_state})
		if path.endswith("/result"):
			self.results.append(body)
			self.got_result.set()
			return ok({"outcome": "accepted"})
		if path == "/brains/disconnect":
			return ok({"disconnected": True})
		if path == "/redirect":
			return 302, {}, {"Location": self.url + API_PREFIX + "/stolen"}
		return error(404, "not_found")

	def paths(self):
		return [path for path, _body, _headers in self.requests]


@pytest.fixture
def site():
	stub = StubSite()
	yield stub
	stub.disconnected.set()
	stub.server.shutdown()
	stub.server.server_close()


@pytest.fixture
def turn():
	return {
		"turn_id": "t1",
		"claim": "claim-token-secret",
		"conversation_id": "CONV-1",
		"prompt": "secret prompt text",
		"instructions": "You are HERON, the secret agent.",
		"knowledge": "The secret fact is 42.",
		"session_id": "11111111-2222-4333-8444-555555555555",
		"resume": False,
		"model": "haiku",
		"timeout_seconds": 20,
	}


def wait_until(check, seconds=10):
	deadline = time.monotonic() + seconds
	while time.monotonic() < deadline:
		if check():
			return True
		time.sleep(0.05)
	return False
