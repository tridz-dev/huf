# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Limited-time-offer (LTO) template create + send components (pure Python, no frappe).

Meta rules: https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/marketing-templates/limited-time-offer-templates
(MARKETING only, no footer, text max 16, body max 600, IMAGE/VIDEO header, send param ``expiration_time_ms``).
"""

import time
import unittest

from huf.ai.gateway_adapters import whatsapp_templates as wt

NOW_MS = 1_800_000_000_000
HOUR_MS = 3_600_000


COPY = {"type": "COPY_CODE", "example": "SAVE25"}
URL = {"type": "URL", "text": "Shop", "url": "https://x.example/o?c={{1}}", "example": "https://x.example/o?c=abc"}


def _spec(**over):
	payload = {
		"template_name": "huf_lto_t1", "category": "MARKETING", "language_code": "en_US",
		"body": "Hello {{1}}, our sale ends soon.", "sample_values": ["Ann"],
		"header_type": "IMAGE", "header_handle": "4::aW1n",
		"limited_time_offer": {"text": "Sale ends", "has_expiration": True},
		"buttons": [COPY, URL],
	}
	payload.update(over)
	return wt.validate_template_spec(payload)


def _codes(**over):
	return {e["code"] for e in _spec(**over)[1]}


class LtoCreateTest(unittest.TestCase):
	def test_valid_spec_and_components(self):
		spec, errors = _spec()
		self.assertEqual(errors, [])
		self.assertEqual(spec["limited_time_offer"], {"text": "Sale ends", "has_expiration": True})
		comps = wt.build_meta_components(spec)
		self.assertEqual([c["type"] for c in comps], ["HEADER", "limited_time_offer", "BODY", "BUTTONS"])
		self.assertEqual(comps[1], {"type": "limited_time_offer", "limited_time_offer": {"text": "Sale ends", "has_expiration": True}})

	def test_copy_code_then_url_buttons_required(self):
		# verified live 2026-11-29: Meta 100/2388191 "COPY_CODE is required at index 0" then "URL is required at index 1
		# when limited-time offer is present"
		self.assertIn("lto_buttons_required", _codes(buttons=[]))
		self.assertIn("lto_buttons_required", _codes(buttons=[COPY]))
		self.assertIn("lto_buttons_required", _codes(buttons=[URL, COPY]))
		self.assertNotIn("lto_buttons_required", _codes(buttons=[COPY, URL]))

	def test_no_expiration_does_not_force_copy_code(self):
		self.assertNotIn("lto_buttons_required", _codes(buttons=[], limited_time_offer={"text": "Sale", "has_expiration": False}))

	def test_marketing_only(self):
		self.assertIn("lto_category_marketing_only", _codes(category="UTILITY"))

	def test_header_must_be_image_or_video(self):
		self.assertIn("lto_header_type", _codes(header_type="", header_handle=""))
		self.assertIn("lto_header_type", _codes(header_type="TEXT", header="Hi", header_handle=""))
		self.assertIn("lto_header_type", _codes(header_type="DOCUMENT", header_handle="4::x"))
		self.assertNotIn("lto_header_type", _codes(header_type="VIDEO"))

	def test_text_limits(self):
		self.assertIn("lto_text_too_long", _codes(limited_time_offer={"text": "x" * 17, "has_expiration": True}))
		self.assertNotIn("lto_text_too_long", _codes(limited_time_offer={"text": "x" * 16, "has_expiration": True}))
		self.assertIn("lto_text_required", _codes(limited_time_offer={"text": " ", "has_expiration": True}))
		self.assertIn("lto_text_invalid", _codes(limited_time_offer={"text": "a\nb", "has_expiration": True}))

	def test_has_expiration_must_be_bool(self):
		self.assertIn("lto_invalid", _codes(limited_time_offer={"text": "Sale", "has_expiration": "yes"}))

	def test_only_one_lto(self):
		two = [{"text": "A", "has_expiration": True}, {"text": "B", "has_expiration": True}]
		self.assertIn("lto_multiple", _codes(limited_time_offer=two))
		spec, errors = _spec(limited_time_offer=[{"text": "A", "has_expiration": True}])
		self.assertEqual(errors, [])
		self.assertEqual(spec["limited_time_offer"]["text"], "A")

	def test_no_footer_no_carousel(self):
		self.assertIn("lto_footer_not_allowed", _codes(footer="bye"))
		self.assertIn("lto_carousel_not_allowed", _codes(cards=[{}, {}]))

	def test_body_limit_600(self):
		self.assertIn("lto_body_too_long", _codes(body="x" * 601, sample_values=[]))
		self.assertNotIn("lto_body_too_long", _codes(body="x" * 600, sample_values=[]))

	def test_plain_template_unchanged(self):
		spec, errors = _spec(limited_time_offer=None, footer="bye", buttons=[])
		self.assertEqual(errors, [])
		self.assertEqual(spec["limited_time_offer"], None)
		self.assertNotIn("limited_time_offer", [c["type"] for c in wt.build_meta_components(spec)])

	def test_lto_in_non_dict_is_invalid(self):
		self.assertIn("lto_invalid", _codes(limited_time_offer="Sale"))


META_COMPS = [
	{"type": "HEADER", "format": "IMAGE"},
	{"type": "limited_time_offer", "limited_time_offer": {"text": "Sale ends", "has_expiration": True}},
	{"type": "BODY", "text": "Hello {{1}}"},
	{"type": "BUTTONS", "buttons": [{"type": "COPY_CODE", "example": "SAVE25"}]},
]
HDR = [{"type": "image", "link": "https://cdn.example/a.png"}]


def _send(lto, comps=META_COMPS, now_ms=NOW_MS):
	return wt.build_send_components(comps, ["Ann"], HDR, None, None, lto, now_ms=now_ms)


class LtoSendTest(unittest.TestCase):
	def test_payload_shape_and_order(self):
		comps, errors = _send({"expiration_time_ms": NOW_MS + 2 * HOUR_MS})
		self.assertEqual(errors, [])
		self.assertEqual([c["type"] for c in comps], ["header", "body", "limited_time_offer"])
		self.assertEqual(comps[2], {"type": "limited_time_offer", "parameters": [
			{"type": "limited_time_offer", "limited_time_offer": {"expiration_time_ms": NOW_MS + 2 * HOUR_MS}}]})

	def test_expiry_required(self):
		for given in (None, {}, [], {"expiration_time_ms": None}):
			_, errors = _send(given)
			self.assertEqual({e["code"] for e in errors}, {"lto_expiry_required"}, given)

	def test_expiry_must_be_future(self):
		for ms in (NOW_MS, NOW_MS - 1, NOW_MS - HOUR_MS):
			_, errors = _send({"expiration_time_ms": ms})
			self.assertEqual({e["code"] for e in errors}, {"lto_expiry_past"}, ms)

	def test_expiry_must_be_integer_ms(self):
		for bad in (True, 1.5, "soon", [1], -5):
			_, errors = _send({"expiration_time_ms": bad})
			self.assertEqual({e["code"] for e in errors}, {"lto_expiry_invalid"}, bad)
		_, errors = _send({"expiration_time_ms": 1_800_000_000})  # seconds, not ms
		self.assertEqual({e["code"] for e in errors}, {"lto_expiry_not_ms"})

	def test_expiry_upper_bound(self):
		_, errors = _send({"expiration_time_ms": NOW_MS + wt.LTO_MAX_AHEAD_MS + 1})
		self.assertEqual({e["code"] for e in errors}, {"lto_expiry_too_far"})
		_, errors = _send({"expiration_time_ms": NOW_MS + wt.LTO_MAX_AHEAD_MS})
		self.assertEqual(errors, [])

	def test_numeric_string_accepted(self):
		comps, errors = _send({"expiration_time_ms": str(NOW_MS + HOUR_MS)})
		self.assertEqual(errors, [])
		self.assertEqual(comps[-1]["parameters"][0]["limited_time_offer"]["expiration_time_ms"], NOW_MS + HOUR_MS)

	def test_flat_integer_accepted(self):
		_, errors = _send(NOW_MS + HOUR_MS)
		self.assertEqual(errors, [])

	def test_params_on_non_lto_template_refused(self):
		plain = [c for c in META_COMPS if c["type"] != "limited_time_offer"]
		_, errors = _send({"expiration_time_ms": NOW_MS + HOUR_MS}, comps=plain)
		self.assertEqual({e["code"] for e in errors}, {"lto_not_expected"})

	def test_no_expiration_template_needs_no_param(self):
		comps = [dict(c) for c in META_COMPS]
		comps[1] = {"type": "limited_time_offer", "limited_time_offer": {"text": "Sale", "has_expiration": False}}
		out, errors = _send(None, comps=comps)
		self.assertEqual(errors, [])
		self.assertNotIn("limited_time_offer", [c["type"] for c in out])

	def test_spec_dict_template(self):
		spec, _ = _spec()
		self.assertTrue(wt._template_view(spec)["lto"])
		self.assertTrue(wt._template_view(META_COMPS)["lto"])

	def test_default_clock_is_real_time(self):
		_, errors = wt.build_send_components(META_COMPS, ["Ann"], HDR, None, None, {"expiration_time_ms": int(time.time() * 1000) + HOUR_MS})
		self.assertEqual(errors, [])
		_, errors = wt.build_send_components(META_COMPS, ["Ann"], HDR, None, None, {"expiration_time_ms": 1_700_000_000_000})
		self.assertEqual({e["code"] for e in errors}, {"lto_expiry_past"})


if __name__ == "__main__":
	unittest.main()
