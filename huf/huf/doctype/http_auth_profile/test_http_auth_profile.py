"""Unit tests for HTTP Auth Profile: scheme compilation, origin binding, role gate, redaction and handler wiring.

Pure unittest with mocks; no bench required. Run with:
bench --site <site> run-tests --app huf --module huf.huf.doctype.http_auth_profile.test_http_auth_profile
"""

import base64
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe
import requests

from huf.ai.http_handler import _run_http_request
from huf.huf.doctype.http_auth_profile.auth_resolver import (
	ProfileAuth,
	build_profile_auth,
	profile_allowed_for,
	redact,
	resolve_profile_auth,
)


def _profile(scheme="Bearer", origin="https://api.example.com", secret="s3cret", **kwargs):  # noqa: S107
	extra = kwargs.pop("extra", [])
	roles = kwargs.pop("allowed_roles", [])
	values = {
		"name": "P1",
		"scheme": scheme,
		"base_url_origin": origin,
		"header_name": None,
		"query_param_name": None,
		"username": None,
		"extra_headers": [
			SimpleNamespace(key=k, value=v, get_password=lambda field, raise_exception=True, v=v: v)
			for k, v in extra
		],
		"allowed_roles": [SimpleNamespace(role=r) for r in roles],
		"get_password": lambda field, raise_exception=True: secret if field == "secret" else None,
	}
	values.update(kwargs)
	return SimpleNamespace(**values)


class TestBuildProfileAuth(unittest.TestCase):
	def test_bearer_sets_authorization(self):
		auth = build_profile_auth(_profile("Bearer"))
		self.assertEqual(auth.headers, {"Authorization": "Bearer s3cret"})
		self.assertEqual(auth.query, {})

	def test_api_key_header_uses_configured_name(self):
		auth = build_profile_auth(_profile("API Key Header", header_name="X-Api-Key"))
		self.assertEqual(auth.headers, {"X-Api-Key": "s3cret"})

	def test_api_key_query_goes_to_query_not_headers(self):
		auth = build_profile_auth(_profile("API Key Query", query_param_name="token"))
		self.assertEqual(auth.headers, {})
		self.assertEqual(auth.query, {"token": "s3cret"})

	def test_basic_encodes_username_and_secret(self):
		auth = build_profile_auth(_profile("Basic", username="alice"))
		expected = base64.b64encode(b"alice:s3cret").decode()
		self.assertEqual(auth.headers, {"Authorization": f"Basic {expected}"})
		self.assertIn(expected, auth.secrets)

	def test_custom_headers_only_uses_extra_headers_and_needs_no_secret(self):
		profile = _profile("Custom Headers", secret="", extra=[("X-Tenant", "acme")])
		auth = build_profile_auth(profile)
		self.assertEqual(auth.headers, {"X-Tenant": "acme"})

	def test_extra_headers_do_not_override_scheme_header(self):
		profile = _profile("Bearer", extra=[("Authorization", "Basic nope")])
		auth = build_profile_auth(profile)
		self.assertEqual(auth.headers["Authorization"], "Bearer s3cret")

	def test_missing_secret_on_secret_scheme_raises(self):
		with self.assertRaises(frappe.ValidationError):
			build_profile_auth(_profile("Bearer", secret=""))

	def test_origin_is_normalised_with_default_port(self):
		auth = build_profile_auth(_profile("Bearer", origin="https://API.example.com"))
		self.assertEqual(auth.origin, ("https", "api.example.com", 443))


class TestOriginBinding(unittest.TestCase):
	def setUp(self):
		self.auth = build_profile_auth(_profile("Bearer", origin="https://api.example.com"))

	def test_same_origin_applies(self):
		self.assertTrue(self.auth.applies_to("https://api.example.com/v1/items?x=1"))

	def test_other_host_does_not_apply(self):
		self.assertFalse(self.auth.applies_to("https://api.example.com.evil.net/v1"))

	def test_other_port_does_not_apply(self):
		self.assertFalse(self.auth.applies_to("https://api.example.com:8443/v1"))

	def test_other_scheme_does_not_apply(self):
		self.assertFalse(self.auth.applies_to("http://api.example.com/v1"))

	def test_garbage_url_does_not_apply(self):
		self.assertFalse(self.auth.applies_to(None))


class TestQueryAndRedaction(unittest.TestCase):
	def test_append_query_keeps_existing_pairs(self):
		auth = ProfileAuth(origin=("https", "a.io", 443), query={"key": "abc"})
		self.assertEqual(auth.append_query("https://a.io/x?page=2"), "https://a.io/x?page=2&key=abc")

	def test_append_query_is_noop_without_query(self):
		auth = ProfileAuth(origin=("https", "a.io", 443))
		self.assertEqual(auth.append_query("https://a.io/x"), "https://a.io/x")

	def test_redact_replaces_plain_and_encoded_secret(self):
		secrets = ("s e/cret", "s+e%2Fcret")
		text = "boom https://a.io/x?key=s+e%2Fcret and s e/cret"
		self.assertNotIn("cret", redact(text, secrets))

	def test_redact_handles_none(self):
		self.assertIsNone(redact(None, ("x",)))


