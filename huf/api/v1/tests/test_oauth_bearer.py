"""OAuth sign-in on `POST /huf/api/v1/mcp`, sent through Frappe's own WSGI application.

Going through `frappe.app` matters: Frappe checks the `Authorization` header before the v1 router
runs, and the `after_request` hooks add the challenge. Each request runs in its own thread because
the application binds and destroys `frappe.local`.
"""

import json
import threading
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime
from werkzeug.test import Client

from huf.ai.external.oauth import API_METADATA_PATH, API_SCOPES, METADATA_PATH, RESOURCE_PATH
from huf.api.v1.auth import OAUTH_HEADER, _stored_access_token

USER = "huf-mcp-bearer@example.com"
DISABLED_USER = "huf-mcp-bearer-off@example.com"
PORTAL_USER = "huf-mcp-bearer-portal@example.com"
MCP = "/huf/api/v1/mcp"
PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
SCOPES = " ".join(API_SCOPES)
# MCP clients must send this. Without it Frappe renders an HTML page for a refused token, which needs built assets.
ACCEPT = "application/json, text/event-stream"


def _ensure_user(email, enabled, roles=("Huf User",)):
	"""Returns the user's name, which is not the email on every Frappe version. MCP needs desk access."""
	name = frappe.db.get_value("User", {"email": email}, "name")
	if not name:
		name = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "MCP", "send_welcome_email": 0,
			 "roles": [{"role": role} for role in roles]}
		).insert(ignore_permissions=True).name
	frappe.db.set_value("User", name, "enabled", enabled)
	return name


