"""What the connector on this computer is doing, for ``huf status``.

A connector holds a shared lock while it runs. The system drops the lock when the process ends, however
it ends, so a record left behind by a killed connector is never shown as connected.
"""

from __future__ import annotations

import fcntl
import json
import os
import time
import uuid
from pathlib import Path

from huf_cli import __version__
from huf_cli.files import private_folder, safe_name, write_private_json


def _folder() -> Path:
	return Path.home() / ".local" / "state" / "huf"


def _path(site: str, suffix: str) -> Path:
	return _folder() / f"{safe_name(site)}.{suffix}"


def _read(path: Path) -> dict:
	try:
		record = json.loads(path.read_text())
	except (OSError, ValueError):
		return {}
	return record if isinstance(record, dict) else {}


def is_running(site: str) -> bool:
	try:
		with open(_path(site, "lock")) as stream:
			fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
	except BlockingIOError:
		return True
	except OSError:
		return False
	return False


def running_sites() -> list[str]:
	sites = [_read(path).get("site") for path in _folder().glob("*.json")]
	return [site for site in sites if isinstance(site, str) and is_running(site)]


class LocalState:
	"""The record of one connector. Failing to write it never stops the connector."""

	def __init__(self, site: str):
		self.site = site
		self.path = _path(site, "json")
		self._token = uuid.uuid4().hex
		self._lock = None

	def start(self) -> None:
		already_running = is_running(self.site)
		try:
			private_folder(self.path.parent)
			self._lock = open(_path(self.site, "lock"), "w")
			fcntl.flock(self._lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
		except OSError:
			pass
		if not already_running:  # the record belongs to the running connector until this one replaces it
			self._write("starting")

	def connected(self) -> None:
		self._write("connected")

	def retrying(self, reason: str, delay: float) -> None:
		self._update("retrying", reason=reason, next_attempt_at=time.time() + delay)

	def stopped(self, reason: str, needs_sign_in: bool = False) -> None:
		self._update("stopped", reason=reason, needs_sign_in=needs_sign_in)

	def close(self) -> None:
		if self._lock:
			self._lock.close()
			self._lock = None

	def _update(self, state: str, **details) -> None:
		if _read(self.path).get("token") == self._token:  # else a newer connector has taken over
			self._write(state, **details)

	def _write(self, state: str, **details) -> None:
		record = {
			"site": self.site,
			"token": self._token,
			"pid": os.getpid(),
			"version": __version__,
			"state": state,
			"since": time.time(),
			**details,
		}
		try:
			write_private_json(self.path, record)
		except OSError:
			pass


def _clock(timestamp: float) -> str:
	return time.strftime("%H:%M:%S", time.localtime(timestamp))


def describe(site: str) -> str:
	"""One line about the connector for ``site`` on this computer."""
	record = _read(_path(site, "json"))
	state, reason = record.get("state"), record.get("reason")
	if state == "stopped":
		return f"stopped{' (needs sign-in)' if record.get('needs_sign_in') else ''}: {reason}"
	if not is_running(site):
		return "stopped: it ended without a message." if record else "not running"
	if state == "connected":
		return "connected since " + time.strftime("%Y-%m-%d %H:%M", time.localtime(record["since"]))
	if state == "retrying":
		return f"retrying: {str(reason).rstrip('.')}. Next attempt at {_clock(record['next_attempt_at'])}"
	return "starting"