class TestRoleGate(unittest.TestCase):
	def test_empty_allowed_roles_means_system_manager_only(self):
		profile = _profile()
		with patch("frappe.get_roles", return_value=["System Manager"]):
			self.assertTrue(profile_allowed_for(profile, "admin@example.com"))
		with patch("frappe.get_roles", return_value=["Huf User"]):
			self.assertFalse(profile_allowed_for(profile, "user@example.com"))

	def test_listed_role_grants_use(self):
		profile = _profile(allowed_roles=["Huf User"])
		with patch("frappe.get_roles", return_value=["Huf User"]):
			self.assertTrue(profile_allowed_for(profile, "user@example.com"))

	def test_unlisted_role_is_denied_even_for_system_manager_when_list_set(self):
		profile = _profile(allowed_roles=["Huf User"])
		with patch("frappe.get_roles", return_value=["System Manager"]):
			self.assertFalse(profile_allowed_for(profile, "admin@example.com"))

	def test_resolve_raises_permission_error_when_denied(self):
		doc = _profile(allowed_roles=["Huf User"])
		with patch("frappe.get_doc", return_value=doc), patch("frappe.get_roles", return_value=["Guest"]):
			with self.assertRaises(frappe.PermissionError):
				resolve_profile_auth("P1", "guest@example.com")


def _tool(auth_profile="P1", headers=None):
	tool = Mock()
	tool.base_url = "https://api.example.com/"
	tool.http_headers = headers or []
	tool.allowed_for_guest = False
	tool.auth_profile = auth_profile
	return tool


def _response(status=200, location=None):
	resp = Mock()
	resp.status_code = status
	resp.headers = {"Location": location} if location else {}
	resp.iter_content = Mock(return_value=[b"{}"])
	return resp


class TestHandlerWiring(unittest.TestCase):
	def _run(self, responses, tool=None, auth=None, side_effect=None, url="https://api.example.com/v1"):
		tool = tool or _tool()
		auth = auth or build_profile_auth(_profile("Bearer"))
		with (
			patch("frappe.session") as session,
			patch("huf.ai.http_handler.has_capability", return_value=True),
			patch("frappe.get_doc", return_value=tool),
			patch("huf.ai.http_handler.resolve_profile_auth", return_value=auth) as resolve,
			patch("huf.ai.http_handler.resolve_public_ips", return_value=(["93.184.216.34"], None)),
			patch("huf.ai.http_handler._send", side_effect=side_effect or responses) as send,
			patch("frappe.log_error") as log_error,
		):
			session.user = "user@example.com"
			result = _run_http_request("GET", url, tool_name="T1")
		return result, send, resolve, log_error

	def test_same_origin_request_carries_profile_header(self):
		result, send, resolve, _ = self._run([_response()])
		self.assertTrue(result["success"])
		resolve.assert_called_once_with("P1", "user@example.com")
		_, kwargs = send.call_args
		self.assertEqual(kwargs["headers"]["Authorization"], "Bearer s3cret")

	def test_tool_header_overrides_profile_header(self):
		tool = _tool(headers=[SimpleNamespace(key="Authorization", get_password=lambda f: "Tool override")])
		result, send, _, _ = self._run([_response()], tool=tool)
		self.assertTrue(result["success"])
		self.assertEqual(send.call_args.kwargs["headers"]["Authorization"], "Tool override")

	def test_cross_origin_redirect_drops_profile_and_query_key(self):
		auth = build_profile_auth(_profile("API Key Query", query_param_name="key"))
		first = _response(302, location="https://evil.example.net/steal")
		second = _response(200)
		result, send, _, _ = self._run([first, second], auth=auth)
		self.assertTrue(result["success"])
		first_call, second_call = send.call_args_list
		self.assertIn("key=s3cret", first_call.args[1])
		self.assertNotIn("s3cret", second_call.args[1])
		self.assertNotIn("Authorization", second_call.kwargs["headers"])
		self.assertNotIn("s3cret", result["final_url"])

	def test_other_port_never_receives_credentials(self):
		_result, send, _, _ = self._run([_response()], url="https://api.example.com:8443/v1")
		self.assertNotIn("Authorization", send.call_args.kwargs["headers"])

	def test_denied_profile_fails_closed_without_sending(self):
		with (
			patch("frappe.session") as session,
			patch("huf.ai.http_handler.has_capability", return_value=True),
			patch("frappe.get_doc", return_value=_tool()),
			patch("huf.ai.http_handler.resolve_profile_auth", side_effect=frappe.PermissionError("no")),
			patch("huf.ai.http_handler._send") as send,
		):
			session.user = "user@example.com"
			result = _run_http_request("GET", "https://api.example.com/v1", tool_name="T1")
		self.assertFalse(result["success"])
		send.assert_not_called()

	def test_connection_error_text_is_redacted_and_logged_redacted(self):
		auth = build_profile_auth(_profile("API Key Query", query_param_name="key"))
		err = requests.ConnectionError("failed: https://api.example.com/v1?key=s3cret")
		result, _, _, log_error = self._run(None, auth=auth, side_effect=err)
		self.assertFalse(result["success"])
		self.assertNotIn("s3cret", result["error"])
		self.assertNotIn("s3cret", str(log_error.call_args))

	def test_tool_without_profile_is_unchanged(self):
		tool = _tool(auth_profile=None)
		with (
			patch("frappe.session") as session,
			patch("huf.ai.http_handler.has_capability", return_value=True),
			patch("frappe.get_doc", return_value=tool),
			patch("huf.ai.http_handler.resolve_profile_auth") as resolve,
			patch("huf.ai.http_handler.resolve_public_ips", return_value=(["93.184.216.34"], None)),
			patch("huf.ai.http_handler._send", return_value=_response()) as send,
		):
			session.user = "user@example.com"
			_run_http_request("GET", "https://api.example.com/v1", tool_name="T1")
		resolve.assert_not_called()
		self.assertNotIn("Authorization", send.call_args.kwargs["headers"])
