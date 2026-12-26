"""HUF Inference gateway client: request shapes and error mapping (HTTP mocked)."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from huf.ai.huf_inference.client import DEFAULT_BASE_URL, HufInferenceClient, HufInferenceError

_PATCH = "huf.ai.huf_inference.client.requests.request"


def _resp(status=200, body=None, headers=None):
	r = MagicMock()
	r.status_code = status
	r.headers = headers or {}
	r.json.return_value = body if body is not None else {}
	return r


def _err(status, code, message="boom", headers=None):
	return _resp(status, {"error": {"message": message, "type": "x", "code": code}}, headers)


class TestHufInferenceClient(unittest.TestCase):
	def setUp(self):
		self.client = HufInferenceClient(key="huf_live_abc")

	def _call(self, response, fn):
		with patch(_PATCH, return_value=response) as m:
			result = fn()
		return result, m

	def test_request_otp(self):
		result, m = self._call(_resp(202, {}), lambda: HufInferenceClient().request_otp("a@b.co"))
		args, kwargs = m.call_args
		self.assertEqual(args[0], "POST")
		self.assertEqual(args[1], f"{DEFAULT_BASE_URL}/account/otp/request")
		self.assertEqual(kwargs["json"], {"email": "a@b.co"})
		self.assertNotIn("Authorization", kwargs["headers"])

	def test_verify_otp_returns_key(self):
		body = {"account_id": "a", "installation_id": "i", "key": "huf_live_x", "key_prefix": "huf_live_x"}
		result, m = self._call(
			_resp(200, body),
			lambda: HufInferenceClient().verify_otp(
				"a@b.co", "123456", "My HUF", huf_version="1.0", installation_url="https://x.example"
			),
		)
		self.assertEqual(result["key"], "huf_live_x")
		self.assertEqual(
			m.call_args.kwargs["json"],
			{
				"email": "a@b.co",
				"code": "123456",
				"installation_name": "My HUF",
				"installation_url": "https://x.example",
				"huf_version": "1.0",
			},
		)

	def test_balance_sends_bearer(self):
		body = {"balance_usd_micros": 5, "reserved_usd_micros": 0, "currency": "USD", "low_balance_threshold": 1}
		result, m = self._call(_resp(200, body), self.client.get_balance)
		self.assertEqual(result, body)
		self.assertEqual(m.call_args.args[1], f"{DEFAULT_BASE_URL}/account/balance")
		self.assertEqual(m.call_args.kwargs["headers"]["Authorization"], "Bearer huf_live_abc")

	def test_models(self):
		result, m = self._call(_resp(200, {"data": [{"id": "gpt-x"}]}), self.client.list_models)
		self.assertEqual(result, [{"id": "gpt-x"}])
		self.assertEqual(m.call_args.args[1], f"{DEFAULT_BASE_URL}/v1/models")

	def test_usage_params(self):
		_, m = self._call(
			_resp(200, {"data": []}),
			lambda: self.client.get_usage(from_="2026-12-01", to="2026-12-13", group_by="model"),
		)
		self.assertEqual(m.call_args.kwargs["params"], {"from": "2026-12-01", "to": "2026-12-13", "group_by": "model"})

	def test_recharge_link(self):
		body = {"url": "https://pay.example/x", "expires_at": "2026-12-13T10:00:00Z"}
		result, m = self._call(_resp(200, body), lambda: self.client.create_recharge_link(25))
		self.assertEqual(result, body)
		self.assertEqual(m.call_args.kwargs["json"], {"amount_usd": 25})

	def test_recharge_order(self):
		body = {"order_id": "order_1", "key_id": "k", "amount": 1180, "currency": "INR"}
		result, m = self._call(_resp(200, body), lambda: self.client.create_recharge_order(10))
		self.assertEqual(result, body)
		self.assertEqual(m.call_args.args[1], f"{DEFAULT_BASE_URL}/account/recharge/order")
		self.assertEqual(m.call_args.kwargs["json"], {"amount_usd": 10})

	def test_recharge_order_404_is_not_supported(self):
		with patch(_PATCH, return_value=_resp(404, {})):
			with self.assertRaises(HufInferenceError) as ctx:
				self.client.create_recharge_order(10)
		self.assertEqual(ctx.exception.code, "not_supported")

	def test_recharge_terms_are_public(self):
		terms = {"fee_bps": 1, "fee_fixed_micros": 2, "min_recharge_micros": 3, "gst_bps": 4}
		result, m = self._call(_resp(200, terms), lambda: HufInferenceClient().get_recharge_terms())
		self.assertEqual(result, terms)
		self.assertEqual(m.call_args.args[:2], ("GET", f"{DEFAULT_BASE_URL}/v1/pricing/recharge"))
		self.assertNotIn("Authorization", m.call_args.kwargs["headers"])

	def test_mock_payment_and_payments(self):
		result, m = self._call(_resp(200, {"status": "paid"}), lambda: HufInferenceClient().complete_mock_payment("o1"))
		self.assertEqual(m.call_args.args[1], f"{DEFAULT_BASE_URL}/mock/razorpay/pay")
		self.assertEqual(m.call_args.kwargs["json"], {"order_id": "o1"})
		self.assertNotIn("Authorization", m.call_args.kwargs["headers"])
		result, m = self._call(_resp(200, {"data": []}), lambda: self.client.get_payments())
		self.assertEqual(result, {"data": []})
		self.assertEqual(m.call_args.args[:2], ("GET", f"{DEFAULT_BASE_URL}/account/payments"))

	def test_error_codes_map_to_one_exception(self):
		cases = [
			(401, "invalid_key"),
			(402, "insufficient_balance"),
			(403, "spend_cap_reached"),
			(403, "key_revoked"),
			(404, "model_unavailable"),
			(502, "upstream_error"),
		]
		for status, code in cases:
			with self.subTest(code=code):
				with patch(_PATCH, return_value=_err(status, code, "msg")):
					with self.assertRaises(HufInferenceError) as ctx:
						self.client.get_balance()
				self.assertEqual(ctx.exception.code, code)
				self.assertEqual(ctx.exception.status, status)
				self.assertEqual(ctx.exception.message, "msg")

	def test_rate_limited_carries_retry_after(self):
		with patch(_PATCH, return_value=_err(429, "rate_limited", headers={"Retry-After": "7"})):
			with self.assertRaises(HufInferenceError) as ctx:
				self.client.get_balance()
		self.assertEqual(ctx.exception.retry_after, 7)

	def test_non_json_error_body(self):
		r = _resp(503)
		r.json.side_effect = ValueError("no json")
		with patch(_PATCH, return_value=r):
			with self.assertRaises(HufInferenceError) as ctx:
				self.client.get_balance()
		self.assertEqual(ctx.exception.status, 503)
		self.assertEqual(ctx.exception.code, "upstream_error")

	def test_network_failure_maps_to_exception(self):
		import requests

		with patch(_PATCH, side_effect=requests.ConnectionError("down")):
			with self.assertRaises(HufInferenceError) as ctx:
				self.client.get_balance()
		self.assertEqual(ctx.exception.code, "upstream_error")

	def test_authenticated_call_without_key_raises(self):
		with self.assertRaises(HufInferenceError) as ctx:
			HufInferenceClient().get_balance()
		self.assertEqual(ctx.exception.code, "invalid_key")
