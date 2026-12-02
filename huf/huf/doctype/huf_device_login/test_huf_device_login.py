# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Live-bench tests for the CLI device-code login flow and OAuth bearer resolver.

Run: bench --site <site> run-tests --app huf --module huf.huf.doctype.huf_device_login.test_huf_device_login
"""

import json
from types import SimpleNamespace

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from huf.api.v1 import auth
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.endpoints import auth_device as dev
from huf.api.v1.errors import AuthorizationError, NotFoundError, RateLimitError, ValidationError
from huf.huf.doctype.huf_api_key.huf_api_key import verify_key
from huf.huf.doctype.huf_device_login.huf_device_login import hash_code, purge_expired
from huf.install import create_huf_roles

APPROVER = "device-approver@example.com"
PLAIN = "device-plain@example.com"


def _ensure_user(email, roles=()):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}
		).insert(ignore_permissions=True)
	user = frappe.get_doc("User", email)
	for role in roles:
		if not any(r.role == role for r in user.roles):
			user.append("roles", {"role": role})
	user.save(ignore_permissions=True)


def _session(user=APPROVER):
	return RequestContext(user=user, auth_mode=AuthMode.SESSION)


def _guest():
	return RequestContext(user="Guest", auth_mode=AuthMode.SESSION)


class TestDeviceLogin(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		create_huf_roles()
		_ensure_user(APPROVER, roles=("System Manager",))
		_ensure_user(PLAIN)
		frappe.db.commit()

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.cache.delete_value(dev._lockout_key(APPROVER))
		self._created_keys = []

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.form_dict = frappe._dict()
		frappe.local.form_dict = frappe._dict()
		frappe.db.delete("Huf Device Login")
		for key in self._created_keys:
			frappe.delete_doc("Huf API Key", key, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _form(self, **kw):
		frappe.local.form_dict = frappe._dict(kw)

	def _start(self, **kw):
		self._form(**kw)
		return dev.handle_device_code(_guest())

	def _poll(self, device_code):
		# Real CLIs poll as Guest; running as Administrator hid a permission bug.
		frappe.set_user("Guest")  # resets form_dict, so set the form after
		self._form(device_code=device_code)
		try:
			return dev.handle_device_token(_guest())
		finally:
			frappe.set_user("Administrator")

	def _approve(self, user_code, user=APPROVER, **kw):
		self._form(user_code=user_code, **kw)
		return dev.handle_device_approve(_session(user))

	# -- happy path ---------------------------------------------------------

	def test_full_flow_mints_key_once_owned_by_approver(self):
		started = self._start(scopes=["agents:read", "runs:read"], client_name="my-cli")
		self.assertEqual(started["interval"], dev.POLL_INTERVAL_SECONDS)
		self.assertRegex(started["user_code"], r"^[A-Z0-9]{4}-[A-Z0-9]{4}$")
		self.assertIn("/huf/cli-login", started["verification_uri"])

		with self.assertRaises(dev.AuthorizationPending):
			self._poll(started["device_code"])

		result = self._approve(started["user_code"].lower(), scopes=["agents:read"], expires_in_days=30)
		self.assertEqual(result["status"], "Approved")

		token = self._poll(started["device_code"])
		self._created_keys.append(token["key_id"])
		self.assertEqual(token["scopes"], ["agents:read"])
		self.assertEqual(token["user"], APPROVER)
		key = verify_key(token["api_key"])
		self.assertIsNotNone(key)
		self.assertEqual(key.owner, APPROVER)
		self.assertEqual(key._get_scopes_list(), ["agents:read"])
		self.assertTrue(key.expires_at)

		# secret is shown once only
		with self.assertRaises(dev.InvalidGrant):
			self._poll(started["device_code"])

	def test_only_hashes_are_stored(self):
		started = self._start()
		row = frappe.get_all("Huf Device Login", fields=["device_code_hash", "user_code_hash"])[0]
		self.assertEqual(row.device_code_hash, hash_code(started["device_code"]))
		self.assertNotIn(started["device_code"], json.dumps(row))
		self.assertNotEqual(row.user_code_hash, hash_code(started["user_code"]))  # dash form never stored

	def test_default_scopes_and_unknown_scope_rejected(self):
		started = self._start()
		self._approve(started["user_code"])
		token = self._poll(started["device_code"])
		self._created_keys.append(token["key_id"])
		self.assertEqual(token["scopes"], list(dev.DEFAULT_SCOPES))
		with self.assertRaises(ValidationError):
			self._start(scopes=["bogus:scope"])

	# -- denial / expiry / pending ---------------------------------------------

	def test_denied_login_never_mints_a_key(self):
		started = self._start()
		self.assertEqual(self._approve(started["user_code"], decision="deny")["status"], "Denied")
		with self.assertRaises(dev.AccessDenied):
			self._poll(started["device_code"])
		self.assertEqual(frappe.db.count("Huf API Key", {"label": ["like", "%device login%"]}), 0)

	def test_expired_code(self):
		started = self._start()
		frappe.db.set_value(
			"Huf Device Login", {"device_code_hash": hash_code(started["device_code"])},
			"expires_at", add_to_date(now_datetime(), minutes=-1),
		)
		with self.assertRaises(dev.ExpiredToken):
			self._poll(started["device_code"])
		with self.assertRaises(NotFoundError):
			self._approve(started["user_code"])

	def test_slow_down_when_polling_faster_than_interval(self):
		started = self._start()
		with self.assertRaises(dev.AuthorizationPending):
			self._poll(started["device_code"])
		with self.assertRaises(dev.SlowDown):
			self._poll(started["device_code"])

	def test_unknown_or_missing_device_code(self):
		with self.assertRaises(dev.InvalidGrant):
			self._poll("not-a-real-code")
		with self.assertRaises(ValidationError):
			self._poll("")

	# -- permission denial ---------------------------------------------------------

	def test_guest_and_api_key_and_unprivileged_cannot_approve(self):
		started = self._start()
		self._form(user_code=started["user_code"])
		with self.assertRaises(AuthorizationError):
			dev.handle_device_approve(_guest())
		with self.assertRaises(AuthorizationError):
			dev.handle_device_approve(RequestContext(user=APPROVER, auth_mode=AuthMode.API_KEY))
		with self.assertRaises(AuthorizationError):
			dev.handle_device_approve(RequestContext(user=APPROVER, auth_mode=AuthMode.OAUTH))
		with self.assertRaises(AuthorizationError):
			dev.handle_device_approve(_session(PLAIN))
		with self.assertRaises(AuthorizationError):
			dev.handle_device_lookup(_session(PLAIN))

	def test_cannot_grant_unrequested_scopes_or_bad_expiry(self):
		started = self._start(scopes=["agents:read"])
		with self.assertRaises(ValidationError):
			self._approve(started["user_code"], scopes=["agents:read", "agents:run"])
		for bad in (0, 366, "x"):
			with self.assertRaises(ValidationError):
				self._approve(started["user_code"], expires_in_days=bad)
		with self.assertRaises(ValidationError):
			self._approve(started["user_code"], decision="maybe")

	def test_approved_login_cannot_be_reapproved_or_changed(self):
		started = self._start()
		self._approve(started["user_code"])
		with self.assertRaises(NotFoundError):
			self._approve(started["user_code"], decision="deny")

	# -- brute force -----------------------------------------------------------------

	def test_bad_user_codes_lock_out_the_approver(self):
		for _ in range(dev.MAX_BAD_CODE_ATTEMPTS):
			with self.assertRaises(NotFoundError):
				self._form(user_code="ZZZZ-ZZZZ")
				dev.handle_device_lookup(_session())
		started = self._start()
		with self.assertRaises(RateLimitError):
			self._approve(started["user_code"])

	def test_lookup_returns_request_details(self):
		started = self._start(scopes=["agents:read"], client_name="cli-x")
		self._form(user_code=started["user_code"])
		info = dev.handle_device_lookup(_session())
		self.assertEqual(info["client_name"], "cli-x")
		self.assertEqual(info["requested_scopes"], ["agents:read"])

	# -- cleanup ---------------------------------------------------------------------

	def test_purge_removes_only_long_expired_rows(self):
		old = self._start()
		fresh = self._start()
		frappe.db.set_value(
			"Huf Device Login", {"device_code_hash": hash_code(old["device_code"])},
			"expires_at", add_to_date(now_datetime(), hours=-48),
		)
		self.assertEqual(purge_expired(), 1)
		self.assertFalse(frappe.db.exists("Huf Device Login", {"device_code_hash": hash_code(old["device_code"])}))
		self.assertTrue(frappe.db.exists("Huf Device Login", {"device_code_hash": hash_code(fresh["device_code"])}))

	# -- router / guest endpoints -------------------------------------------------------

	def test_guest_routes_are_unauthenticated_session_routes_are_not(self):
		from huf.api.v1 import registry

		self.assertFalse(registry.match("auth/device/code", "POST")[0].requires_auth)
		self.assertFalse(registry.match("auth/device/token", "POST")[0].requires_auth)
		self.assertTrue(registry.match("auth/device/approve", "POST")[0].requires_auth)


class TestOAuthBearerResolver(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_ensure_user(APPROVER, roles=("System Manager",))
		frappe.db.commit()

	def setUp(self):
		frappe.set_user("Administrator")
		self._tokens = []

	def tearDown(self):
		for t in self._tokens:
			frappe.delete_doc("OAuth Bearer Token", t, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _token(self, scopes="all", status="Active", minutes=60):
		client = frappe.db.get_value("OAuth Client", {}, "name")
		if not client:
			client = frappe.get_doc(
				{
					"doctype": "OAuth Client", "app_name": "huf-test", "scopes": "all",
					"redirect_uris": "http://localhost/cb", "default_redirect_uri": "http://localhost/cb",
					"grant_type": "Authorization Code", "response_type": "Code",
				}
			).insert(ignore_permissions=True).name
		token = frappe.generate_hash(length=32)
		doc = frappe.get_doc(
			{
				"doctype": "OAuth Bearer Token", "client": client, "user": APPROVER, "scopes": scopes,
				"access_token": token, "refresh_token": frappe.generate_hash(length=32),
				"expiration_time": add_to_date(now_datetime(), minutes=minutes), "expires_in": 3600,
				"status": status,
			}
		).insert(ignore_permissions=True)
		self._tokens.append(doc.name)
		return token

	def _req(self, token):
		return SimpleNamespace(headers={auth.OAUTH_HEADER: f"Bearer {token}"})

	def test_valid_all_scope_token_resolves_unrestricted(self):
		ctx = auth.resolve_principal(self._req(self._token("all")))
		self.assertEqual(ctx.user, APPROVER)
		self.assertEqual(ctx.auth_mode, AuthMode.OAUTH)
		self.assertIsNone(ctx.credential_scopes)

	def test_narrow_token_is_reduced_to_listed_huf_scopes(self):
		ctx = auth.resolve_principal(self._req(self._token("agents:read openid")))
		self.assertEqual(ctx.credential_scopes, ["agents:read"])

	def test_revoked_and_expired_tokens_do_not_resolve(self):
		self.assertIsNone(auth._resolve_oauth(self._req(self._token(status="Revoked"))))
		self.assertIsNone(auth._resolve_oauth(self._req(self._token(minutes=-5))))
		self.assertIsNone(auth._resolve_oauth(self._req("garbage")))

	def test_oauth_user_switch_in_router(self):
		from huf.api.v1.router import _resolve_switch_user

		ctx = RequestContext(user=APPROVER, auth_mode=AuthMode.OAUTH)
		self.assertEqual(_resolve_switch_user(ctx, "Guest"), APPROVER)
