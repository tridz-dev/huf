"""F3: the run_agent_sync limiter must not be bypassable by spoofing X-Forwarded-For.

Runs the real ``frappe.rate_limiter.rate_limit`` against an in-memory cache.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai.agent.rate_limits import run_agent_rate_limit


class _FakeCache:
	def __init__(self):
		self.d = {}

	def make_key(self, k):
		return k.encode() if isinstance(k, str) else k

	def set(self, k, v, ex=None, nx=False):
		if nx and k in self.d:
			return
		self.d[k] = v

	def incrby(self, k, n):
		self.d[k] = self.d.get(k, 0) + n
		return self.d[k]


@run_agent_rate_limit
def _endpoint(agent_name=None):
	return "ok"


class TestRunAgentRateLimit(unittest.TestCase):
	def _hammer(self, user, n=30):
		cache = _FakeCache()
		blocked = 0
		for i in range(n):
			local = SimpleNamespace(request_ip=f"10.0.0.{i}")  # spoofed XFF: new IP each call
			with (
				patch.object(frappe, "request", SimpleNamespace(method="POST"), create=True),
				patch.object(frappe, "cache", cache, create=True),
				patch.object(frappe, "local", local, create=True),
				patch.object(frappe, "session", SimpleNamespace(user=user), create=True),
				patch.object(frappe, "form_dict", {"agent_name": "A"}, create=True),
				patch.object(frappe, "throw", _throw, create=True),
			):
				try:
					_endpoint(agent_name="A")
				except _Limited:
					blocked += 1
		return blocked

	def test_authenticated_user_cannot_bypass_with_rotating_ip(self):
		self.assertEqual(self._hammer("u@example.com"), 10)

	def test_guest_is_still_ip_limited(self):
		self.assertEqual(self._hammer("Guest", n=10), 0)


class _Limited(Exception):
	pass


def _throw(msg, exc=None, *a, **k):
	raise _Limited(msg)
