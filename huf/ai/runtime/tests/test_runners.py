"""Runner registry, scoped credentials, heartbeat (T01-PR7).

Pure unit tests need no site; ``TestRunnerIntegration`` needs a bench."""

import ast
import inspect
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai.runtime import runners as rn

PATH = "/api/method/huf.api.runner.heartbeat"


class TestPrimitives(unittest.TestCase):
	def test_token_shape_and_verifier(self):
		tid, secret, verifier = rn.new_token()
		self.assertTrue(tid.startswith("hrt_"))
		self.assertEqual(verifier, rn.hash_secret(secret))
		self.assertNotIn(secret, verifier)
		self.assertGreaterEqual(len(secret), 40)

	def test_signature_binds_every_part(self):
		base = ("v", "POST", PATH, 100, "nonce-12345", b"{}")
		sig = rn.sign_request(*base)
		for i, alt in enumerate(["x", "GET", PATH + "x", 101, "nonce-99999", b"{ }"]):
			args = list(base)
			args[i] = alt
			self.assertNotEqual(sig, rn.sign_request(*args), f"part {i} not bound")

	def test_client_headers_verify_against_hashed_secret(self):
		tid, secret, verifier = rn.new_token()
		h = rn.client_headers(f"{tid}.{secret}", "POST", PATH, b"body", ts=123, nonce="abcdefgh1")
		self.assertEqual(h[rn.HEADER_SIG], rn.sign_request(verifier, "POST", PATH, 123, "abcdefgh1", b"body"))
		self.assertEqual(h[rn.HEADER_TOKEN], tid)

	def test_memory_replay_cache(self):
		c = rn.MemoryReplayCache()
		self.assertTrue(c.add("a", 10))
		self.assertFalse(c.add("a", 10))
		self.assertTrue(c.add("b", 10))

	def test_runner_manage_capability_admin_only(self):
		from huf.permissions import CAPABILITIES, DEFAULT_ROLE_CAPABILITIES

		self.assertIn("runner.manage", CAPABILITIES)
		self.assertIn("runner.manage", DEFAULT_ROLE_CAPABILITIES["Huf Admin"])
		for role, caps in DEFAULT_ROLE_CAPABILITIES.items():
			if role != "Huf Admin":
				self.assertNotIn("runner.manage", caps, role)

	def test_only_runner_endpoints_are_guest(self):
		import huf.api.runner as api

		src = inspect.getsource(api)
		guest = {
			n.name
			for n in ast.walk(ast.parse(src))
			if isinstance(n, ast.FunctionDef)
			and any("allow_guest=True" in ast.unparse(d) for d in n.decorator_list)
		}
		self.assertEqual(
			guest,
			{
				"register",
				"heartbeat",
				"describe",
				"claim_job",
				"renew_lease",
				"lease_state",
				"post_events",
				"request_tool",
				"checkpoint",
				"lease_credential",
				"model_completion",
				"model_stream",
				"complete",
			},
		)

	def test_no_endpoint_accepts_user_identity(self):
		import huf.api.runner as api

		for fn in (api.register, api.heartbeat, api.describe):
			params = set(inspect.signature(fn).parameters)
			self.assertFalse(params & {"user", "owner", "user_id", "runner", "pool"}, fn.__name__)


