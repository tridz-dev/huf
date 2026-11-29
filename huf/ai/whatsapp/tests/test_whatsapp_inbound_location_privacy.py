"""G4: an inbound location is personal data. Only a coarse (2-decimal, about 1 km) pin is rendered or stored;
place name, address and map url are never stored, for both payload shapes Meta sends (pin only, pin plus place)."""

import json
import unittest

from huf.ai.gateway_adapters import whatsapp_inbound as inbound

PIN_ONLY = {"type": "location", "location": {"latitude": 12.971623, "longitude": 77.594612}}
PIN_PLACE = {
	"type": "location",
	"location": {
		"latitude": -33.865143, "longitude": 151.209900,
		"name": "Home Sweet Home", "address": "12 Private Lane, Somewhere", "url": "https://maps.example/?q=12+Private+Lane",
	},
}


def _stored(msg):
	return json.dumps(inbound.scrub_pii(msg))


class TestInboundLocationPrivacy(unittest.TestCase):
	def test_rendered_text_is_coarse(self):
		self.assertEqual(inbound.render_message_text(PIN_ONLY), "[Location: 12.97,77.59]")
		self.assertEqual(inbound.render_message_text(PIN_PLACE), "[Location: -33.87,151.21]")

	def test_exact_coordinates_never_reach_text_or_storage(self):
		for msg, exact in ((PIN_ONLY, ("12.971623", "77.594612")), (PIN_PLACE, ("33.865143", "151.2099"))):
			blob = _stored(msg) + inbound.render_message_text(msg)
			for digits in exact:
				self.assertNotIn(digits, blob)

	def test_stored_location_keeps_numeric_coarse_pin_for_flows(self):
		loc = inbound.scrub_pii(PIN_PLACE)["location"]
		self.assertEqual(loc, {"latitude": -33.87, "longitude": 151.21})

	def test_place_name_address_and_url_are_dropped(self):
		blob = _stored(PIN_PLACE) + inbound.render_message_text(PIN_PLACE)
		for leak in ("Home Sweet Home", "Private Lane", "maps.example"):
			self.assertNotIn(leak, blob)

	def test_non_numeric_or_missing_values_do_not_crash(self):
		self.assertEqual(inbound.render_message_text({"type": "location", "location": {}}), "[Location]")
		out = inbound.scrub_pii({"type": "location", "location": {"latitude": "x", "longitude": None}})
		self.assertEqual(out["location"], {})

	def test_input_is_not_mutated(self):
		inbound.scrub_pii(PIN_PLACE)
		self.assertEqual(PIN_PLACE["location"]["latitude"], -33.865143)


if __name__ == "__main__":
	unittest.main()
