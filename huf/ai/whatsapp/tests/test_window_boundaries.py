"""T0: frozen-clock 24h customer-service window boundaries (mock-based, no DB, no network).

``window_state`` reads Gateway Event rows through ``frappe.get_all``; the rows are faked
here so only the pure window logic is exercised.
"""

import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import frappe

from huf.ai.gateway_adapters import whatsapp_bridge as wb

NOW = datetime(2026, 3, 1, 12, 0, 0)
SYSTEM_TZ = "UTC"


def _epoch(naive_utc: datetime) -> str:
	return str(int(naive_utc.replace(tzinfo=timezone.utc).timestamp()))


def _row(age: timedelta, *, kind=None, msg_type="text", verified=1, with_ts=True, sender="15550001111"):
	received = NOW - age
	message = {"id": "wamid.X", "type": msg_type}
	if with_ts:
		message["timestamp"] = _epoch(received)
	payload = {"message": message}
	if kind:
		payload["kind"] = kind
	return {"received_at": received, "verified_sender": verified, "sender_id": sender, "raw_payload": payload}


class TestWindowBoundaries(unittest.TestCase):
	def _state(self, rows, phone="+1 555 000 1111", gateway="GW"):
		with patch("frappe.utils.data.get_system_timezone", return_value=SYSTEM_TZ), patch.object(
			frappe, "get_all", return_value=rows
		) as ga:
			return wb.window_state(gateway, phone, now=NOW), ga

	def test_exactly_23_59_59_is_open(self):
		res, _ = self._state([_row(timedelta(hours=23, minutes=59, seconds=59))])
		self.assertTrue(res["open"])

	def test_exactly_24_00_00_is_closed(self):
		res, _ = self._state([_row(timedelta(hours=24))])
		self.assertFalse(res["open"])
		self.assertEqual(res["expires_at"], NOW)

	def test_24_00_01_is_closed(self):
		res, _ = self._state([_row(timedelta(hours=24, seconds=1))])
		self.assertFalse(res["open"])

	def test_no_inbound_ever_is_closed_with_no_timestamps(self):
		res, _ = self._state([])
		self.assertEqual(res, {"open": False, "last_inbound_at": None, "expires_at": None})

	def test_reaction_never_opens_window(self):
		for row in (_row(timedelta(minutes=1), msg_type="reaction"), _row(timedelta(minutes=1), kind="reaction")):
			res, _ = self._state([row])
			self.assertFalse(res["open"])
			self.assertIsNone(res["last_inbound_at"])

	def test_reaction_does_not_extend_an_older_text_window(self):
		text = _row(timedelta(hours=23))
		reaction = _row(timedelta(minutes=1), msg_type="reaction")
		res, _ = self._state([reaction, text])
		self.assertTrue(res["open"])
		self.assertEqual(res["last_inbound_at"], NOW - timedelta(hours=23))

	def test_record_only_kinds_never_open_window(self):
		for kind in ("edit", "revoke", "system", "unknown"):
			res, _ = self._state([_row(timedelta(minutes=1), kind=kind)])
			self.assertFalse(res["open"], kind)

	def test_new_inbound_refreshes_the_window(self):
		old_only, _ = self._state([_row(timedelta(hours=23, minutes=30))])
		self.assertEqual(old_only["expires_at"], NOW + timedelta(minutes=30))
		refreshed, _ = self._state([_row(timedelta(minutes=1)), _row(timedelta(hours=23, minutes=30))])
		self.assertEqual(refreshed["last_inbound_at"], NOW - timedelta(minutes=1))
		self.assertEqual(refreshed["expires_at"], NOW - timedelta(minutes=1) + timedelta(hours=24))

	def test_unverified_sender_rows_are_ignored(self):
		res, _ = self._state([_row(timedelta(minutes=1), verified=0)])
		self.assertFalse(res["open"])

	def test_query_is_scoped_by_gateway_and_normalised_sender(self):
		_, ga = self._state([], phone="+1 (555) 000-1111", gateway="GW-A")
		filters = ga.call_args.kwargs["filters"]
		self.assertEqual(filters["gateway"], "GW-A")
		self.assertEqual(filters["sender_id"], "15550001111")
		self.assertEqual(filters["verified_sender"], 1)
		self.assertEqual(filters["received_at"], [">=", NOW - timedelta(hours=24)])

	def test_double_zero_prefix_normalises_to_same_sender(self):
		_, ga = self._state([], phone="0015550001111")
		self.assertEqual(ga.call_args.kwargs["filters"]["sender_id"], "15550001111")

	def test_future_message_time_is_capped_at_received_at(self):
		# Clock skew: provider timestamp 2h ahead of when we stored the event.
		row = _row(timedelta(hours=23))
		row["raw_payload"]["message"]["timestamp"] = _epoch(NOW - timedelta(hours=21))
		res, _ = self._state([row])
		self.assertEqual(res["last_inbound_at"], NOW - timedelta(hours=23))

	def test_old_provider_timestamp_wins_over_fresh_received_at(self):
		row = _row(timedelta(minutes=1))
		row["raw_payload"]["message"]["timestamp"] = _epoch(NOW - timedelta(hours=30))
		res, _ = self._state([row])
		self.assertFalse(res["open"])

	def test_payload_as_json_string_and_garbage(self):
		row = _row(timedelta(hours=1))
		row["raw_payload"] = json.dumps(row["raw_payload"])
		res, _ = self._state([row])
		self.assertTrue(res["open"])
		for bad in ("not json", None, "", "[]"):
			row = {"received_at": NOW - timedelta(hours=1), "verified_sender": 1, "raw_payload": bad}
			res, _ = self._state([row])
			self.assertTrue(res["open"], repr(bad))  # falls back to received_at

	def test_row_without_received_at_is_skipped(self):
		res, _ = self._state([{"received_at": None, "verified_sender": 1, "raw_payload": {}}])
		self.assertFalse(res["open"])

	def test_received_at_in_the_future_is_not_open(self):
		row = {"received_at": NOW + timedelta(minutes=5), "verified_sender": 1, "raw_payload": {}}
		res, _ = self._state([row])
		self.assertFalse(res["open"])

	def test_bsuid_sender_is_kept_verbatim(self):
		_, ga = self._state([], phone="US.13491208655302741918")
		self.assertEqual(ga.call_args.kwargs["filters"]["sender_id"], "US.13491208655302741918")

	def test_message_time_helper_rejects_bad_epochs(self):
		with patch("frappe.utils.data.get_system_timezone", return_value=SYSTEM_TZ):
			for bad in ("", "abc", None, "99999999999999999999"):
				self.assertIsNone(wb.message_time({"message": {"timestamp": bad}}), repr(bad))
			self.assertIsNone(wb.message_time({"message": "x"}))
			self.assertEqual(wb.message_time({"message": {"timestamp": "0"}}), datetime(1970, 1, 1))


if __name__ == "__main__":
	unittest.main()
