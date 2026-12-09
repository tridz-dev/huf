"""Settings resolution and the retrying POST shared by HTTP transports (mocked HTTP)."""

import time
import unittest
from unittest.mock import patch
from urllib.error import URLError
from urllib.request import Request

from huf.ai.decision.transports.base import TransportConfigError, TransportTimeout, TransportUnavailable
from huf.ai.decision.transports.http_base import HttpSettings, parse_transport_config, post_json
from huf.ai.decision.transports.systemone_http import SystemOneTransport
from huf.ai.decision.tests._transport_helpers import SECRET, FakeOpener, deployment, patched_provider, provider


def build(dep=None, prov=None, opener=None, **kw):
	with patched_provider(prov or provider()):
		return SystemOneTransport.from_deployment(dep or deployment(), timeout=10.0, opener=opener, sleep=lambda s: None, **kw)


class TestSettings(unittest.TestCase):
	def test_url_override_beats_provider(self):
		t = build(deployment(base_url_override="https://override.example.com"))
		self.assertEqual(t.settings.url, "https://override.example.com/v1/systemone")

	def test_provider_url_and_endpoint_path(self):
		t = build(deployment(endpoint_path="custom"))
		self.assertEqual(t.settings.url, "https://api.example.com/custom")

	def test_missing_key_is_config_error_and_value_error(self):
		with self.assertRaises(TransportConfigError) as ctx:
			build(prov=provider(api_key=None))
		self.assertIsInstance(ctx.exception, ValueError)

	def test_keyless_only_for_local_provider(self):
		cfg = '{"require_key": false}'
		with self.assertRaises(TransportConfigError):
			build(deployment(transport_config_json=cfg), provider(api_key=None))
		t = build(deployment(transport_config_json=cfg), provider(api_key=None, is_local_llm=True, api_base_url="http://127.0.0.1:8000"))
		self.assertNotIn("authorization", {k.lower() for k in t.settings.headers})

	def test_custom_auth_header_and_extra_headers(self):
		cfg = '{"auth_header": "X-Api-Key", "auth_scheme": "", "headers": {"X-Org": "acme"}}'
		t = build(deployment(transport_config_json=cfg))
		self.assertEqual(t.settings.headers["X-Api-Key"], SECRET)
		self.assertEqual(t.settings.headers["X-Org"], "acme")

	def test_key_not_in_repr(self):
		t = build()
		self.assertNotIn(SECRET, repr(t.settings))
		self.assertNotIn(SECRET, repr(t.settings.url))

	def test_config_validation(self):
		bad = [
			"not json", "[]", '{"nope": 1}', '{"headers": {"Authorization": "x"}}', '{"headers": {"X-Token": "x"}}',
			'{"headers": {"X-Ok": "a\\nb"}}', '{"max_retries": -1}', '{"max_retries": true}', '{"require_key": "no"}',
			'{"auth_header": "bad header"}',
		]
		for raw in bad:
			with self.assertRaises(TransportConfigError, msg=raw):
				parse_transport_config(raw)
		self.assertEqual(parse_transport_config(None), {})
		self.assertEqual(parse_transport_config({"max_retries": 3}), {"max_retries": 3})

	def test_retries_from_config(self):
		self.assertEqual(build(deployment(transport_config_json='{"max_retries": 4}')).settings.max_retries, 4)
		self.assertEqual(build().settings.max_retries, 2)


class TestPostJson(unittest.TestCase):
	def settings(self, **kw):
		base = dict(url="https://x.example.com/p", headers={"Authorization": f"Bearer {SECRET}"}, timeout=5.0, max_retries=2)
		base.update(kw)
		return HttpSettings(**base)

	def test_retries_5xx_then_success(self):
		opener = FakeOpener((503, {}), (503, {}), (200, {"ok": 1}))
		sleeps = []
		status, body = post_json(self.settings(), {"a": 1}, opener=opener, sleep=sleeps.append)
		self.assertEqual((status, body), (200, {"ok": 1}))
		self.assertEqual(len(opener.requests), 3)
		self.assertEqual(sleeps, [0.5, 1.0])

	def test_5xx_exhausted_returns_status(self):
		opener = FakeOpener((500, {}))
		status, body = post_json(self.settings(max_retries=1), {}, opener=opener, sleep=lambda s: None)
		self.assertEqual((status, body), (500, {"error_summary": "HTTP 500"}))
		self.assertEqual(len(opener.requests), 2)

	def test_4xx_not_retried(self):
		for code in (400, 401, 429):
			opener = FakeOpener((code, {}))
			self.assertEqual(
				post_json(self.settings(), {}, opener=opener, sleep=lambda s: None),
				(code, {"error_summary": f"HTTP {code}"}),
			)
			self.assertEqual(len(opener.requests), 1)

	def test_4xx_body_is_summarised_without_credentials(self):
		body = {"error": {"message": f"Unknown model jev-9. Authorization: Bearer {SECRET}"}}
		opener = FakeOpener((400, body))
		status, result = post_json(self.settings(), {}, opener=opener, sleep=lambda s: None)
		self.assertEqual(status, 400)
		self.assertTrue(result["error_summary"].startswith("HTTP 400: Unknown model jev-9."))
		self.assertNotIn(SECRET, result["error_summary"])

	def test_4xx_summary_is_truncated(self):
		opener = FakeOpener((422, {"message": "x " * 2000}))
		_, result = post_json(self.settings(), {}, opener=opener, sleep=lambda s: None)
		self.assertLessEqual(len(result["error_summary"]), 200)

	def test_no_retry_past_deadline(self):
		opener = FakeOpener((503, {}))
		sleeps = []
		post_json(self.settings(deadline=time.monotonic() + 0.1), {}, opener=opener, sleep=sleeps.append)
		self.assertEqual((len(opener.requests), sleeps), (1, []))

	def test_timeout_and_connection_errors(self):
		with self.assertRaises(TransportTimeout):
			post_json(self.settings(), {}, opener=FakeOpener(TimeoutError()))
		with self.assertRaises(TransportTimeout):
			post_json(self.settings(), {}, opener=FakeOpener(URLError(TimeoutError())))
		with self.assertRaises(TransportUnavailable) as ctx:
			post_json(self.settings(), {}, opener=FakeOpener(URLError("refused")))
		self.assertNotIn(SECRET, str(ctx.exception))

	def test_default_sleep_is_time_sleep(self):
		with patch("time.sleep") as mock_sleep:
			post_json(self.settings(max_retries=1), {}, opener=FakeOpener((503, {}), (200, {})))
		mock_sleep.assert_called_once()


