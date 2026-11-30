import unittest

from huf.ai.channels.pipeline import Decision


class TestPreRouteDropNote(unittest.TestCase):
	def _note(self, decision):
		from huf.ai.gateway_service import _pre_route_drop_note

		return _pre_route_drop_note(decision)

	def test_reason_is_kept_on_the_event_note(self):
		d = Decision("drop", {"reason": "loyal_arrow_gate:CONSENT_NOT_GRANTED"})
		self.assertEqual(self._note(d), "pre_route_drop: loyal_arrow_gate:CONSENT_NOT_GRANTED")

	def test_no_reason_keeps_legacy_note(self):
		self.assertEqual(self._note(Decision("drop")), "pre_route_drop")

	def test_reason_is_single_line_and_capped(self):
		d = Decision("drop", {"reason": "a\nb" + "x" * 500})
		note = self._note(d)
		self.assertNotIn("\n", note)
		self.assertLessEqual(len(note), 140)
