"""Keep polling the site for this user's turns and answer them with the local Claude."""

from __future__ import annotations

import platform
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from huf_cli import __version__, claude, retry
from huf_cli.api import ApiError, Client, NetworkError, quote
from huf_cli.local_state import LocalState
from huf_cli.terminal import clean_line

HEARTBEAT_SECONDS = 3
RESULT_RETRY_SECONDS = 60
FIRST_BACKOFF_SECONDS = 1
MAX_BACKOFF_SECONDS = 30
EARLY_ANSWER_SECONDS = 1
EARLY_ANSWER_PAUSE_SECONDS = 2
_STOP_REASONS = {
	"replaced": "Another connector took over for your account.",
	"disconnected": "The connector was disconnected.",
}


class ConnectorStopped(Exception):
	"""The connector ended on purpose; the message says why."""


class Connector:
	def __init__(self, client: Client, executable: str, parallel: int = 2, say=print, state=None):
		self.client = client
		self.executable = executable
		self.parallel = parallel
		self.say = say
		self.state = state or LocalState(client.site)
		self.stop = threading.Event()
		self.connector_id = ""
		self.registered = False
		self.signed_out = threading.Event()  # Claude lost its login while turns were being answered
		self.max_wait = 20

	def connect(self) -> None:
		status = claude.require_subscription(self.executable)
		answer = self.client.post(
			"/brains/connect",
			{
				"brain": "claude",
				"auth_method": status["authMethod"],
				"cli_version": claude.version(self.executable),
				"connector_version": __version__,
				"label": platform.node()[:100],
			},
		)
		self.connector_id = answer["connector_id"]
		self.max_wait = answer.get("max_wait_seconds") or self.max_wait
		self.registered = True
		self.state.connected()

	def retrying(self, error: Exception, delay: float) -> None:
		self.say(f"{str(error).rstrip('.')}. Trying again in {delay:.0f} s.")
		self.state.retrying(str(error), delay)

	def run(self) -> None:
		"""Serve turns until interrupted, disconnected or replaced, or until an error that will not pass."""
		retry.first_connect(self.connect, self.retrying, self.stop.wait)
		self.say(f"Connected to {self.client.site}. Waiting for turns; press Ctrl-C to stop.")
		slots = threading.Semaphore(self.parallel)
		pool = ThreadPoolExecutor(max_workers=self.parallel)
		backoff, waiting = FIRST_BACKOFF_SECONDS, False
		try:
			while not self.stop.is_set() and not self.signed_out.is_set():
				if not slots.acquire(timeout=1):
					continue
				turn, asked = None, time.monotonic()
				try:
					if not self.registered:
						self.connect()
					turn = self._claim()
					if waiting:
						self.state.connected()
					backoff, waiting = FIRST_BACKOFF_SECONDS, False
					if turn is None and self.registered and time.monotonic() - asked < EARLY_ANSWER_SECONDS:
						self.stop.wait(EARLY_ANSWER_PAUSE_SECONDS)  # a busy site answers at once instead of waiting
				except (ApiError, NetworkError, claude.ClaudeUnavailable) as exc:
					if not retry.is_transient(exc):
						raise
					delay = getattr(exc, "retry_after", 0) or backoff
					self.retrying(exc, delay)
					self.stop.wait(delay)
					backoff, waiting = min(backoff * 2, MAX_BACKOFF_SECONDS), True
				finally:
					if turn is None:
						slots.release()
				if turn is not None:
					pool.submit(self._serve, turn).add_done_callback(lambda _done: slots.release())
			if self.signed_out.is_set():
				raise claude.ClaudeSignedOut(
					"Claude is not signed in with a Claude subscription on this computer. "
					"Run `claude auth login`, then `huf connect claude`."
				)
		finally:
			self.stop.set()
			pool.shutdown(wait=True)
			try:
				self.client.post("/brains/disconnect", {"connector_id": self.connector_id}, timeout=5)
			except (ApiError, NetworkError):
				pass  # the site notices on its own shortly

	def _claim(self) -> dict | None:
		body = {"connector_id": self.connector_id, "wait": self.max_wait}
		try:
			return self.client.post("/brains/claim", body, timeout=self.max_wait + 15).get("turn")
		except ApiError as exc:
			reason = exc.details.get("reason")
			if reason == "expired":  # e.g. the computer was asleep
				self.registered = False
				return None
			if reason in _STOP_REASONS:
				raise ConnectorStopped(_STOP_REASONS[reason]) from None
			raise

	def _serve(self, turn: dict) -> None:
		path = f"/brains/turns/{quote(turn['turn_id'])}"
		started = time.monotonic()
		ended = threading.Event()  # set when the site no longer wants the answer
		finished = threading.Event()
		beats = threading.Thread(target=self._beat, args=(path, turn["claim"], ended, finished), daemon=True)
		beats.start()
		try:
			result = claude.run_turn(
				self.executable, self.client.site, turn, lambda: ended.is_set() or self.stop.is_set()
			)
		except Exception as exc:  # noqa: BLE001 - a failed turn must be reported, not left hanging
			result = {
				"status": "error",
				"error_code": claude.PROCESS_FAILED,
				"error": f"The connector failed: {type(exc).__name__}",
			}
		try:
			outcome = self._post_result(path, {**result, "claim": turn["claim"]})
		finally:
			finished.set()
		if result.get("error_code") == claude.AUTH_REQUIRED:
			self.signed_out.set()
		detail = f" ({result['error']})" if result["status"] == "error" else ""
		seconds = time.monotonic() - started
		self.say(clean_line(f"{turn['conversation_id']}: {result['status']} in {seconds:.1f} s, {outcome}{detail}"))

	def _beat(self, path: str, token: str, ended: threading.Event, finished: threading.Event) -> None:
		body = {"claim": token, "connector_id": self.connector_id}
		while not finished.wait(HEARTBEAT_SECONDS):
			try:
				if self.client.post(f"{path}/heartbeat", body, timeout=10).get("state") != "claimed":
					ended.set()
			except ApiError as exc:
				if exc.status == 404:
					ended.set()
			except NetworkError:
				pass  # the site gives up by itself when heartbeats stay away

	def _post_result(self, path: str, body: dict) -> str:
		give_up = time.monotonic() + RESULT_RETRY_SECONDS
		pause = 1.0
		while True:
			try:
				return self.client.post(f"{path}/result", body)["outcome"]
			except ApiError as exc:
				if exc.status != 429 and exc.status < 500:
					return f"not accepted: {exc}"
			except NetworkError:
				pass
			if time.monotonic() + pause > give_up:
				return "could not be delivered"
			time.sleep(pause)
			pause = min(pause * 2, 10)
