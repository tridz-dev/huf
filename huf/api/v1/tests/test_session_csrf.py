"""Cookie-authenticated mutating v1 requests must carry the CSRF token (SEC-FIXES)."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.api.v1 import router
from huf.api.v1.context import AuthMode
from huf.api.v1.errors import AuthorizationError


def _ctx(user, auth_mode):
	return SimpleNamespace(user=user, auth_mode=auth_mode)


def _run(ctx, method="POST", saved="tok", header=None, conf=None):
	fake = MagicMock()
	fake.conf = conf or {}
	fake.local.session.data = {"csrf_token": saved} if saved is not None else {}
	fake.get_request_header.side_effect = lambda k: header if k == "X-Frappe-CSRF-Token" else None
	with patch.object(router, "frappe", fake), patch.object(router, "_request_method", return_value=method):
		router._enforce_session_csrf(ctx)


SESSION = _ctx(user="a@example.com", auth_mode=AuthMode.SESSION)


class TestSessionCsrf(unittest.TestCase):
	def test_post_without_token_rejected(self):
		with self.assertRaises(AuthorizationError):
			_run(SESSION, header=None)

	def test_post_with_wrong_token_rejected(self):
		with self.assertRaises(AuthorizationError):
			_run(SESSION, header="nope")

	def test_session_without_saved_token_fails_closed(self):
		with self.assertRaises(AuthorizationError):
			_run(SESSION, saved=None, header="")

	def test_all_unsafe_methods_checked(self):
		for m in ("POST", "PUT", "PATCH", "DELETE"):
			with self.subTest(m), self.assertRaises(AuthorizationError):
				_run(SESSION, method=m)

	def test_valid_token_ok(self):
		_run(SESSION, header="tok")

	def test_safe_methods_exempt(self):
		for m in ("GET", "HEAD", "OPTIONS", None):
			_run(SESSION, method=m)

	def test_api_key_and_oauth_exempt(self):
		for mode in (AuthMode.API_KEY, AuthMode.OAUTH):
			_run(_ctx(user="a@example.com", auth_mode=mode))

	def test_guest_exempt(self):
		_run(_ctx(user="Guest", auth_mode=AuthMode.SESSION))

	def test_ignore_csrf_site_config_respected(self):
		_run(SESSION, conf={"ignore_csrf": 1})