class TestRunnerIntegration(unittest.TestCase):
	"""Needs a bench: real doctypes, auth, heartbeat throttling, sweep, permissions."""

	@classmethod
	def setUpClass(cls):
		frappe.set_user("Administrator")

	def setUp(self):
		frappe.set_user("Administrator")
		rn.set_replay_cache(rn.MemoryReplayCache())
		self.addCleanup(rn.set_replay_cache, None)
		self.pool = self._pool("t-rpool", caps=["gpu"])
		self.other = self._pool("t-rpool-2")
		out = rn.create_runner("t-runner", self.pool)
		self.token, self.token_id, self.runner = out["token"], out["token_id"], out["runner"]

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _pool(self, name, caps=()):
		return (
			frappe.get_doc(
				{
					"doctype": "Runtime Pool",
					"pool_name": name,
					"queue_name": "huf-" + name,
					"required_capabilities": [{"capability": c} for c in caps],
				}
			)
			.insert()
			.name
		)

	def _auth(self, token=None, body=b"", method="POST", path=PATH, **over):
		h = rn.client_headers(token or self.token, method, path, body)
		h.update(over)
		return rn.authenticate(
			h[rn.HEADER_TOKEN], h[rn.HEADER_TS], h[rn.HEADER_NONCE], h[rn.HEADER_SIG], method, path, body
		)

	def test_secret_never_stored(self):
		secret = self.token.split(".", 1)[1]
		row = frappe.db.get_value("Runner Token", self.token_id, "*", as_dict=True)
		self.assertNotIn(secret, " ".join(str(v) for v in row.values()))
		self.assertNotEqual(row.token_hash, rn.hash_secret(secret))
		self.assertEqual(rn.unwrap_verifier(row.token_hash, row.token_id, rn._pepper()), rn.hash_secret(secret))
		self.assertEqual(row.pool, self.pool)

	def test_auth_ok_returns_pool_scope(self):
		ctx = self._auth()
		self.assertEqual((ctx.runner, ctx.pool), (self.runner, self.pool))

	def test_replay_rejected(self):
		h = rn.client_headers(self.token, "POST", PATH)
		args = (h[rn.HEADER_TOKEN], h[rn.HEADER_TS], h[rn.HEADER_NONCE], h[rn.HEADER_SIG], "POST", PATH)
		rn.authenticate(*args)
		with self.assertRaises(frappe.AuthenticationError):
			rn.authenticate(*args)

	def test_tamper_body_path_method_and_stale_clock(self):
		h = rn.client_headers(self.token, "POST", PATH, b"a")
		a = (h[rn.HEADER_TOKEN], h[rn.HEADER_TS], h[rn.HEADER_NONCE], h[rn.HEADER_SIG])
		for kw in ({"body": b"b"}, {"path": PATH + "2"}, {"method": "PUT"}):
			call = {"method": "POST", "path": PATH, "body": b"a", **kw}
			with self.assertRaises(frappe.AuthenticationError):
				rn.authenticate(*a, **call)
		old = rn.client_headers(self.token, "POST", PATH, ts=int(time.time()) - 600)
		with self.assertRaises(frappe.AuthenticationError):
			rn.authenticate(
				old[rn.HEADER_TOKEN],
				old[rn.HEADER_TS],
				old[rn.HEADER_NONCE],
				old[rn.HEADER_SIG],
				"POST",
				PATH,
			)

	def test_missing_unknown_and_wrong_secret(self):
		with self.assertRaises(frappe.AuthenticationError):
			rn.authenticate(None, None, None, None, "POST", PATH)
		with self.assertRaises(frappe.AuthenticationError):
			self._auth(token="hrt_nope.secret")  # noqa: S106
		with self.assertRaises(frappe.AuthenticationError):
			self._auth(token=f"{self.token_id}.wrong-secret")

	def test_revoked_token_rejected_immediately(self):
		self._auth()
		self.assertEqual(rn.revoke_runner(self.runner), 1)
		with self.assertRaises(frappe.AuthenticationError):
			self._auth()
		self.assertEqual(frappe.db.get_value("Runner", self.runner, "status"), "Disabled")

	def test_expired_and_disabled_and_pool_disabled(self):
		frappe.db.set_value("Runner Token", self.token_id, "expires_on", "2000-01-01 00:00:00")
		with self.assertRaises(frappe.AuthenticationError):
			self._auth()
		frappe.db.set_value("Runner Token", self.token_id, "expires_on", None)
		frappe.db.set_value("Runtime Pool", self.pool, "disabled", 1)
		with self.assertRaises(frappe.AuthenticationError):
			self._auth()
		frappe.db.set_value("Runtime Pool", self.pool, "disabled", 0)
		frappe.db.set_value("Runner", self.runner, "disabled", 1)
		with self.assertRaises(frappe.AuthenticationError):
			self._auth()

	def test_token_pool_must_match_runner_pool(self):
		frappe.db.set_value("Runner Token", self.token_id, "pool", self.other)
		with self.assertRaises(frappe.AuthenticationError):
			self._auth()

	def test_runner_cannot_change_pool(self):
		doc = frappe.get_doc("Runner", self.runner)
		doc.pool = self.other
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_rotation_overlap_then_revoke(self):
		new = rn.rotate_token(self.runner, overlap_hours=24)
		self._auth()  # old still valid in the overlap
		self._auth(token=new["token"])
		self.assertTrue(frappe.db.get_value("Runner Token", self.token_id, "expires_on"))
		rn.rotate_token(self.runner, overlap_hours=0)
		with self.assertRaises(frappe.AuthenticationError):
			self._auth(token=new["token"])

	def test_register_capabilities_and_warning(self):
		ctx = self._auth()
		out = rn.register(
			ctx, {"max_concurrency": 2, "tiers": ["Trusted"], "gpu": False, "bogus": 1}, "1.2.3"
		)
		self.assertEqual(out["status"], "Online")
		self.assertEqual(len(out["warnings"]), 1)
		doc = frappe.get_doc("Runner", self.runner)
		self.assertIn("gpu", doc.capability_warning)
		self.assertNotIn("bogus", doc.capabilities)
		self.assertEqual(doc.version, "1.2.3")
		out = rn.register(self._auth(), {"gpu": True})
		self.assertEqual(out["warnings"], [])
		self.assertEqual(rn.describe(self._auth())["capabilities"], {"gpu": True})

	def test_invalid_capabilities_rejected(self):
		for bad in (
			"[1]",
			{"max_concurrency": -1},
			{"tiers": ["Root"]},
			{"gpu": "yes"},
			{"providers": "x"},
			{"max_concurrency": True},
		):
			with self.assertRaises(frappe.ValidationError):
				rn.normalize_capabilities(bad)
		with self.assertRaises(frappe.ValidationError):
			rn.normalize_capabilities({"providers": ["p" * 60] * 200})

	def test_heartbeat_db_write_is_throttled(self):
		fake = SimpleNamespace(calls=0)

		class R:
			def set(self_, key, val, nx=False, ex=None):
				fake.calls += 1
				return fake.calls == 1  # first wins, later within window blocked

			def delete(self_, *a):
				pass

		with patch.object(rn, "_redis", return_value=R()):
			ctx = self._auth()
			first = rn.heartbeat(ctx)
			second = rn.heartbeat(self._auth())
		self.assertTrue(first["db_written"])
		self.assertFalse(second["db_written"])

	def test_offline_sweep(self):
		frappe.db.set_value("Runner", self.runner, {"status": "Online", "last_seen": "2000-01-01 00:00:00"})
		fresh = rn.create_runner("t-runner-fresh", self.pool)["runner"]
		frappe.db.set_value("Runner", fresh, {"status": "Online", "last_seen": frappe.utils.now_datetime()})
		self.assertGreaterEqual(rn.mark_offline_runners(), 1)
		self.assertEqual(frappe.db.get_value("Runner", self.runner, "status"), "Offline")
		self.assertEqual(frappe.db.get_value("Runner", fresh, "status"), "Online")

	def test_endpoints_dark_by_default_and_guest_denied_without_signature(self):
		import huf.api.runner as api

		req = SimpleNamespace(headers={}, method="POST", path=PATH, get_data=lambda: b"")
		with patch.object(frappe, "request", req, create=True):
			with patch.dict(frappe.local.conf, {"huf_runner_api_enabled": 0}):
				with self.assertRaises(frappe.DoesNotExistError):
					api.heartbeat()
			with patch.dict(frappe.local.conf, {"huf_runner_api_enabled": 1}):
				with self.assertRaises(frappe.AuthenticationError):
					api.heartbeat()

	def test_signed_request_through_endpoint(self):
		import huf.api.runner as api

		h = rn.client_headers(self.token, "POST", PATH)
		req = SimpleNamespace(headers=h, method="POST", path=PATH, get_data=lambda: b"")
		with (
			patch.object(frappe, "request", req, create=True),
			patch.dict(frappe.local.conf, {"huf_runner_api_enabled": 1}),
		):
			out = api.heartbeat()
		self.assertEqual(out["runner"], self.runner)

	def test_admin_endpoints_permission_denied_for_non_admin(self):
		import huf.api.runner as api

		user = "t-runner-plain@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{"doctype": "User", "email": user, "first_name": "Plain", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		frappe.set_user(user)
		for call in (
			lambda: api.create_runner("x", self.pool),
			lambda: api.rotate_token(self.runner),
			lambda: api.revoke_runner(self.runner),
			api.list_runners,
		):
			with self.assertRaises(frappe.PermissionError):
				call()
		self.assertFalse(frappe.has_permission("Runner", "read", user=user))
		self.assertFalse(frappe.has_permission("Runner Token", "read", user=user))

	def test_token_hash_hidden_from_api_reads(self):
		frappe.set_user("Administrator")
		fields = {f.fieldname: f.permlevel for f in frappe.get_meta("Runner Token").fields}
		self.assertEqual(fields["token_hash"], 9)
