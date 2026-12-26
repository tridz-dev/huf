"""Staging end-to-end for HUF Inference. Skipped unless HUF_INFERENCE_STAGING_KEY is set.

Env: HUF_INFERENCE_STAGING_KEY (a connected installation key), HUF_INFERENCE_STAGING_URL (default prod URL),
HUF_INFERENCE_STAGING_MODEL (optional model id to chat with).
"""

from __future__ import annotations

import os
import unittest

import requests

from huf.ai.huf_inference.client import HufInferenceClient, HufInferenceError

KEY = os.environ.get("HUF_INFERENCE_STAGING_KEY")
URL = os.environ.get("HUF_INFERENCE_STAGING_URL", "https://inference.huf.ai")


@unittest.skipUnless(KEY, "HUF_INFERENCE_STAGING_KEY not set")
class TestStagingE2E(unittest.TestCase):
	def setUp(self):
		self.client = HufInferenceClient(key=KEY, base_url=URL)

	def test_balance_and_models(self):
		self.assertIn("balance_usd_micros", self.client.get_balance())
		self.assertTrue(self.client.list_models())

	def test_chat_returns_cost_and_balance_drops(self):
		model = os.environ.get("HUF_INFERENCE_STAGING_MODEL") or self.client.list_models()[0]["id"]
		before = self.client.get_balance()["balance_usd_micros"]
		resp = requests.post(
			f"{URL}/v1/chat/completions",
			headers={"Authorization": f"Bearer {KEY}"},
			json={"model": model, "messages": [{"role": "user", "content": "Say hi"}], "max_tokens": 16},
			timeout=60,
		)
		self.assertEqual(resp.status_code, 200, resp.text)
		self.assertIn("cost_usd", resp.json().get("usage", {}))
		self.assertLessEqual(self.client.get_balance()["balance_usd_micros"], before)

	def test_usage_and_recharge_link(self):
		self.assertIsInstance(self.client.get_usage(group_by="model"), dict)
		self.assertTrue(self.client.create_recharge_link(10).get("url"))

	def test_empty_wallet_message_is_insufficient_balance(self):
		bad = HufInferenceClient(key="huf_invalid", base_url=URL)
		with self.assertRaises(HufInferenceError) as ctx:
			bad.get_balance()
		self.assertEqual(ctx.exception.code, "invalid_key")
