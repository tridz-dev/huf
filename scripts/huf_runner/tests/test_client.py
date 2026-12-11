import hashlib
import hmac
import json
import unittest

from huf_runner import client as cl


class TestSigning(unittest.TestCase):
	def test_known_vector_matches_server_formula(self):
		body = b'{"a":1}'
		secret = "s3cret"
		verifier = hashlib.sha256(secret.encode()).hexdigest()
		msg = "\n".join(
			[
				"POST",
				"/api/method/huf.api.runner.heartbeat",
				"1700000000",
				"n1",
				hashlib.sha256(body).hexdigest(),
			]
		)
		expected = hmac.new(verifier.encode(), msg.encode(), hashlib.sha256).hexdigest()
		got = cl.sign(verifier, "post", "/api/method/huf.api.runner.heartbeat", 1700000000, "n1", body)
		self.assertEqual(got, expected)

	def test_headers_have_unique_nonce_and_protocol(self):
		a = cl.signed_headers("hrt_x.sec", "POST", "/p", b"")
		b = cl.signed_headers("hrt_x.sec", "POST", "/p", b"")
		self.assertNotEqual(a["X-Huf-Nonce"], b["X-Huf-Nonce"])
		self.assertEqual(a["X-Huf-Runner-Token"], "hrt_x")
		self.assertEqual(a["X-Huf-Runner-Protocol"], "1")
		self.assertNotIn("sec", json.dumps(a))  # the secret is never sent

	def test_malformed_token_rejected(self):
		for bad in ("", "nodot", ".x", "x."):
			with self.assertRaises(ValueError):
				cl.signed_headers(bad, "POST", "/p")


class TestTls(unittest.TestCase):
	def test_http_refused_by_default(self):
		with self.assertRaises(ValueError):
			cl.HufClient("http://huf.example.com", "a.b")

	def test_http_allowed_with_insecure_dev(self):
		self.assertEqual(
			cl.HufClient("http://127.0.0.1:8110/", "a.b", insecure_dev=True).base_url, "http://127.0.0.1:8110"
		)

	def test_other_schemes_and_hostless_refused(self):
		for url in ("ftp://x", "huf.example.com", "https://"):
			with self.assertRaises(ValueError):
				cl.HufClient(url, "a.b", insecure_dev=True)


class TestTransport(unittest.TestCase):
	def _client(self, status, payload):
		seen = {}

		def transport(method, path, headers, body):
			seen.update(method=method, path=path, headers=headers, body=body)
			return status, json.dumps(payload)

		c = cl.HufClient("https://h.example", "hrt_1.secret", transport=transport)
		return c, seen

	def test_unwraps_message_and_signs_path(self):
		c, seen = self._client(200, {"message": {"ok": 1}})
		self.assertEqual(c.heartbeat(), {"ok": 1})
		self.assertEqual(seen["path"], "/api/method/huf.api.runner.heartbeat")
		verifier = hashlib.sha256(b"secret").hexdigest()
		h = seen["headers"]
		self.assertEqual(
			h["X-Huf-Signature"],
			cl.sign(verifier, "POST", seen["path"], h["X-Huf-Timestamp"], h["X-Huf-Nonce"], seen["body"]),
		)

	def test_run_scoped_payload_carries_lease_token(self):
		c, seen = self._client(200, {"message": {}})
		c.post_events("R1", "LT", [{"seq": 1}], "k")
		body = json.loads(seen["body"])
		self.assertEqual((body["run_id"], body["lease_token"], body["idempotency_key"]), ("R1", "LT", "k"))

	def test_error_mapping(self):
		for status, exc in (
			(409, cl.LeaseFenced),
			(401, cl.AuthError),
			(403, cl.AuthError),
			(500, cl.ApiError),
		):
			c, _ = self._client(status, {"exception": "boom"})
			with self.assertRaises(exc):
				c.heartbeat()
		c, _ = self._client(409, {})
		self.assertTrue(issubclass(cl.LeaseFenced, cl.ApiError))
		with self.assertRaises(cl.LeaseFenced):
			c.renew_lease("R", "T")

	def test_non_json_error_body(self):
		c = cl.HufClient("https://h.example", "a.b", transport=lambda *a: (502, "<html>bad gateway</html>"))
		with self.assertRaises(cl.ApiError) as ctx:
			c.heartbeat()
		self.assertEqual(ctx.exception.status, 502)


class TestModelProxyClient(unittest.TestCase):
	def test_model_completion_posts_signed_request_to_proxy_endpoint(self):
		seen = {}

		def transport(method, path, headers, body):
			seen.update(path=path, headers=headers, body=json.loads(body))
			return 200, json.dumps({"message": {"message": {"content": "hi"}}})

		c = cl.HufClient("https://h.example", "tok.secret", transport=transport)
		out = c.model_completion("R1", "lt", {"messages": []})
		self.assertEqual(out["message"]["content"], "hi")
		self.assertEqual(seen["path"], "/api/method/huf.api.runner.model_completion")
		self.assertEqual(seen["body"], {"run_id": "R1", "lease_token": "lt", "request": {"messages": []}})
		self.assertIn("X-Huf-Signature", seen["headers"])

	def test_model_stream_parses_sse_frames_and_ignores_noise(self):
		seen = {}

		def stream(method, path, headers, body):
			seen.update(path=path, headers=headers)
			return 200, iter(
				[
					'data: {"type": "delta", "content": "a"}',
					"",
					": keepalive",
					"data: not json",
					'data: {"type": "done", "message": {"content": "a"}}',
				]
			)

		c = cl.HufClient("https://h.example", "tok.secret", stream_transport=stream)
		events = list(c.model_stream("R1", "lt", {"messages": []}))
		self.assertEqual([e["type"] for e in events], ["delta", "done"])
		self.assertEqual(seen["path"], "/api/method/huf.api.runner.model_stream")
		self.assertEqual(seen["headers"]["Accept"], "text/event-stream")

	def test_model_stream_http_errors_map_like_normal_calls(self):
		for status, exc in ((409, cl.LeaseFenced), (403, cl.AuthError), (429, cl.ApiError)):
			c = cl.HufClient(
				"https://h.example",
				"a.b",
				stream_transport=lambda *a, s=status: (s, iter([json.dumps({"exception": "no"})])),
			)
			with self.assertRaises(exc):
				list(c.model_stream("R1", "lt", {}))
