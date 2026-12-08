"""Error classes and status classification for decision transports."""

import unittest

from huf.ai.decision.transports.base import (
	TransportAuthError,
	TransportConfigError,
	TransportError,
	TransportProtocolError,
	TransportTimeout,
	TransportUnavailable,
	classify_status,
)


class TestErrors(unittest.TestCase):
	def test_builtin_bases_for_backend_mapping(self):
		self.assertIsInstance(TransportTimeout(), TimeoutError)
		self.assertIsInstance(TransportUnavailable(), ConnectionError)
		self.assertIsInstance(TransportAuthError(), PermissionError)
		self.assertIsInstance(TransportConfigError("x"), ValueError)
		for cls in (TransportTimeout, TransportUnavailable, TransportAuthError, TransportConfigError, TransportProtocolError):
			self.assertTrue(issubclass(cls, TransportError))

	def test_codes_and_retry_flags(self):
		self.assertEqual((TransportTimeout().code, TransportTimeout().retryable), ("timeout", True))
		self.assertEqual((TransportUnavailable().code, TransportUnavailable().retryable), ("unavailable", True))
		auth = TransportAuthError(status=403)
		self.assertEqual((auth.code, auth.status, auth.retryable), ("auth_failed", 403, False))
		self.assertEqual((TransportConfigError("x").code, TransportConfigError("x").retryable), ("config", False))
		self.assertEqual((TransportProtocolError().code, TransportProtocolError().retryable), ("invalid_response", False))


class TestClassifyStatus(unittest.TestCase):
	def test_table(self):
		table = {
			200: ("ok", False), 400: ("bad_request", False), 401: ("auth_failed", False),
			403: ("auth_failed", False), 404: ("bad_request", False), 408: ("timeout", True),
			409: ("bad_request", False), 422: ("bad_request", False), 429: ("rate_limited", True),
			500: ("unavailable", True), 502: ("unavailable", True), 503: ("unavailable", True), 504: ("unavailable", True),
		}
		for status, expected in table.items():
			self.assertEqual(classify_status(status), expected, status)
