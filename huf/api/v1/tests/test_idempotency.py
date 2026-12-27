"""Shared Idempotency-Key handling: replay, conflict, scoping, race, failures and the decorator."""

import contextlib
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import frappe

from huf.api import idempotency
from huf.api.idempotency import (
	IdempotencyConflictError,
	InvalidIdempotencyKeyError,
	idempotent,
	run_idempotent,
)
from huf.api.v1.responses import take_response_headers


class FakeCache:
	"""In-memory stand-in for ``frappe.cache`` with real mutual exclusion per lock name."""

	def __init__(self):
		self.data = {}
		self.locks = {}
		self.guard = threading.Lock()

	def lock(self, name, timeout=None, blocking_timeout=None):
		with self.guard:
			inner = self.locks.setdefault(name, threading.Lock())
		return _Lock(inner, blocking_timeout)

	def get_value(self, key):
		return self.data.get(key)

	def set_value(self, key, value, expires_in_sec=None):
		self.data[key] = value


class _Lock:
	def __init__(self, inner, wait):
		self.inner, self.wait = inner, wait

	def acquire(self):
		return self.inner.acquire(timeout=self.wait or 5)

	def release(self):
		self.inner.release()


_MISSING = object()


@contextlib.contextmanager
def local_attrs(**attrs):
	"""Set attributes on ``frappe.local`` for a block and restore them (the object has no stored attribute to patch)."""
	old = {key: getattr(frappe.local, key, _MISSING) for key in attrs}
	for key, value in attrs.items():
		setattr(frappe.local, key, value)
	try:
		yield
	finally:
		for key, value in old.items():
			if value is _MISSING:
				try:
					delattr(frappe.local, key)
				except AttributeError:
					pass
			else:
				setattr(frappe.local, key, value)


def _run(cache, fn, key="k1", body=None, user="a@example.com", credential="", route="r", **kw):
	return run_idempotent(user=user, credential=credential, route=route, key=key, body=body or {"x": 1}, fn=fn, **kw)


class _CacheCase(unittest.TestCase):
	"""Patches ``frappe.cache`` once per test (threads in a test must not patch it themselves)."""

	def setUp(self):
		self.cache = FakeCache()
		patcher = mock.patch.object(frappe, "cache", self.cache, create=True)
		patcher.start()
		self.addCleanup(patcher.stop)
		self.calls = []
		take_response_headers()

	def fn(self, result=None):
		def run():
			self.calls.append(1)
			return result if result is not None else {"success": True, "n": len(self.calls)}

		return run


class TestRunIdempotent(_CacheCase):
	def test_same_key_and_body_runs_once_and_replays(self):
		first = _run(self.cache, self.fn())
		second = _run(self.cache, self.fn())
		self.assertEqual(len(self.calls), 1)
		self.assertNotIn("idempotent_replay", first)
		self.assertEqual(second, {**first, "idempotent_replay": True})

	def test_replay_on_v1_adds_the_replayed_header(self):
		_run(self.cache, self.fn(), replay_header=True)
		self.assertEqual(take_response_headers(), {})
		_run(self.cache, self.fn(), replay_header=True)
		self.assertEqual(take_response_headers(), {"Idempotent-Replayed": "true"})

	def test_same_key_different_body_is_a_conflict_and_runs_nothing(self):
		_run(self.cache, self.fn())
		with self.assertRaises(IdempotencyConflictError) as err:
			_run(self.cache, self.fn(), body={"x": 2})
		self.assertEqual((err.exception.status_code, err.exception.http_status_code, err.exception.code), (409, 409, "idempotency_conflict"))
		self.assertIsInstance(err.exception, frappe.ValidationError)
		self.assertEqual(len(self.calls), 1)

	def test_key_is_scoped_to_user_credential_and_route(self):
		_run(self.cache, self.fn())
		_run(self.cache, self.fn(), user="b@example.com")
		_run(self.cache, self.fn(), credential="other-key")
		_run(self.cache, self.fn(), route="other-route")
		self.assertEqual(len(self.calls), 4)

	def test_failures_and_exceptions_are_not_stored(self):
		for result in ({"success": False, "error": "x"}, {"error": {"code": "x"}}, {"status": "refused"}):
			self.calls.clear()
			self.cache.data.clear()
			_run(self.cache, self.fn(result))
			_run(self.cache, self.fn(result))
			self.assertEqual(len(self.calls), 2, result)

		def boom():
			self.calls.append(1)
			raise frappe.ValidationError("no")

		self.calls.clear()
		self.cache.data.clear()
		for _ in range(2):
			with self.assertRaises(frappe.ValidationError):
				_run(self.cache, boom)
		self.assertEqual(len(self.calls), 2)
		_run(self.cache, self.fn())  # the key is still usable after failures
		self.assertEqual(len(self.calls), 3)

	def test_concurrent_duplicates_run_once(self):
		results, errors = [], []

		def slow():
			self.calls.append(1)
			time.sleep(0.3)
			return {"success": True, "id": "once"}

		def worker():
			try:
				results.append(_run(self.cache, slow))
			except Exception as exc:  # pragma: no cover - reported below
				errors.append(exc)

		threads = [threading.Thread(target=worker) for _ in range(4)]
		for t in threads:
			t.start()
		for t in threads:
			t.join()
		self.assertEqual(errors, [])
		self.assertEqual(len(self.calls), 1)
		self.assertEqual(len(results), 4)
		self.assertEqual(sum(1 for r in results if r.get("idempotent_replay")), 3)
		self.assertTrue(all(r["id"] == "once" for r in results))

	def test_lock_not_acquired_is_a_conflict(self):
		busy = mock.MagicMock(**{"acquire.return_value": False})
		with mock.patch.object(self.cache, "lock", return_value=busy), self.assertRaises(IdempotencyConflictError):
			_run(self.cache, self.fn())
		self.assertEqual(self.calls, [])

	def test_non_dict_result_is_replayed_as_is(self):
		_run(self.cache, self.fn([1, 2]))
		self.assertEqual(_run(self.cache, self.fn([9])), [1, 2])


