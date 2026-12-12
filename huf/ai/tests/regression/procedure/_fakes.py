# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Shared fakes for the procedure regression suite (pure: no site, no redis, no network)."""

from __future__ import annotations

import socket
import types

import frappe
from huf.ai.procedure import lock as lock_mod


def block_network(monkeypatch) -> None:
	"""Make any accidental socket use fail loudly."""

	def _boom(*_a, **_k):
		raise AssertionError("network access attempted in a pure regression test")

	monkeypatch.setattr(socket, "create_connection", _boom)
	monkeypatch.setattr(socket, "getaddrinfo", _boom)


class FakeClock:
	def __init__(self, now: float = 1000.0):
		self.now = now

	def advance(self, seconds: float) -> None:
		self.now += seconds


class FakeCache:
	"""Redis-like double with real nx/ex/expiry semantics and the two lease Lua scripts."""

	def __init__(self, clock: FakeClock | None = None):
		self.clock = clock or FakeClock()
		self._data: dict[str, tuple[str, float | None]] = {}
		self.fail_eval = False

	def _live(self, key):
		item = self._data.get(key)
		if item is None:
			return None
		if item[1] is not None and item[1] <= self.clock.now:
			del self._data[key]
			return None
		return item

	def set(self, key, value, ex=None, nx=False):
		if nx and self._live(key) is not None:
			return False
		self._data[key] = (str(value), self.clock.now + ex if ex else None)
		return True

	def get(self, key):
		item = self._live(key)
		return None if item is None else item[0]

	def delete(self, key):
		self._data.pop(key, None)

	def ttl(self, key):
		item = self._live(key)
		if item is None:
			return -2
		return -1 if item[1] is None else item[1] - self.clock.now

	def eval(self, script, numkeys, key, *args):
		if self.fail_eval:
			raise OSError("redis down")
		item = self._live(key)
		if item is None or item[0] != str(args[0]):
			return 0
		if script == lock_mod._RENEW_LEASE:
			self._data[key] = (item[0], self.clock.now + int(args[1]))
			return 1
		if script == lock_mod._RELEASE_LEASE:
			del self._data[key]
			return 1
		raise AssertionError("unknown lua script")


class QuietLogger:
	def __getattr__(self, _name):
		return lambda *a, **k: None


def install_cache(monkeypatch, cache: FakeCache | None = None) -> FakeCache:
	cache = cache or FakeCache()
	monkeypatch.setattr(frappe, "cache", lambda: cache)
	monkeypatch.setattr(frappe, "logger", lambda *a, **k: QuietLogger())
	return cache


def install_db(monkeypatch, **methods) -> types.SimpleNamespace:
	db = types.SimpleNamespace(**methods)
	monkeypatch.setattr(frappe, "db", db, raising=False)
	return db


def install_session(monkeypatch, user: str, roles: list[str]) -> None:
	monkeypatch.setattr(frappe, "session", types.SimpleNamespace(user=user), raising=False)
	monkeypatch.setattr(frappe, "get_roles", lambda *a, **k: list(roles))


class ThrowError(Exception):
	pass


def install_throw(monkeypatch) -> None:
	"""frappe.throw without a site: raise the requested exc class (or ThrowError)."""

	def _throw(msg, exc=None, **_k):
		raise (exc if isinstance(exc, type) else ThrowError)(msg)

	monkeypatch.setattr(frappe, "throw", _throw)
	monkeypatch.setattr(frappe, "_", lambda m, *a, **k: m, raising=False)
