"""Guest HTTP tool scoping, per-caller rate limit keying and audit tracking on key doctypes.

Pure unit tests (unittest.mock); no live site needed.
"""
import ast
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from huf.ai.http_handler import _run_http_request

PUBLIC_IP = (["93.184.216.34"], None)
HUF_ROOT = Path(__file__).resolve().parents[2]


def _tool(base_url="https://api.example.com/", guest=True):
	doc = Mock()
	doc.base_url = base_url
	doc.http_headers = []
	doc.allowed_for_guest = guest
	doc.auth_profile = None
	return doc


def _response(status=200, headers=None):
	resp = Mock()
	resp.status_code = status
	resp.headers = headers or {}
	resp.iter_content = Mock(return_value=[b"{}"])
	return resp


class TestGuestToolScope(unittest.TestCase):
	def _run(self, user, tool, url, responses=None, resolve=PUBLIC_IP):
		with patch("frappe.session") as session, patch("frappe.get_doc", return_value=tool), \
			patch("frappe.db") as db, \
			patch("huf.ai.http_handler.has_capability", return_value=True), \
			patch("huf.ai.http_handler.resolve_public_ips", return_value=resolve) as resolver, \
			patch("huf.ai.http_handler._send", side_effect=responses or [_response()]) as send:
			session.user = user
			db.get_value.return_value = None
			result = _run_http_request("GET", url, tool_name="t")
			return result, send, resolver

	def test_guest_refused_when_tool_has_no_base_url(self):
		for base in ("", None, "   "):
			result, send, _ = self._run("Guest", _tool(base_url=base), "https://anything.example.org/")
			self.assertFalse(result["success"])
			self.assertEqual(result["status_code"], 403)
			send.assert_not_called()

	def test_guest_refused_for_absolute_url_outside_base_origin(self):
		result, send, _ = self._run("Guest", _tool(), "https://other.example.org/x")
		self.assertFalse(result["success"])
		self.assertEqual(result["status_code"], 403)
		send.assert_not_called()

	def test_guest_allowed_on_base_origin_relative_and_absolute(self):
		for url in ("/v1/items", "https://api.example.com/v1/items"):
			result, send, _ = self._run("Guest", _tool(), url)
			self.assertTrue(result["success"], result)
			self.assertEqual(send.call_args[0][1], "https://api.example.com/v1/items")

	def test_guest_redirect_off_base_origin_blocked(self):
		redirect = _response(302, {"Location": "https://other.example.org/"})
		result, send, _ = self._run("Guest", _tool(), "/start", responses=[redirect, _response()])
		self.assertFalse(result["success"])
		self.assertIn("Redirect blocked", result["error"])
		self.assertEqual(send.call_count, 1)

	def test_guest_url_still_passes_ssrf_check(self):
		result, send, resolver = self._run(
			"Guest", _tool(), "/x", resolve=([], "URL resolves to a private address")
		)
		self.assertFalse(result["success"])
		resolver.assert_called_once_with("https://api.example.com/x")
		send.assert_not_called()

	def test_logged_in_user_unchanged_without_base_url(self):
		result, send, resolver = self._run("user@example.com", _tool(base_url="", guest=False), "https://other.example.org/x")
		self.assertTrue(result["success"], result)
		resolver.assert_called_once_with("https://other.example.org/x")

	def test_logged_in_user_unchanged_cross_origin_on_guest_tool(self):
		result, _, _ = self._run("user@example.com", _tool(), "https://other.example.org/x")
		self.assertTrue(result["success"], result)


class TestPerCallerRateLimit(unittest.TestCase):
	def test_endpoints_use_user_based_compat_rate_limit(self):
		src = (HUF_ROOT / "ai" / "http_handler.py").read_text()
		tree = ast.parse(src)
		found = {}
		for node in tree.body:
			if isinstance(node, ast.FunctionDef):
				for dec in node.decorator_list:
					if isinstance(dec, ast.Call) and getattr(dec.func, "id", "") == "compat_rate_limit":
						found[node.name] = {kw.arg: ast.literal_eval(kw.value) for kw in dec.keywords}
		for name in ("handle_http_request", "handle_get_request", "handle_post_request"):
			self.assertIn(name, found)
			self.assertEqual(found[name]["key"], "tool_name")
			self.assertTrue(found[name]["user_based"])
			self.assertTrue(found[name]["ip_based"])
		self.assertNotIn("rate_limit(", src.replace("compat_rate_limit(", ""))


class TestAuditTracking(unittest.TestCase):
	def test_track_changes_on_key_doctypes(self):
		for name in ("ai_provider", "agent", "agent_tool_function"):
			meta = json.loads((HUF_ROOT / "huf" / "doctype" / name / f"{name}.json").read_text())
			self.assertEqual(meta.get("track_changes"), 1, name)

	def test_secret_fields_are_password_type(self):
		def fieldtype(doctype, field):
			meta = json.loads((HUF_ROOT / "huf" / "doctype" / doctype / f"{doctype}.json").read_text())
			return next(f["fieldtype"] for f in meta["fields"] if f["fieldname"] == field)

		self.assertEqual(fieldtype("ai_provider", "api_key"), "Password")
		self.assertEqual(fieldtype("agent_tool_http_header", "value"), "Password")


if __name__ == "__main__":
	unittest.main()