class TestHealthcheck(unittest.TestCase):
	def test_ok_and_failures(self):
		ok = build(opener=FakeOpener((200, {"answers": {"ping": {"noul": 0.5}}})))
		self.assertEqual(ok.healthcheck(), (True, "ok"))
		self.assertEqual(build(opener=FakeOpener((401, {}))).healthcheck()[0], False)
		self.assertEqual(build(opener=FakeOpener(TimeoutError())).healthcheck(), (False, "timeout"))
		ok, message = build(opener=FakeOpener((500, {}))).healthcheck()
		self.assertFalse(ok)
		self.assertNotIn(SECRET, message)


def _addrinfo(*ips):
	return [(2, 1, 6, "", (ip, 0)) for ip in ips]


class TestConnectionTimeDnsGuard(unittest.TestCase):
	"""A hostname that resolves to a private IP is refused at connect time (DNS mocked, no network)."""

	def settings(self, **kw):
		base = dict(url="http://rebind.example.com/x", headers={}, timeout=1.0, max_retries=0)
		base.update(kw)
		return HttpSettings(**base)

	def test_hostname_resolving_to_private_ip_is_rejected(self):
		for ip in ("127.0.0.1", "10.0.0.5", "169.254.169.254", "::1"):
			with self.subTest(ip=ip), patch("socket.getaddrinfo", return_value=_addrinfo(ip)), patch(
				"socket.create_connection"
			) as connect:
				with self.assertRaises(TransportConfigError):
					post_json(self.settings(), {})
				connect.assert_not_called()

	def test_any_private_answer_blocks_the_lookup(self):
		with patch("socket.getaddrinfo", return_value=_addrinfo("93.184.216.34", "10.1.1.1")), patch(
			"socket.create_connection"
		) as connect:
			with self.assertRaises(TransportConfigError):
				post_json(self.settings(), {})
			connect.assert_not_called()

	def test_connects_to_the_checked_ip_with_the_timeout(self):
		with patch("socket.getaddrinfo", return_value=_addrinfo("93.184.216.34")) as lookup, patch(
			"socket.create_connection", side_effect=ConnectionRefusedError()
		) as connect:
			with self.assertRaises(TransportUnavailable):
				post_json(self.settings(timeout=2.5), {})
		self.assertEqual(lookup.call_count, 1)
		args = connect.call_args[0]
		self.assertEqual(args[0], ("93.184.216.34", 80))
		self.assertEqual(args[1], 2.5)

	def test_local_provider_skips_the_guard(self):
		import huf.ai.decision.transports.http_base as hb

		with patch.object(hb, "urlopen", side_effect=URLError("refused")) as opened, patch(
			"socket.getaddrinfo"
		) as lookup:
			with self.assertRaises(TransportUnavailable):
				post_json(self.settings(allow_private=True), {})
		opened.assert_called_once()
		lookup.assert_not_called()

	def test_resolved_flag_follows_the_provider(self):
		self.assertFalse(build().settings.allow_private)
		self.assertTrue(build(prov=provider(is_local_llm=1)).settings.allow_private)

	def test_loopback_names_stay_reachable_like_the_save_time_rule(self):
		with patch("socket.getaddrinfo") as lookup, patch(
			"socket.create_connection", side_effect=ConnectionRefusedError()
		) as connect:
			for host in ("localhost", "127.0.0.1"):
				with self.assertRaises(TransportUnavailable):
					post_json(self.settings(url=f"http://{host}:9/x"), {})
			lookup.assert_not_called()
		self.assertEqual(connect.call_args[0][0], ("127.0.0.1", 9))


class TestRedirectGuard(unittest.TestCase):
	def test_redirect_to_loopback_is_refused(self):
		from huf.ai.decision.transports.http_base import _NoLoopbackRedirect
		from huf.ai.provider_security import PrivateAddressError

		req = Request("https://api.example.com/v1", data=b"{}")
		for target in ("http://localhost:8000/x", "http://127.0.0.1/x", "http://[::1]/x"):
			with self.assertRaises(PrivateAddressError):
				_NoLoopbackRedirect().redirect_request(req, None, 302, "Found", {}, target)
