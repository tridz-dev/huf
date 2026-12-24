"""Start the connector when the user logs in to this Mac: one LaunchAgent per site, only when asked for."""

from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

from huf_cli.files import private_folder, safe_name

LAUNCHCTL = "/bin/launchctl"
LABEL_PREFIX = "com.huf.connector."
RESTART_SECONDS = 60
UNLOAD_SECONDS = 25  # launchd kills a job that has not ended after 20 s
MAX_LOG_BYTES = 1_000_000
_SYSTEM_PATH = ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]


class AtLoginError(Exception):
	"""Starting at login could not be turned on or off; the message says why."""


def supported() -> bool:
	return sys.platform == "darwin"


def require_supported() -> None:
	if not supported():
		raise AtLoginError(
			"Starting at login works on macOS only. On this system, let your own service manager run "
			"`huf connect claude`."
		)


def _folder() -> Path:
	return Path.home() / "Library" / "LaunchAgents"


def _label(site: str) -> str:
	return LABEL_PREFIX + safe_name(site)


def plist_path(site: str) -> Path:
	return _folder() / f"{_label(site)}.plist"


def log_path(site: str) -> Path:
	return Path.home() / ".local" / "state" / "huf" / f"{safe_name(site)}.log"


def _launchctl(*args: str) -> subprocess.CompletedProcess:
	try:
		return subprocess.run(
			[LAUNCHCTL, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30
		)
	except (OSError, subprocess.TimeoutExpired) as exc:
		raise AtLoginError(f"launchctl could not be run: {exc}") from None


def _domain() -> str:
	return f"gui/{os.getuid()}"


def _loaded(site: str) -> bool:
	return _launchctl("print", f"{_domain()}/{_label(site)}").returncode == 0


def _definition(site: str, claude: str, parallel: int) -> dict:
	"""The job. It names no key or other secret: the connector reads its sign-in from the private file."""
	node = shutil.which("node")  # some installs of Claude are a script that needs it
	folders = [os.path.dirname(os.path.abspath(path)) for path in (claude, node) if path]
	environment = {"PATH": os.pathsep.join(dict.fromkeys(folders + _SYSTEM_PATH))}
	if os.environ.get("CLAUDE_CONFIG_DIR"):  # where Claude keeps its login, if the user moved it
		environment["CLAUDE_CONFIG_DIR"] = os.environ["CLAUDE_CONFIG_DIR"]
	return {
		"Label": _label(site),
		"ProgramArguments": [
			sys.executable, "-m", "huf_cli", "connect", "claude",
			"--site", site, "--parallel", str(parallel), "--started-at-login",
		],
		"EnvironmentVariables": environment,
		"RunAtLoad": True,
		"KeepAlive": {"SuccessfulExit": False},
		"ThrottleInterval": RESTART_SECONDS,
		"StandardOutPath": str(log_path(site)),
		"StandardErrorPath": str(log_path(site)),
	}  # fmt: skip


def _unload(site: str) -> None:
	if not _loaded(site):
		return
	_launchctl("bootout", f"{_domain()}/{_label(site)}")
	deadline = time.monotonic() + UNLOAD_SECONDS
	while _loaded(site):  # the connector first stops its turns
		if time.monotonic() >= deadline:
			raise AtLoginError("The connector that starts at login did not stop. Please try again.")
		time.sleep(0.2)


def turn_on(site: str, claude: str, parallel: int) -> None:
	"""Install the job and start it now. Turning it on again replaces it."""
	require_supported()
	_unload(site)
	path, log = plist_path(site), log_path(site)
	try:
		private_folder(log.parent)
		os.close(os.open(log, os.O_CREAT | os.O_WRONLY, 0o600))  # launchd would make it readable by everyone
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_bytes(plistlib.dumps(_definition(site, claude, parallel)))
		path.chmod(0o600)
	except OSError as exc:
		raise AtLoginError(f"Starting at login could not be set up: {exc}") from None
	try:
		_launchctl("enable", f"{_domain()}/{_label(site)}")
		done = _launchctl("bootstrap", _domain(), str(path))
		if done.returncode:
			reason = done.stderr.strip() or f"launchctl ended with {done.returncode}"
			raise AtLoginError(f"macOS did not accept the connector as a login item: {reason}")
	except AtLoginError:
		path.unlink()
		raise


def turn_off(site: str) -> bool:
	"""Stop the job and remove it. Returns False when there was none."""
	require_supported()
	installed = plist_path(site).exists()
	_unload(site)
	plist_path(site).unlink(missing_ok=True)
	return installed


def is_on(site: str) -> bool:
	return supported() and plist_path(site).exists()


def sites() -> list[str]:
	"""Sites whose connector starts at login."""
	found = []
	for path in _folder().glob(f"{LABEL_PREFIX}*.plist") if supported() else ():
		try:
			arguments = plistlib.loads(path.read_bytes())["ProgramArguments"]
			found.append(arguments[arguments.index("--site") + 1])
		except (OSError, ValueError, KeyError, IndexError, plistlib.InvalidFileException):
			continue
	return found


def describe(site: str) -> str:
	if not supported():
		return "not available on this system"
	if not is_on(site):
		return "off"
	try:
		return "on" if _loaded(site) else "on, from the next login"
	except AtLoginError as exc:
		return f"on ({exc})"


def trim_log(site: str) -> None:
	"""Start the log over when it has grown large; launchd only ever appends."""
	try:
		if log_path(site).stat().st_size > MAX_LOG_BYTES:
			os.truncate(log_path(site), 0)
	except OSError:
		pass