class TestReadKey(unittest.TestCase):
	def test_header_wins_over_argument_and_strips(self):
		req = SimpleNamespace(headers={"Idempotency-Key": "  from-header "})
		with local_attrs(request=req):
			self.assertEqual(idempotency.read_key({"idempotency_key": "from-arg"}), "from-header")

	def test_argument_and_absent(self):
		with local_attrs(request=None):
			self.assertEqual(idempotency.read_key({"idempotency_key": "abc"}), "abc")
			self.assertIsNone(idempotency.read_key({}))
			self.assertIsNone(idempotency.read_key({"idempotency_key": "  "}))

	def test_overlong_key_is_rejected(self):
		with local_attrs(request=None):
			with self.assertRaises(InvalidIdempotencyKeyError):
				idempotency.read_key({"idempotency_key": "x" * 201})
			self.assertEqual(idempotency.read_key({"idempotency_key": "x" * 200}), "x" * 200)


class TestDecorator(_CacheCase):
	def setUp(self):
		super().setUp()
		stack = contextlib.ExitStack()
		stack.enter_context(local_attrs(request=None, form_dict=frappe._dict(), session=frappe._dict(user="a@example.com")))
		self.addCleanup(stack.close)

		@idempotent()
		def create(name=None, qty=1):
			self.calls.append((name, qty))
			return {"success": True, "name": name}

		self.create = create

	def _as(self, user):
		frappe.local.session = frappe._dict(user=user)

	def test_no_key_runs_every_time(self):
		self.create(name="a")
		self.create(name="a")
		self.assertEqual(len(self.calls), 2)

	def test_key_argument_is_consumed_and_replays(self):
		first = self.create(name="a", idempotency_key="k")
		second = self.create(name="a", idempotency_key="k")
		self.assertEqual(self.calls, [("a", 1)])
		self.assertTrue(second["idempotent_replay"])
		self.assertEqual(first["name"], "a")

	def test_key_only_in_the_request_form_is_honoured_and_removed(self):
		# over HTTP, Frappe drops arguments the function does not declare, so only the form still has the key
		for _ in range(2):
			frappe.local.form_dict["idempotency_key"] = "k"
			result = self.create(name="a")
			self.assertNotIn("idempotency_key", frappe.local.form_dict)
		self.assertTrue(result["idempotent_replay"])
		self.assertEqual(len(self.calls), 1)

	def test_key_header_replays(self):
		with local_attrs(request=SimpleNamespace(headers={"Idempotency-Key": "hk"})):
			self.create(name="a")
			second = self.create(name="a")
		self.assertTrue(second["idempotent_replay"])
		self.assertEqual(len(self.calls), 1)

	def test_different_arguments_conflict(self):
		self.create(name="a", idempotency_key="k")
		with self.assertRaises(IdempotencyConflictError):
			self.create(name="b", idempotency_key="k")
		self.assertEqual(len(self.calls), 1)

	def test_other_user_does_not_collide(self):
		self.create(name="a", idempotency_key="k")
		self._as("b@example.com")
		self.create(name="a", idempotency_key="k")
		self.assertEqual(len(self.calls), 2)

	def test_other_credential_does_not_collide(self):
		self.create(name="a", idempotency_key="k")
		with local_attrs(request=SimpleNamespace(headers={"Authorization": "token abc:def"})):
			self.create(name="a", idempotency_key="k")
		self.assertEqual(len(self.calls), 2)

	def test_store_gets_a_claim_scoped_to_user_credential_and_route_and_the_body_hash(self):
		claims = []

		def store(claim, route, kwargs, request_hash, fn):
			claims.append((claim, route, request_hash, kwargs.get("to")))
			return fn()

		@idempotent(route="m.send", store=store)
		def send(gateway_name=None, to=None):
			return {"success": True}

		send(gateway_name="GW", to="1555", idempotency_key="k")
		send(gateway_name="GW", to="1555", idempotency_key="k")
		self._as("b@example.com")
		send(gateway_name="GW", to="1555", idempotency_key="k")
		send(gateway_name="GW", to="1666", idempotency_key="k")
		with local_attrs(request=SimpleNamespace(headers={"X-Huf-Api-Key": "huf_sk_abc"})):
			send(gateway_name="GW", to="1555", idempotency_key="k")
		self.assertEqual(claims[0], claims[1])  # same user, credential and body: the same claim and hash
		self.assertNotEqual(claims[0][0], claims[2][0])  # other user
		self.assertEqual(claims[2][0], claims[3][0])  # a different body is caught by the request hash, not the claim
		self.assertNotEqual(claims[2][2], claims[3][2])
		self.assertNotEqual(claims[2][0], claims[4][0])  # other credential
		self.assertEqual(len(claims[0][0]), 64)
		self.assertEqual(claims[0][1], "m.send")

	def test_store_is_not_used_without_a_key(self):
		store = mock.MagicMock()

		@idempotent(store=store)
		def send(to=None):
			return {"success": True}

		send(to="1")
		store.assert_not_called()
