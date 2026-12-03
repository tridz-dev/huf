"""G4: no signed media URL survives into a stored Gateway Event raw_payload, whatever shape the message has."""

import json
import unittest

from huf.ai.gateway_adapters import whatsapp_inbound as inbound

SIGNED = "https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=1&ext=2&hash=3&access_token=EAAB123secret"
CDN = "https://scontent.whatsapp.net/v/t61/abc.jpg?oh=00_sig&oe=1"


def _blob(msg):
	return json.dumps(inbound.scrub_pii(msg))


class TestSignedMediaUrlsAreNeverStored(unittest.TestCase):
	def test_top_level_media_url_still_dropped(self):
		out = inbound.scrub_pii({"type": "document", "document": {"id": "M", "url": SIGNED, "filename": "a.pdf"}})
		self.assertEqual(out["document"], {"id": "M", "filename": "a.pdf"})

	def test_media_nested_in_an_edit_message_is_scrubbed(self):
		msg = {
			"type": "edit",
			"edit": {"original_message_id": "wamid.O", "message": {"type": "image", "image": {"id": "M", "url": SIGNED}}},
		}
		blob = _blob(msg)
		self.assertNotIn("access_token", blob)
		self.assertNotIn("lookaside", blob)
		self.assertIn("wamid.O", blob)

	def test_media_urls_in_context_and_interactive_are_scrubbed(self):
		msg = {
			"type": "interactive",
			"context": {"id": "wamid.Y", "referred_product": {"thumbnail": CDN}},
			"interactive": {"type": "nfm_reply", "nfm_reply": {"body": "see " + SIGNED}},
		}
		blob = _blob(msg)
		for leak in ("access_token", "lookaside", "oh=00_sig", "scontent.whatsapp.net"):
			self.assertNotIn(leak, blob)
		self.assertIn("wamid.Y", blob)

	def test_media_urls_in_a_list_of_media_objects_are_scrubbed(self):
		msg = {"type": "unsupported", "extras": [{"image": {"id": "1", "link": SIGNED}}, {"video": {"url": CDN}}]}
		blob = _blob(msg)
		self.assertNotIn("lookaside", blob)
		self.assertNotIn("whatsapp.net", blob)

	def test_ordinary_links_the_customer_typed_are_kept(self):
		msg = {"type": "text", "text": {"body": "see https://example.com/menu?id=3 and https://www.facebook.com/ads/x"}}
		self.assertEqual(inbound.scrub_pii(msg)["text"], msg["text"])

	def test_input_is_not_mutated(self):
		msg = {"type": "edit", "edit": {"message": {"image": {"url": SIGNED}}}}
		inbound.scrub_pii(msg)
		self.assertEqual(msg["edit"]["message"]["image"]["url"], SIGNED)


if __name__ == "__main__":
	unittest.main()
