"""Shared fixtures for the execution-isolation suite (T01-PR5).

Run (no bench needed for the unit half; any interpreter with RestrictedPython):

	python -m unittest discover -s huf/ai/tests/isolation -t . -v

Every module is tagged ``isolation`` (see ``ISOLATION_TAG``). Bench/docker-dependent
tests use ``needs_bench`` / ``needs_docker`` and skip with an explicit reason.
No sleeps: process tests poll with a deadline (``wait_until``).
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

if "frappe" not in sys.modules:  # frappe-free unit mode (same convention as the sibling tests)
	from unittest.mock import MagicMock

	sys.modules["frappe"] = MagicMock()

ISOLATION_TAG = "isolation"
GUARD_SLACK_S = 30

_CHECKOUT_ROOT = os.path.dirname(
	os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
)
if os.path.isfile(os.path.join(_CHECKOUT_ROOT, "huf", "ai", "tools", "execution_sandbox.py")):
	_existing = os.environ.get("PYTHONPATH") or ""
	if _CHECKOUT_ROOT not in _existing.split(os.pathsep):
		os.environ["PYTHONPATH"] = _CHECKOUT_ROOT + os.pathsep + _existing

HAS_RESTRICTED_PYTHON = importlib.util.find_spec("RestrictedPython") is not None


def _bench_available() -> bool:
	try:
		import frappe

		return bool(
			getattr(frappe, "local", None) and getattr(frappe.local, "site", None) and not _is_mock(frappe)
		)
	except Exception:
		return False


def _is_mock(mod) -> bool:
	return type(mod).__name__ in ("MagicMock", "Mock")


def _docker_available() -> bool:
	if not shutil.which("docker"):
		return False
	try:
		return subprocess.run(["docker", "info"], capture_output=True, timeout=10).returncode == 0
	except Exception:
		return False


needs_restricted_python = unittest.skipUnless(HAS_RESTRICTED_PYTHON, "RestrictedPython not installed")
needs_bench = unittest.skipUnless(
	_bench_available(), "needs a live Frappe bench/site (frappe.local.site unset)"
)
needs_docker = unittest.skipUnless(_docker_available(), "docker daemon not available")
needs_posix = unittest.skipUnless(os.name == "posix", "POSIX-only process semantics")


def wait_until(predicate, timeout=10.0, interval=0.05):
	"""Poll ``predicate`` until truthy or ``timeout``; returns the final truthiness (no fixed sleeps)."""
	deadline = time.monotonic() + timeout
	while time.monotonic() < deadline:
		if predicate():
			return True
		threading.Event().wait(interval)
	return bool(predicate())


def pid_alive(pid: int) -> bool:
	try:
		os.kill(pid, 0)
	except ProcessLookupError:
		return False
	except PermissionError:
		return True
	# reap-less zombies still answer kill(0); treat them as dead
	try:
		with open(f"/proc/{pid}/stat") as fh:
			return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
	except OSError:
		return True


def default_limits(**overrides):
	limits = {"max_wall_time_s": 20, "max_cpu_seconds": 60, "max_memory_mb": 0, "max_output_bytes": 65536}
	limits.update(overrides)
	return limits


class SandboxCase(unittest.TestCase):
	"""Base case: temp tenants + a guarded ``run`` that fails loudly instead of hanging."""

	tags = (ISOLATION_TAG,)

	def setUp(self):
		from huf.ai.tools import execution_sandbox as sandbox

		self.sandbox = sandbox
		self._dirs = []

	def tearDown(self):
		for d in self._dirs:
			shutil.rmtree(d, ignore_errors=True)

	def tenant_dir(self, prefix="huf-iso-tenant-"):
		d = tempfile.mkdtemp(prefix=prefix)
		self._dirs.append(d)
		return d

	def run_guarded(self, code, limits=None, scratch_dir=None, **kwargs):
		limits = limits or default_limits()
		box = {}

		def _target():
			try:
				box["result"] = self.sandbox.run_sandboxed(code, limits, scratch_dir, **kwargs)
			except BaseException as exc:
				box["error"] = exc

		wall = int(limits.get("max_wall_time_s") or self.sandbox.DEFAULT_WALL_TIME_S)
		t = threading.Thread(target=_target, daemon=True, name="huf-iso-guard")
		t.start()
		t.join(wall + GUARD_SLACK_S)
		if t.is_alive():
			self.fail(f"sandbox did not terminate within {wall + GUARD_SLACK_S}s")
		if "error" in box:
			raise box["error"]
		return box["result"]
