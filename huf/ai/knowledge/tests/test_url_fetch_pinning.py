"""Knowledge URL ingestion connects to the address it validated, on every hop. Mock-based, no network."""

import socket
import unittest
from unittest.mock import MagicMock, patch

from huf.ai.knowledge.extractors import url as url_extractor

PUBLIC = "93.184.216.34"
PUBLIC_2 = "93.184.216.35"
PRIVATE = "169.254.169.254"


def _addrinfo(ip):
	return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]


def _resp(status, headers=None, content=b"<html><body>ok</body></html>"):
	r = MagicMock()
	r.status_code = status
	r.headers = headers or {"Content-Type": "text/html"}
	r.content = content
	return r


class TestURLFetchPinning(unittest.TestCase):
	def test_private_ip_rejected_before_any_request(self):
		with (
			patch("huf.ai.outbound.ssrf.socket.getaddrinfo", return_value=_addrinfo(PRIVATE)),
			patch("huf.ai.http_handler._send") as send,
		):
			with self.assertRaisesRegex(ValueError, "URL blocked"):
				url_extractor.fetch_pinned("http://internal.example/")
		send.assert_not_called()

	def test_rebinding_second_answer_is_never_used(self):
		"""First resolution public, any later one private: the socket still goes to the public address."""
		resolver = MagicMock(side_effect=[_addrinfo(PUBLIC), _addrinfo(PRIVATE), _addrinfo(PRIVATE)])
		dialled = []

		def fake_create_connection(address, *args, **kwargs):
			dialled.append(address[0])
			raise OSError("no network in tests")

		with (
			patch("huf.ai.outbound.ssrf.socket.getaddrinfo", resolver),
			patch("urllib3.util.connection.create_connection", side_effect=fake_create_connection),
			patch("urllib3.connection.connection.create_connection", side_effect=fake_create_connection),
		):
			with self.assertRaises(Exception):
				url_extractor.fetch_pinned("http://rebind.example/")
		self.assertTrue(dialled)
		self.assertEqual(set(dialled), {PUBLIC})
		self.assertEqual(resolver.call_count, 1)

	def test_redirect_to_private_ip_blocked(self):
		resolver = MagicMock(side_effect=[_addrinfo(PUBLIC), _addrinfo(PRIVATE)])
		with (
			patch("huf.ai.outbound.ssrf.socket.getaddrinfo", resolver),
			patch("huf.ai.http_handler._send", return_value=_resp(302, {"Location": "http://meta.example/x"})) as send,
		):
			with self.assertRaisesRegex(ValueError, "Redirect blocked"):
				url_extractor.fetch_pinned("http://public.example/")
		self.assertEqual(send.call_count, 1)

	def test_each_hop_is_sent_to_its_own_validated_ips(self):
		resolver = MagicMock(side_effect=[_addrinfo(PUBLIC), _addrinfo(PUBLIC_2)])
		responses = [_resp(301, {"Location": "/next"}), _resp(200)]
		with (
			patch("huf.ai.outbound.ssrf.socket.getaddrinfo", resolver),
			patch("huf.ai.http_handler._send", side_effect=responses) as send,
		):
			response, final_url = url_extractor.fetch_pinned("http://public.example/start")
		self.assertEqual(response.status_code, 200)
		self.assertEqual(final_url, "http://public.example/next")
		self.assertEqual([c.args[2] for c in send.call_args_list], [[PUBLIC], [PUBLIC_2]])
		self.assertTrue(all(c.kwargs["allow_redirects"] is False for c in send.call_args_list))

	def test_too_many_redirects(self):
		with (
			patch("huf.ai.outbound.ssrf.socket.getaddrinfo", return_value=_addrinfo(PUBLIC)),
			patch("huf.ai.http_handler._send", side_effect=lambda *a, **k: _resp(302, {"Location": "/loop"})),
		):
			with self.assertRaisesRegex(ValueError, "Too many redirects"):
				url_extractor.fetch_pinned("http://public.example/")

	def test_extractor_uses_pinned_fetch(self):
		with (
			patch("huf.ai.outbound.ssrf.socket.getaddrinfo", return_value=_addrinfo(PUBLIC)),
			patch("huf.ai.http_handler._send", return_value=_resp(200, content=b"<title>T</title><body>Hello</body>")),
		):
			out = url_extractor.URLExtractor().extract("http://public.example/")
		self.assertIn("Hello", out.text)
