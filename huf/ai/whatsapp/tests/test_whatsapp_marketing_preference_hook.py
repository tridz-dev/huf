# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""huf_gateway_marketing_preference fires once per newly stored marketing stop/resume row."""

import unittest
from unittest.mock import patch

from huf.ai.whatsapp import account_events as ae
from huf.ai.whatsapp import gateway_hooks


class TestMarketingPreferenceHook(unittest.TestCase):
	def _record(self, items, inserted=True):
		with (
			patch.object(ae, "_insert_consent", return_value=inserted),
			patch.object(ae, "_skip_broadcast_rows"),
			patch.object(gateway_hooks, "fire_hook") as hook,
		):
			count = ae.record_user_preferences("GW-1", items)
		return count, hook

	def test_stop_fires_hook_with_payload(self):
		count, hook = self._record([{"category": "marketing_messages", "value": "stop", "wa_id": "+1 555 000 1111", "detail": "131050"}])
		self.assertEqual(count, 1)
		hook.assert_called_once_with(
			ae.MARKETING_PREFERENCE_HOOK, gateway="GW-1", sender_id="15550001111",
			category="marketing_messages", value="stop", detail="131050",
		)

	def test_replay_does_not_fire(self):
		_, hook = self._record([{"category": "marketing_messages", "value": "stop", "wa_id": "15550001111"}], inserted=False)
		hook.assert_not_called()

	def test_other_category_ignored(self):
		_, hook = self._record([{"category": "other", "value": "stop", "wa_id": "15550001111"}])
		hook.assert_not_called()

	def test_failing_hook_never_raises(self):
		with (
			patch.object(ae, "_insert_consent", return_value=True),
			patch.object(ae, "_skip_broadcast_rows"),
			patch.object(gateway_hooks, "fire_hook", side_effect=RuntimeError("boom")),
			patch.object(ae.frappe, "log_error"),
		):
			self.assertEqual(ae.record_user_preferences("GW-1", [{"category": "marketing_messages", "value": "resume", "wa_id": "1555"}]), 1)
