"""Cross-process idempotency race test for POST /huf/api/v1/decisions/run.

Optional: needs a running site with at least two web workers (the lock lives in Redis, so two
gunicorn workers on one host contend exactly like two hosts sharing that Redis).

Env: HUF_RACE_BASE_URL (e.g. http://127.0.0.1:8190), HUF_RACE_HOST (Host header, the site name),
HUF_RACE_N (concurrent requests, default 12).

Run: bench --site <site> run-tests --app huf --module huf.ai.decision.tests.e2e.test_idempotency_race
The API key is created through the normal API key flow, never printed, and revoked on teardown.
"""

from __future__ import annotations

import json
import multiprocessing
import os
import unittest
import urllib.error
import urllib.request
import uuid
from collections import Counter

import frappe

from huf.ai.decision.tests.test_api import DecisionAPITestBase
from huf.huf.doctype.huf_api_key.huf_api_key import create_api_key, revoke_api_key

BASE = os.environ.get("HUF_RACE_BASE_URL", "").rstrip("/")
HOST = os.environ.get("HUF_RACE_HOST", "")
N = int(os.environ.get("HUF_RACE_N", "12"))


def _post(args):
	"""One REST POST from its own OS process; returns (status, replayed header, parsed body)."""
	secret, policy, key, state, barrier = args
	req = urllib.request.Request(f"{BASE}/huf/api/v1/decisions/run", method="POST")
	req.add_header("X-Huf-Api-Key", secret)
	req.add_header("Content-Type", "application/json")
	req.add_header("Idempotency-Key", key)
	if HOST:
		req.add_header("Host", HOST)
	data = json.dumps({"policy": policy, "state": state}).encode()
	barrier.wait(60)
	try:
		with urllib.request.urlopen(req, data=data, timeout=90) as r:
			return r.status, r.headers.get("Idempotent-Replayed"), r.read().decode()
	except urllib.error.HTTPError as e:
		return e.code, e.headers.get("Idempotent-Replayed"), e.read().decode()


def _error_code(raw: str) -> str | None:
	try:
		err = json.loads(raw).get("error") or {}
		return err.get("code") if isinstance(err, dict) else None
	except ValueError:
		return None


def _call_of(raw: str) -> str | None:
	body = json.loads(raw)
	return (body.get("data") or body).get("decision_call")


@unittest.skipUnless(BASE, "set HUF_RACE_BASE_URL to run the cross-process race test")
class TestIdempotencyRace(DecisionAPITestBase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.db.set_value("Decision Policy", cls.policy.name, "allow_api_access", 1)
		frappe.set_user(cls.admin_user)
		created = create_api_key(label=f"race-{uuid.uuid4().hex[:6]}", scopes=["decisions:run"])
		cls._secret = created.pop("raw_secret")
		cls._key_id = created["key_id"]
		frappe.set_user("Administrator")
		frappe.db.commit()  # the web workers must see the fixtures

	@classmethod
	def tearDownClass(cls):
		frappe.set_user(cls.admin_user)
		try:
			revoke_api_key(cls._key_id)
		finally:
			frappe.set_user("Administrator")
			frappe.db.commit()
			super().tearDownClass()

	def _fire(self, key: str, states: list[dict]) -> list[tuple]:
		ctx = multiprocessing.get_context("spawn")
		with ctx.Manager() as mgr:
			barrier = mgr.Barrier(len(states))
			jobs = [(self._secret, self.policy.name, key, s, barrier) for s in states]
			with ctx.Pool(len(states)) as pool:
				return pool.map(_post, jobs, chunksize=1)

	def _calls_for(self, key: str) -> list[str]:
		frappe.db.rollback()  # drop the stale snapshot so rows written by the workers are visible
		return frappe.get_all("Decision Call", filters={"idempotency_key": key}, pluck="name")

	def test_same_key_same_body_runs_once(self):
		key = f"race-same-{uuid.uuid4().hex}"
		out = self._fire(key, [{"x": 1}] * N)
		statuses = Counter(s for s, _, _ in out)
		self.assertNotIn(500, statuses, out)
		live = [o for o in out if o[0] == 200 and o[1] != "true"]
		replays = [o for o in out if o[0] == 200 and o[1] == "true"]
		in_progress = [o for o in out if o[0] == 409]
		self.assertEqual(len(live), 1, f"exactly one live run expected, got {statuses}")
		self.assertEqual(len(live) + len(replays) + len(in_progress), N, statuses)
		for o in in_progress:
			self.assertEqual(_error_code(o[2]), "idempotency_conflict", o[2][:200])
		calls = self._calls_for(key)
		self.assertEqual(len(calls), 1, calls)
		live_call = _call_of(live[0][2])
		self.assertEqual(calls[0], live_call)
		for o in replays:
			self.assertEqual(_call_of(o[2]), live_call)
		self._decision_call_names.extend(calls)
		self._last_report = dict(statuses=dict(statuses), live=len(live), replays=len(replays), in_progress=len(in_progress))
		print("same-body", self._last_report)

	def test_same_key_different_body_runs_once_rest_conflict(self):
		key = f"race-diff-{uuid.uuid4().hex}"
		out = self._fire(key, [{"x": i} for i in range(N)])
		statuses = Counter(s for s, _, _ in out)
		self.assertNotIn(500, statuses, out)
		live = [o for o in out if o[0] == 200 and o[1] != "true"]
		self.assertEqual(len(live), 1, statuses)
		rest = [o for o in out if o is not live[0]]
		for o in rest:
			self.assertEqual(o[0], 409, o[2][:200])
			self.assertEqual(_error_code(o[2]), "idempotency_conflict", o[2][:200])
		calls = self._calls_for(key)
		self.assertEqual(len(calls), 1, calls)
		self._decision_call_names.extend(calls)
		print("diff-body", dict(statuses))
