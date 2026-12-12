# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""Multi-process tests for the per-user active Agent run cap of the capability gateway.

``test_run_cap_concurrency`` races threads of one process. Production runs several gunicorn and
worker processes, so this module races separate OS processes: each one initialises frappe on its own,
waits on a file barrier, and calls ``reserve_agent_run`` for the same user at the same moment. Only
the shared redis (the bench cache) can serialise them.

bench --site <site> run-tests --app huf --module huf.ai.external.tests.test_run_cap_multiprocess
Environment: CAP_MP_ROUNDS (default 3) rounds per race, CAP_MP_PROCS (default 12) processes per race.
The module is skipped when subprocesses cannot be spawned.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.external import limits

CAP = 3
PROCS = int(os.environ.get("CAP_MP_PROCS", "12"))
ROUNDS = int(os.environ.get("CAP_MP_ROUNDS", "3"))
USER = "cap-mp-a@example.com"
OTHER = "cap-mp-b@example.com"
START_TIMEOUT = 180
RUN_TIMEOUT = 120
REFUSED = "Too many agent runs"

# argv: site sites_path barrier_dir index op user cap [token]; prints one JSON line.
_WORKER = r"""
import json, os, sys, time
site, sites_path, barrier, idx, op, user, cap = sys.argv[1:8]
token = sys.argv[8] if len(sys.argv) > 8 else None
import frappe
frappe.init(site=site, sites_path=sites_path)
frappe.connect()
frappe.conf["huf_mcp_max_active_agent_runs_per_user"] = int(cap)
from huf.ai.external import limits
from huf.ai.external.capabilities import CapabilityError
open(os.path.join(barrier, "ready-" + idx), "w").close()
go = os.path.join(barrier, "go")
deadline = time.time() + 180
while not os.path.exists(go) and time.time() < deadline:
    time.sleep(0.001)
out = {"idx": idx, "pid": os.getpid()}
try:
    if op == "reserve":
        out["token"] = limits.reserve_agent_run(user)
    else:
        limits.release_agent_run(user, token)
        out["released"] = True
except CapabilityError as e:
    out["error"] = e.code
    out["message"] = str(e)
except Exception as e:
    out["error"] = type(e).__name__
    out["message"] = str(e)
print("RESULT " + json.dumps(out))
frappe.destroy()
"""


def _spawn(site, sites_path, barrier, idx, op, user, token=None):
	argv = [sys.executable, "-c", _WORKER, site, sites_path, barrier, str(idx), op, user, str(CAP)]
	if token:
		argv.append(token)
	return subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)  # noqa: S603


def _collect(procs, barrier):
	"""Release all started processes together, then gather their JSON results."""
	deadline = time.time() + START_TIMEOUT
	while time.time() < deadline:
		if len([f for f in os.listdir(barrier) if f.startswith("ready-")]) == len(procs):
			break
		if any(p.poll() not in (None, 0) for p in procs):
			break
		time.sleep(0.05)
	open(os.path.join(barrier, "go"), "w").close()
	results = []
	for p in procs:
		try:
			out, err = p.communicate(timeout=RUN_TIMEOUT)
		except subprocess.TimeoutExpired:
			p.kill()
			out, err = p.communicate()
		lines = [ln for ln in out.splitlines() if ln.startswith("RESULT ")]
		if not lines:
			raise AssertionError(f"worker produced no result (rc={p.returncode}): {err[-1500:]}")  # noqa: TRY003
		results.append(json.loads(lines[-1][len("RESULT ") :]))
	return results


def _can_spawn() -> bool:
	try:
		return subprocess.run([sys.executable, "-c", "pass"], timeout=60, capture_output=True).returncode == 0  # noqa: S603
	except (OSError, subprocess.SubprocessError):
		return False


class TestRunCapMultiprocess(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not _can_spawn():
			raise unittest.SkipTest("cannot spawn subprocesses here")  # noqa: TRY003

	def setUp(self):
		self.site, self.sites_path = frappe.local.site, os.path.abspath(frappe.local.sites_path)
		self._conf_patch = frappe.conf.get("huf_mcp_max_active_agent_runs_per_user")
		frappe.conf["huf_mcp_max_active_agent_runs_per_user"] = CAP
		self.addCleanup(self._restore_conf)
		self._clear()
		self.addCleanup(self._clear)

	def _restore_conf(self):
		if self._conf_patch is None:
			frappe.conf.pop("huf_mcp_max_active_agent_runs_per_user", None)
		else:
			frappe.conf["huf_mcp_max_active_agent_runs_per_user"] = self._conf_patch

	def _clear(self):
		for u in (USER, OTHER):
			frappe.cache.delete(limits._slot(u))

	def _wave(self, op, user, count, tokens=None):
		with tempfile.TemporaryDirectory(prefix="cap-mp-") as barrier:
			procs = [
				_spawn(self.site, self.sites_path, barrier, i, op, user, tokens[i] if tokens else None)
				for i in range(count)
			]
			return _collect(procs, barrier)

	def _reserve_burst(self, user=USER, count=PROCS):
		res = self._wave("reserve", user, count)
		ok = [r["token"] for r in res if "token" in r]
		refused = [r for r in res if r.get("error") == "too_many_active_runs"]
		for r in refused:
			self.assertIn(REFUSED, r["message"], "refusal came from a lock timeout, not from the cap")
		other = [r for r in res if "token" not in r and r not in refused]
		self.assertEqual(other, [], f"unexpected worker errors: {other}")
		self.assertEqual(len(set(r["pid"] for r in res)), count, "workers must be separate processes")
		return ok

	def test_exactly_cap_succeed_across_processes(self):
		per_round = []
		for _ in range(ROUNDS):
			self._clear()
			per_round.append(len(self._reserve_burst()))
		print(f"CAP_MP cap={CAP} procs={PROCS} rounds={ROUNDS} successes_per_round={per_round}")
		self.assertEqual(per_round, [CAP] * ROUNDS)

	def test_release_in_another_process_frees_slots(self):
		tokens = self._reserve_burst()
		self.assertEqual(len(tokens), CAP)
		self.assertEqual(len(self._reserve_burst(count=4)), 0)
		# Each reservation is released by a process that did not take it.
		self._wave("release", USER, 1, tokens[:1])
		self.assertEqual(len(self._reserve_burst()), 1, "one released slot admits exactly one caller")
		self._wave("release", USER, 2, tokens[1:])
		self.assertEqual(len(self._reserve_burst()), 2)

	def test_other_users_are_unaffected(self):
		self.assertEqual(len(self._reserve_burst(USER)), CAP)
		self.assertEqual(len(self._reserve_burst(OTHER)), CAP)
