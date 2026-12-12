# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Tests for the read-only external HTTP knowledge backend.

Unit tests run a real local HTTP server on 127.0.0.1 (allowlisted through site_config) and
exercise mapping, auth, timeouts, size caps, redirects and SSRF denial. The integration
class needs a bench (Knowledge Source Select option, validation, test_connection).
"""

import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import frappe

from huf.ai.knowledge.backends import _BUILTIN_BACKENDS, get_backend
from huf.ai.knowledge.backends import external_http_backend as eh
from huf.ai.knowledge.backends.external_http_backend import (
	ExternalHTTPBackend,
	ExternalHTTPError,
	NotSupportedError,
	jsonpath_get,
)
from huf.ai.knowledge.filters import UnsupportedFilterError
from huf.testing.series_retry import delete_doc_retrying_1020

RESULTS = {
	"data": {
		"hits": [
			{"id": "a", "text": "alpha", "score": 0.4, "meta": {"k": 1}, "link": "https://x/a", "name": "A"},
			{"id": "b", "text": "beta", "score": 0.9, "link": "https://x/b"},
			{"id": "c", "text": "", "score": 1.0},
		]
	}
}


class _Handler(BaseHTTPRequestHandler):
	seen: list = []
	mode = "ok"

	def log_message(self, *a):
		pass

	def _reply(self, code, body=b"", headers=None):
		self.send_response(code)
		for k, v in (headers or {}).items():
			self.send_header(k, v)
		self.send_header("Content-Length", str(len(body)))
		self.end_headers()
		self.wfile.write(body)

	def _handle(self):
		length = int(self.headers.get("Content-Length") or 0)
		body = self.rfile.read(length) if length else b""
		type(self).seen.append({"path": self.path, "headers": dict(self.headers), "body": body})
		mode = type(self).mode
		if mode == "redirect":
			return self._reply(302, headers={"Location": "http://127.0.0.1:1/x"})
		if mode == "slow":
			time.sleep(1.5)
		if mode == "bad_json":
			return self._reply(200, b"not json")
		if mode == "big":
			return self._reply(200, b"[" + b"1," * 3000 + b"1]")
		if mode == "error":
			return self._reply(500, b"boom")
		self._reply(200, json.dumps(RESULTS).encode())

	do_GET = do_POST = _handle


MAPPING = {
	"results": "$.data.hits",
	"content": "$.text",
	"score": "$.score",
	"id": "$.id",
	"title": "$.name",
	"url": "$.link",
	"metadata": "$.meta",
}


class _ServerCase(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
		cls.url = f"http://127.0.0.1:{cls.server.server_port}/search"
		threading.Thread(target=cls.server.serve_forever, daemon=True).start()

	@classmethod
	def tearDownClass(cls):
		cls.server.shutdown()
		cls.server.server_close()

	def setUp(self):
		_Handler.seen = []
		_Handler.mode = "ok"
		self._conf = patch.dict(frappe.conf, {eh.ALLOWED_HOSTS_CONF: ["127.0.0.1"]}, clear=False)
		self._conf.start()

	def tearDown(self):
		self._conf.stop()

	def make(self, secret="", **over):
		cfg = {"endpoint_url": self.url, "response_mapping": MAPPING, "timeout_ms": 1000}
		cfg.update(over)
		backend = ExternalHTTPBackend()
		with patch.object(ExternalHTTPBackend, "_load_secret", return_value=secret):
			backend.initialize("Src", cfg)
		return backend


class TestExternalHTTPSearch(_ServerCase):
	def test_registered_builtin_and_read_only(self):
		self.assertIn("external_http", _BUILTIN_BACKENDS)
		self.assertIs(get_backend("external_http"), ExternalHTTPBackend)
		b = self.make()
		self.assertTrue(b.read_only)
		with self.assertRaises(NotSupportedError):
			b.add_chunks([{}])
		with self.assertRaises(NotSupportedError):
			b.delete_chunks("x")
		with self.assertRaises(NotSupportedError):
			b.clear()

	def test_mapping_ranking_and_skips_empty(self):
		res = self.make().search("hello", top_k=5)
		self.assertEqual([r.chunk_id for r in res], ["b", "a"])
		self.assertEqual(res[0].ref, "https://x/b")
		self.assertEqual(res[1].title, "A")
		self.assertEqual(res[1].metadata["k"], 1)
		self.assertEqual(res[0].score_kind, "unknown")

	def test_top_k_and_template_types(self):
		b = self.make()
		self.assertEqual(len(b.search("q {user}", top_k=1)), 1)
		body = json.loads(_Handler.seen[0]["body"])
		self.assertEqual(body, {"query": "q {user}", "top_k": 1})

	def test_empty_query_makes_no_request(self):
		self.assertEqual(self.make().search("  "), [])
		self.assertEqual(_Handler.seen, [])

	def test_get_method_params(self):
		self.make(method="GET").search("hi", top_k=2)
		self.assertIn("query=hi", _Handler.seen[0]["path"])
		self.assertIn("top_k=2", _Handler.seen[0]["path"])

	def test_bearer_header_basic_auth(self):
		self.make(secret="s3cretvalue", auth_type="bearer").search("q")
		self.assertEqual(_Handler.seen[-1]["headers"]["Authorization"], "Bearer s3cretvalue")
		self.make(secret="s3cretvalue", auth_type="header", auth_header_name="X-Key").search("q")
		self.assertEqual(_Handler.seen[-1]["headers"]["X-Key"], "s3cretvalue")
		self.make(secret="pw12345", auth_type="basic", auth_username="u").search("q")
		self.assertTrue(_Handler.seen[-1]["headers"]["Authorization"].startswith("Basic "))

	def test_auth_without_secret_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			self.make(secret="", auth_type="bearer")

	def test_identity_only_when_configured(self):
		tpl = {"query": "{query}", "user": "{user}"}
		self.make(request_template=tpl).search("q")
		self.assertEqual(json.loads(_Handler.seen[-1]["body"])["user"], {})
		b = self.make(request_template=tpl, forward_identity=["user", "source"], audit_identity=True)
		with patch.object(frappe, "logger") as logger:
			b.search("q")
		sent = json.loads(_Handler.seen[-1]["body"])["user"]
		self.assertEqual(set(sent), {"user", "source"})
		self.assertIn("['user', 'source']", logger.return_value.info.call_args[0][0])

	def test_errors_are_masked_and_typed(self):
		for mode, text in (
			("error", "HTTP 500"),
			("bad_json", "not valid JSON"),
			("big", "exceeds"),
			("redirect", "Redirect"),
		):
			_Handler.mode = mode
			b = self.make(secret="topsecretvalue", auth_type="bearer", max_response_bytes=1024)
			with self.assertRaises(ExternalHTTPError) as cm:
				b.search("q")
			self.assertIn(text, str(cm.exception))
			self.assertNotIn("topsecretvalue", str(cm.exception))
		self.assertEqual(len(_Handler.seen), 4)  # redirect target never requested

	def test_timeout(self):
		_Handler.mode = "slow"
		with self.assertRaises(ExternalHTTPError):
			self.make(timeout_ms=200).search("q")

	def test_filters_rejected_by_default_and_forwarded_when_declared(self):
		with self.assertRaises(UnsupportedFilterError):
			self.make().search("q", filters={"a": 1})
		b = self.make(filter_operators=["eq", "in"], request_template={"query": "{query}", "f": "{filters}"})
		b.search("q", filters={"a": 1})
		self.assertEqual(json.loads(_Handler.seen[-1]["body"])["f"], {"field": "a", "op": "eq", "value": 1})
		with self.assertRaises(UnsupportedFilterError):
			b.search_with_filter("q", spec={"field": "a", "op": "gt", "value": 1})

	def test_test_connection(self):
		self.assertEqual(self.make().test_connection(), (True, "Connected"))
		_Handler.mode = "error"
		ok, msg = self.make().test_connection()
		self.assertFalse(ok)
		self.assertIn("500", msg)


class TestExternalHTTPSecurity(unittest.TestCase):
	def _backend(self, url):
		b = ExternalHTTPBackend()
		with patch.object(ExternalHTTPBackend, "_load_secret", return_value=""):
			b.initialize("Src", {"endpoint_url": url, "response_mapping": MAPPING})
		return b

	def test_private_and_loopback_blocked(self):
		for url in (
			"http://127.0.0.1:9/x",
			"http://169.254.169.254/latest",
			"http://10.0.0.5/x",
			"http://[::1]/x",
		):
			with self.assertRaises(ExternalHTTPError) as cm:
				self._backend(url).search("q")
			self.assertIn("SSRF", str(cm.exception))

	def test_allowlisted_host_resolving_is_pinned_not_rechecked(self):
		with (
			patch.dict(frappe.conf, {eh.ALLOWED_HOSTS_CONF: ["svc.internal"]}, clear=False),
			patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("10.1.2.3", 0))]),
		):
			self.assertEqual(eh._resolve("http://svc.internal/x"), ["10.1.2.3"])
		with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("10.1.2.3", 0))]):
			with self.assertRaises(ExternalHTTPError):
				eh._resolve("http://svc.internal/x")

	def test_non_http_scheme_blocked(self):
		with self.assertRaises(ValueError):
			ExternalHTTPBackend.validate_config(
				{"endpoint_url": "file:///etc/passwd", "response_mapping": MAPPING}
			)


class TestExternalHTTPConfig(unittest.TestCase):
	base = {"endpoint_url": "https://example.com/s", "response_mapping": MAPPING}

	def check(self, **over):
		return ExternalHTTPBackend.validate_config({**self.base, **over})

	def test_valid_defaults(self):
		cfg = self.check()
		self.assertEqual(cfg["method"], "POST")
		self.assertEqual(cfg["timeout_ms"], 5000)

	def test_validation_errors_actionable(self):
		cases = [
			({"endpoint_url": "https://u:p@example.com"}, "credentials"),
			({"method": "PUT"}, "method"),
			({"auth_type": "digest"}, "auth_type"),
			({"timeout_ms": 5}, "timeout_ms"),
			({"request_template": {"q": "x"}}, "{query}"),
			({"request_template": "{bad"}, "valid JSON"),
			({"response_mapping": {}}, "response_mapping is required"),
			({"response_mapping": {"results": "$.r"}}, "content"),
			({"response_mapping": {"results": "$.r", "content": "$..x"}}, "response_mapping.content"),
			({"response_mapping": {"results": "$.r", "content": "$.c", "zzz": "$.a"}}, "unknown key"),
			({"filter_operators": ["like"]}, "unknown operators"),
			({"forward_identity": ["password"]}, "unknown fields"),
			({"score_kind": "foo"}, "score_kind"),
		]
		for over, text in cases:
			with self.assertRaises(ValueError) as cm:
				self.check(**over)
			self.assertIn(text, str(cm.exception), over)

	def test_json_string_inputs_accepted(self):
		cfg = self.check(response_mapping=json.dumps(MAPPING), request_template='{"query": "{query}"}')
		self.assertEqual(cfg["request_template"], {"query": "{query}"})

	def test_jsonpath(self):
		data = {"a": [{"b": 1}, {"b": 2}], "k-x": 3}
		self.assertEqual(jsonpath_get(data, "$.a[*].b"), [1, 2])
		self.assertEqual(jsonpath_get(data, "a[1].b"), [2])
		self.assertEqual(jsonpath_get(data, "$['k-x']"), [3])
		self.assertEqual(jsonpath_get(data, "$.a[9]"), [])
		self.assertEqual(jsonpath_get(data, "$.nope.deeper"), [])

	def test_schema_keys(self):
		keys = {f["key"] for f in ExternalHTTPBackend.get_advanced_config_schema()}
		self.assertTrue({"endpoint_url", "request_template", "response_mapping", "auth_type"} <= keys)


class TestExternalHTTPSourceIntegration(_ServerCase):
	"""Needs a bench: DocType option, validation, status, test_connection, retriever path."""

	NAME = "T02PR16 External Source"

	def setUp(self):
		super().setUp()

	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	def _doc(self, **cfg):
		config = {
			"endpoint_url": self.url,
			"response_mapping": MAPPING,
			"auth_type": "bearer",
			"timeout_ms": 1000,
		}
		config.update(cfg)
		return frappe.get_doc(
			{
				"doctype": "Knowledge Source",
				"source_name": self.NAME,
				"knowledge_type": "external_http",
				"advanced_config": json.dumps(config),
				"external_secret": "tok-123456",
			}
		)

	def test_select_option_status_and_secret(self):
		doc = self._doc().insert()
		self.assertEqual(doc.status, "Ready")
		self.assertEqual(doc.get_password("external_secret"), "tok-123456")
		self.assertNotIn("tok-123456", doc.advanced_config)

	def test_invalid_mapping_rejected_on_save(self):
		with self.assertRaises(frappe.ValidationError):
			self._doc(response_mapping={"results": "$.r"}).insert()

	def test_test_connection_endpoint_and_search(self):
		from huf.huf.doctype.knowledge_source.knowledge_source import test_connection

		self._doc().insert()
		out = test_connection(self.NAME)
		self.assertTrue(out["success"], out)
		self.assertEqual(_Handler.seen[-1]["headers"]["Authorization"], "Bearer tok-123456")
		_Handler.mode = "error"
		self.assertFalse(test_connection(self.NAME)["success"])

	def test_retriever_flow_and_regression_of_other_types(self):
		from huf.ai.knowledge.indexer import _build_backend_config

		doc = self._doc().insert()
		backend = get_backend("external_http")()
		backend.initialize(doc.name, _build_backend_config(doc))
		self.assertEqual([r.chunk_id for r in backend.search("x")], ["b", "a"])
		other = frappe.get_doc(
			{"doctype": "Knowledge Source", "source_name": self.NAME + " fts", "knowledge_type": "sqlite_fts"}
		).insert()
		self.assertEqual(other.status, "Pending")


class TestExternalHTTPReadOnlyInputs(_ServerCase):
	def test_knowledge_input_rejected_for_read_only_source(self):
		import json as _json

		src = frappe.get_doc(
			{
				"doctype": "Knowledge Source",
				"source_name": "ro-ext-http-test",
				"knowledge_type": "external_http",
				"advanced_config": _json.dumps(
					{
						"endpoint_url": "https://example.com/search",
						"request_template": {"query": "{query}"},
						"response_mapping": {"results": "$.r", "content": "$.t"},
					}
				),
			}
		).insert(ignore_permissions=True)
		try:
			with self.assertRaises(frappe.ValidationError):
				frappe.get_doc(
					{
						"doctype": "Knowledge Input",
						"knowledge_source": src.name,
						"input_type": "Text",
						"text": "hello",
					}
				).insert(ignore_permissions=True)
		finally:
			delete_doc_retrying_1020("Knowledge Source", src.name)
