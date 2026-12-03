"""DNS rebinding: the host is resolved once, validated, and the connection goes to that IP."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge.library.pinned_ip import resolve_pinned_ip
from huf.ai.knowledge.library.pinned_s3 import _pinned_classes, pin_s3_client
from huf.ai.knowledge.library.pinned_sftp import pin_connection


def _flip(first, then):
	"""Resolver that answers ``first`` once, then ``then`` (a rebinding server)."""
	answers = [[first], [then]]
	calls = []

	def resolver(host, port):
		calls.append(host)
		return answers[min(len(calls) - 1, 1)]

	resolver.calls = calls
	return resolver


@patch("huf.ai.knowledge.api.connection._allowed_hosts", return_value=set())
class TestPinnedIp(unittest.TestCase):
	def test_public_resolves(self, _a):
		self.assertEqual(resolve_pinned_ip("x.example", 443, lambda h, p: ["93.184.216.34"]), "93.184.216.34")

	def test_any_private_address_refused(self, _a):
		with self.assertRaises(frappe.ValidationError):
			resolve_pinned_ip("x.example", 443, lambda h, p: ["93.184.216.34", "10.0.0.5"])

	def test_literal_private_ip_refused(self, _a):
		with self.assertRaises(frappe.ValidationError):
			resolve_pinned_ip("169.254.169.254", 443)

	def test_allowlisted_private_host_ok(self, _a):
		with patch("huf.ai.knowledge.api.connection._allowed_hosts", return_value={"minio.lan"}):
			self.assertEqual(resolve_pinned_ip("minio.lan", 9000, lambda h, p: ["10.0.0.5"]), "10.0.0.5")

	def test_sftp_rebinding_connects_to_first_public_ip(self, _a):
		resolver = _flip("93.184.216.34", "10.0.0.5")
		doc = SimpleNamespace(host="files.example", port=22, name="c", get_password=lambda *a, **k: "pw")
		pinned = pin_connection(doc, resolver)
		self.assertEqual(pinned.host, "93.184.216.34")
		self.assertEqual(pinned.port, 22)
		self.assertEqual(pinned.get_password("password"), "pw")
		self.assertEqual(len(resolver.calls), 1)

	def test_sftp_private_first_answer_refused(self, _a):
		doc = SimpleNamespace(host="files.example", port=22)
		with self.assertRaises(frappe.ValidationError):
			pin_connection(doc, _flip("10.0.0.5", "93.184.216.34"))

	def test_s3_rebinding_dials_pinned_ip_keeps_hostname(self, _a):
		resolver = _flip("93.184.216.34", "127.0.0.1")
		client = MagicMock()
		pins = pin_s3_client(client, "https://s3.example:9000", resolver)
		self.assertEqual(pins, {"s3.example": "93.184.216.34"})
		https = client._endpoint.http_session._pool_classes_by_scheme["https"].ConnectionCls
		conn = https("s3.example", 9000)
		with patch("urllib3.connection.connection.create_connection", return_value=MagicMock()) as cc:
			conn._new_conn()
		self.assertEqual(cc.call_args[0][0], ("93.184.216.34", 9000))
		self.assertEqual(conn.host, "s3.example")  # SNI / cert check / Host header
		self.assertEqual(len(resolver.calls), 1)

	def test_s3_pin_refuses_private_endpoint(self, _a):
		with self.assertRaises(frappe.ValidationError):
			pin_s3_client(MagicMock(), "https://s3.example", lambda h, p: ["127.0.0.1"])

	def test_s3_redirect_host_validated_at_connect(self, _a):
		classes = _pinned_classes({}, lambda h, p: ["10.1.1.1"])
		conn = classes["https"].ConnectionCls("evil.example", 443)
		with self.assertRaises(frappe.ValidationError):
			conn._new_conn()
