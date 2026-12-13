"""GW-32: capability-flag accuracy for providers whose send_reply is text-only.

WhatsApp, Messenger, and Instagram (which inherits Messenger's send_reply)
previously declared supports_media_reply=True even though no send_reply
implementation for any of them ever sends anything but a text message. This
asserts the flag now reflects reality; flip it back only alongside a real
media-send implementation in the corresponding adapter's send_reply.
"""

from __future__ import annotations

import unittest

from huf.ai.gateway_adapters.instagram import InstagramGatewayAdapter
from huf.ai.gateway_adapters.messenger import MessengerGatewayAdapter
from huf.ai.gateway_adapters.whatsapp import WhatsAppGatewayAdapter


class TestMediaReplyCapabilityFlagsMatchImplementation(unittest.TestCase):
	def test_whatsapp_does_not_claim_media_reply_support(self):
		self.assertFalse(WhatsAppGatewayAdapter.capabilities.supports_media_reply)

	def test_messenger_does_not_claim_media_reply_support(self):
		self.assertFalse(MessengerGatewayAdapter.capabilities.supports_media_reply)

	def test_instagram_does_not_claim_media_reply_support(self):
		self.assertFalse(InstagramGatewayAdapter.capabilities.supports_media_reply)

	def test_text_reply_capability_is_unaffected(self):
		"""Regression guard: the flag correction must not touch the adjacent
		supports_text_reply/supports_thread_reply flags, which do match
		implemented behavior."""
		for adapter_cls in (WhatsAppGatewayAdapter, MessengerGatewayAdapter, InstagramGatewayAdapter):
			self.assertTrue(adapter_cls.capabilities.supports_text_reply)
			self.assertTrue(adapter_cls.capabilities.supports_thread_reply)


if __name__ == "__main__":
	unittest.main()