class TestMcpOAuthBearer(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.user = _ensure_user(USER, 1)
		cls.disabled_user = _ensure_user(DISABLED_USER, 0)
		cls.portal_user = _ensure_user(PORTAL_USER, 1, roles=())
		cls.oauth_client = frappe.get_doc(
			{
				"doctype": "OAuth Client",
				"app_name": "huf-mcp-bearer-test",
				"scopes": f"all openid config:apply {SCOPES}",
				"redirect_uris": "http://localhost/cb",
				"default_redirect_uri": "http://localhost/cb",
				"grant_type": "Authorization Code",
				"response_type": "Code",
			}
		).insert(ignore_permissions=True).name
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		frappe.db.delete("OAuth Bearer Token", {"client": cls.oauth_client})
		frappe.sessions.clear_sessions(cls.user, force=True)
		frappe.delete_doc("OAuth Client", cls.oauth_client, force=True, ignore_permissions=True)
		for user in (cls.user, cls.disabled_user, cls.portal_user):
			frappe.delete_doc("User", user, force=True, ignore_permissions=True)
		frappe.db.commit()
		super().tearDownClass()

	def _token(self, scopes=SCOPES, status="Active", minutes=60, user=None):
		token = frappe.generate_hash(length=32)
		frappe.get_doc(
			{
				"doctype": "OAuth Bearer Token",
				"client": self.oauth_client,
				"user": user or self.user,
				"scopes": scopes,
				"access_token": token,
				"refresh_token": frappe.generate_hash(length=32),
				"expiration_time": add_to_date(now_datetime(), minutes=minutes),
				"expires_in": 3600,
				"status": status,
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()
		return token

	def _request(self, path=MCP, method="POST", headers=None, sid=None, body=None):
		"""Send one request; returns `(status, headers, parsed body)`."""
		site, result = frappe.local.site, {}

		def run():
			import frappe.app

			send = {"X-Frappe-Site-Name": site, "Accept": ACCEPT, **(headers or {})}
			if sid:
				send["Cookie"] = f"sid={sid}"
			kwargs = {"json": body or PING} if method == "POST" else {}
			response = Client(frappe.app.application, use_cookies=False).open(
				path, method=method, headers=send, **kwargs
			)
			result["value"] = (response.status_code, response.headers, json.loads(response.get_data()))

		thread = threading.Thread(target=run)
		thread.start()
		thread.join()
		return result["value"]

	def _bearer(self, token, **kwargs):
		return self._request(headers={"Authorization": f"Bearer {token}"}, **kwargs)

	def _cookie_session(self):
		"""A real cookie session of USER with a CSRF token."""
		site, result = frappe.local.site, {}

		def run():
			from frappe.auth import CookieManager, LoginManager
			from frappe.utils import set_request

			frappe.init(site, force=True)
			frappe.connect()
			try:
				set_request(method="GET", path="/")
				frappe.local.request_ip = "127.0.0.1"
				frappe.local.cookie_manager = CookieManager()
				frappe.local.login_manager = LoginManager()
				frappe.local.login_manager.login_as(self.user)
				result["csrf"] = frappe.sessions.get_csrf_token()
				frappe.local.session_obj.update(force=True)  # Frappe skips this save while tests run
				result["sid"] = frappe.session.sid
				frappe.db.commit()
			finally:
				frappe.destroy()

		thread = threading.Thread(target=run)
		thread.start()
		thread.join()
		return result["sid"], result["csrf"]

	def _assert_challenged(self, response):
		status, headers, body = response
		self.assertEqual(status, 401, body)
		self.assertIn(API_METADATA_PATH, headers["WWW-Authenticate"])
		self.assertIn(f'scope="{SCOPES}"', headers["WWW-Authenticate"])
		self.assertEqual(body["error"]["code"], "authentication_required")

	def _assert_reaches_handler(self, response):
		"""The credential was accepted: a JSON-RPC answer that is not the 'unauthorized' one."""
		status, _headers, body = response
		self.assertEqual(status, 200, body)
		self.assertEqual(body["jsonrpc"], "2.0")
		self.assertNotEqual((body.get("error") or {}).get("code"), -32001, body)

	# -- discovery

	def test_unauthenticated_request_is_challenged(self):
		self._assert_challenged(self._request())

	def test_metadata_documents_of_both_endpoints(self):
		for path, resource in ((API_METADATA_PATH, MCP), (METADATA_PATH, RESOURCE_PATH)):
			status, _headers, body = self._request(path, method="GET")
			self.assertEqual(status, 200)
			self.assertTrue(body["resource"].endswith(resource), body)
		self.assertEqual(self._request(API_METADATA_PATH, method="GET")[2]["scopes_supported"], list(API_SCOPES))

	# -- accepted tokens

	def test_token_accepted_in_both_headers(self):
		token = self._token()
		self._assert_reaches_handler(self._bearer(token))
		self._assert_reaches_handler(self._request(headers={OAUTH_HEADER: f"Bearer {token}"}))

	def test_bearer_wins_over_a_cookie_session(self):
		sid, csrf = self._cookie_session()
		headers = {"Authorization": f"Bearer {self._token()}", "X-Frappe-CSRF-Token": csrf}
		self._assert_reaches_handler(self._request(headers=headers, sid=sid))

	# -- refused tokens

	def test_stored_hash_is_not_a_token(self):
		token = self._token()
		stored = _stored_access_token(token)
		if stored == token:
			self.skipTest("this Frappe version stores tokens unhashed")
		self.assertTrue(frappe.db.exists("OAuth Bearer Token", {"access_token": stored}))
		self._assert_challenged(self._bearer(stored))
		self._assert_challenged(self._request(headers={OAUTH_HEADER: f"Bearer {stored}"}))

	def test_expired_revoked_disabled_and_unknown_are_refused(self):
		cases = {
			"expired": self._token(minutes=-5),
			"revoked": self._token(status="Revoked"),
			"disabled user": self._token(user=self.disabled_user),
			"unknown": "nope",
		}
		for name, token in cases.items():
			for header in ("Authorization", OAUTH_HEADER):
				with self.subTest(case=name, header=header):
					self._assert_challenged(self._request(headers={header: f"Bearer {token}"}))

	def test_bad_bearer_never_falls_back_to_the_cookie_session(self):
		sid, csrf = self._cookie_session()
		for header in ("Authorization", OAUTH_HEADER):
			for value in ("Bearer nope", "Bearer", f"Bearer {self._token(minutes=-5)}"):
				with self.subTest(header=header, value=value[:12]):
					self._assert_challenged(
						self._request(headers={header: value, "X-Frappe-CSRF-Token": csrf}, sid=sid)
					)

	def test_cookie_only_request_is_refused(self):
		sid, csrf = self._cookie_session()
		self.assertIn(self._request(sid=sid)[0], (400, 403))  # 400 when Frappe's own CSRF check comes first
		_status, _headers, body = self._request(sid=sid, headers={"X-Frappe-CSRF-Token": csrf})
		self.assertEqual(body["error"]["code"], -32001)

	# -- scopes

	def test_all_scope_is_refused(self):
		for scopes in ("all", f"all {SCOPES}"):
			token = self._token(scopes)
			for header in ("Authorization", OAUTH_HEADER):
				with self.subTest(scopes=scopes[:8], header=header):
					status, headers, body = self._request(headers={header: f"Bearer {token}"})
					self.assertEqual(status, 403, body)
					self.assertIn('error="insufficient_scope"', headers["WWW-Authenticate"])

	def test_only_advertised_scopes_are_honoured(self):
		from types import SimpleNamespace

		from huf.api.v1.auth import resolve_mcp_principal

		token = self._token("openid config:apply mcp:read agents:run")
		context = resolve_mcp_principal(SimpleNamespace(headers={OAUTH_HEADER: f"Bearer {token}"}))
		self.assertEqual(context.credential_scopes, ["agents:run", "mcp:read"])

	# ------------------------------------------------------------ role gate
	def _api_key(self, user, **fields):
		from huf.huf.doctype.huf_api_key.huf_api_key import generate_key

		key_id, secret = generate_key()
		doc = frappe.get_doc(
			{
				"doctype": "Huf API Key",
				"key_id": key_id,
				"label": "huf-mcp-role-gate-test",
				"scopes": json.dumps(list(API_SCOPES)),
				"agent_restriction_mode": "all",
				"status": "Active",
				**fields,
			}
		)
		doc._raw_secret = secret
		doc.insert(ignore_permissions=True)
		frappe.db.set_value("Huf API Key", doc.name, "owner", user)
		frappe.db.commit()
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.db.delete, "Huf API Key", {"name": doc.name})
		return secret

	def _assert_role_refused(self, response):
		status, headers, body = response
		self.assertEqual(status, 403, body)
		self.assertIn("Your roles do not allow MCP access", json.dumps(body))
		self.assertNotIn("result", body)

	def test_api_key_of_a_user_without_desk_access_is_refused(self):
		refused, allowed = self._api_key(self.portal_user), self._api_key(self.user)
		for body in (PING, {**PING, "method": "tools/list"}):
			self._assert_role_refused(self._request(headers={"X-Huf-Api-Key": refused}, body=body))
		# The site config of a request is read from disk, so a patched `frappe.conf` would not reach it.
		with patch("huf.ai.external.dispatch.capabilities_on", return_value=True):
			status, _headers, body = self._request(headers={"X-Huf-Api-Key": allowed})
		self.assertEqual((status, body.get("result")), (200, {}), body)

	def test_oauth_token_of_a_user_without_desk_access_is_refused(self):
		token = self._token(user=self.portal_user)
		self._assert_role_refused(self._bearer(token))
		self._assert_role_refused(self._request(headers={OAUTH_HEADER: f"Bearer {token}"}))

	def test_no_tool_runs_for_a_refused_user(self):
		call = {**PING, "method": "tools/call", "params": {"name": "huf_guide", "arguments": {}}}
		flags = patch.dict(frappe.conf, {"huf_mcp_agent_tools": 1})
		with flags, patch("huf.ai.external.dispatch.handle_mcp_request") as handler:
			self._assert_role_refused(
				self._request(headers={"X-Huf-Api-Key": self._api_key(self.portal_user)}, body=call)
			)
		handler.assert_not_called()

	def test_a_role_from_the_additional_mcp_roles_is_enough(self):
		try:
			from frappe.mcp import access
		except ImportError:
			self.skipTest("this Frappe has no MCP server")
		secret = self._api_key(self.portal_user)
		with patch.object(access, "additional_roles", return_value={"All"}):
			status, _headers, body = self._request(headers={"X-Huf-Api-Key": secret})
		self.assertEqual(status, 200, body)

	def test_the_connection_gateway_has_the_same_gate(self):
		self._assert_role_refused(self._bearer(self._token(user=self.portal_user), path=RESOURCE_PATH))
		status, _headers, body = self._bearer(self._token(), path=RESOURCE_PATH)
		self.assertNotIn("Your roles do not allow MCP access", json.dumps(body), status)
