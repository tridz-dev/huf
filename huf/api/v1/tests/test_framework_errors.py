"""v1 error envelope for failures Frappe raises before the router runs, and body-size/type guards."""

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from werkzeug.wrappers import Response

from huf.api.v1 import decision_request
from huf.api.v1.endpoints.decision_errors import PayloadTooLargeError
from huf.api.v1.errors import UnsupportedMediaTypeError
from huf.api.v1.framework_errors import envelope_framework_errors


def _rewrite(path, status, body, content_type="application/json"):
	response = Response(body, status=status, content_type=content_type)
	envelope_framework_errors(response=response, request=SimpleNamespace(path=path))
	return response


def _json(response):
	return json.loads(response.get_data())


class TestFrameworkErrorEnvelope(unittest.TestCase):
	def test_malformed_json_417_becomes_400_envelope(self):
		frappe_body = json.dumps({"exc_type": "DataError", "_server_messages": '["Invalid request body"]'})
		response = _rewrite("/huf/api/v1/decisions/run", 417, frappe_body)
		self.assertEqual(response.status_code, 400)
		error = _json(response)["error"]
		self.assertEqual(error["code"], "validation_error")
		self.assertTrue(error["message"] and error["request_id"])
		self.assertEqual(response.headers["X-Huf-Api-Version"], "v1")

	def test_framework_401_html_becomes_authentication_envelope(self):
		response = _rewrite("/huf/api/v1/decisions/policies", 401, "<html>Session Expired</html>", "text/html")
		self.assertEqual(response.status_code, 401)
		self.assertEqual(_json(response)["error"]["code"], "authentication_required")
		self.assertTrue(response.headers["Content-Type"].startswith("application/json"))

	def test_413_and_415_and_5xx(self):
		self.assertEqual(_json(_rewrite("/huf/api/v1/x", 413, "<html/>", "text/html"))["error"]["code"], "payload_too_large")
		self.assertEqual(_json(_rewrite("/huf/api/v1/x", 415, "<html/>", "text/html"))["error"]["code"], "unsupported_media_type")
		response = _rewrite("/huf/api/v1/x", 500, "boom", "text/plain")
		self.assertEqual((response.status_code, _json(response)["error"]["code"]), (500, "internal_error"))

	def test_existing_envelope_is_left_alone(self):
		body = json.dumps({"error": {"code": "scope_missing", "message": "m", "request_id": "r"}})
		response = _rewrite("/huf/api/v1/decisions/run", 403, body)
		self.assertEqual(response.get_data(as_text=True), body)

	def test_other_paths_and_success_are_untouched(self):
		self.assertEqual(_rewrite("/api/method/ping", 417, "frappe").get_data(as_text=True), "frappe")
		self.assertEqual(_rewrite("/huf/api/v1/x", 200, "ok").get_data(as_text=True), "ok")
		self.assertEqual(_rewrite("/huf/api/v1other", 404, "x").get_data(as_text=True), "x")


def _request(content_length=None, data=b"", is_json=True, mimetype="application/json", json_body=None):
	return SimpleNamespace(
		content_length=content_length, is_json=is_json, mimetype=mimetype, data=data,
		get_data=lambda cache=True: data, get_json=lambda silent=True: json_body,
	)


class TestRequestBodyGuards(unittest.TestCase):
	def _body(self, request):
		with mock.patch.object(decision_request.frappe, "request", request), \
			mock.patch.object(decision_request.frappe, "local", SimpleNamespace(form_dict={})):
			return decision_request.request_body()

	def test_declared_length_over_cap_is_413(self):
		with self.assertRaises(PayloadTooLargeError):
			self._body(_request(content_length=decision_request.MAX_BODY_BYTES + 1))

	def test_chunked_body_over_cap_is_413_without_a_declared_length(self):
		big = b"x" * (decision_request.MAX_BODY_BYTES + 1)
		with self.assertRaises(PayloadTooLargeError):
			self._body(_request(content_length=None, data=big))

	def test_non_json_content_type_is_415(self):
		with self.assertRaises(UnsupportedMediaTypeError):
			self._body(_request(content_length=5, data=b"hello", is_json=False, mimetype="text/plain"))

	def test_json_body_still_parsed(self):
		body = self._body(_request(content_length=10, data=b'{"a": 1}', json_body={"a": 1}))
		self.assertEqual(body, {"a": 1})
