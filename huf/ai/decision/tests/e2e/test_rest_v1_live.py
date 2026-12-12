"""REST v1 decisions API with a real API key over HTTP.

Needs a running site. Env: HUF_E2E_SITE_URL, HUF_E2E_API_KEY (scopes decisions:read,
decisions:run), optional HUF_E2E_POLICY. HUF_E2E_PHASE=s0 accepts HTTP 501 stubs.
Plain unittest so it also runs without bench: python -m unittest <module>.
"""

from __future__ import annotations

import json
import os
import unittest
import urllib.error
import urllib.request

BASE = os.environ.get("HUF_E2E_SITE_URL", "").rstrip("/")
KEY = os.environ.get("HUF_E2E_API_KEY", "")
S0 = os.environ.get("HUF_E2E_PHASE") == "s0"


def _call(method: str, path: str, key: str | None = None, body: dict | None = None, headers: dict | None = None):
	req = urllib.request.Request(f"{BASE}/huf/api/v1{path}", method=method)
	if key:
		req.add_header("X-Huf-Api-Key", key)
	for k, v in (headers or {}).items():
		req.add_header(k, v)
	data = None
	if body is not None:
		req.add_header("Content-Type", "application/json")
		data = json.dumps(body).encode()
	try:
		with urllib.request.urlopen(req, data=data, timeout=30) as r:
			return r.status, r.read().decode()
	except urllib.error.HTTPError as e:
		return e.code, e.read().decode()


@unittest.skipUnless(BASE and KEY, "set HUF_E2E_SITE_URL and HUF_E2E_API_KEY")
class TestRestV1Live(unittest.TestCase):
	def _ok(self, status: int):
		self.assertTrue(200 <= status < 300 or (S0 and status == 501), f"unexpected status {status}")

	def test_missing_key_is_rejected(self):
		status, _ = _call("GET", "/decisions/policies")
		self.assertIn(status, (401, 403))

	def test_list_policies_and_models(self):
		for path in ("/decisions/policies", "/decisions/models", "/decisions/calls"):
			status, body = _call("GET", path, KEY)
			self._ok(status)
			self.assertNotIn(KEY, body)

	def test_run_is_idempotent(self):
		policy = os.environ.get("HUF_E2E_POLICY", "")
		if not policy and not S0:
			self.skipTest("set HUF_E2E_POLICY")
		hdr = {"Idempotency-Key": f"e2e-{os.getpid()}"}
		body = {"policy": policy or "none", "state": {"x": 1}}
		first = _call("POST", "/decisions/run", KEY, body, hdr)
		self._ok(first[0])
		if first[0] == 501:
			return
		second = _call("POST", "/decisions/run", KEY, body, hdr)
		self.assertEqual(first[1], second[1])
		self.assertNotIn(KEY, first[1])
