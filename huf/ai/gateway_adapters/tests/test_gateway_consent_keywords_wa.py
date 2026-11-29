"""F6: typed STOP/START/CHECK_BALANCE on WhatsApp: consent keywords reply, other text routes on."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai import gateway_service as gs


def _gw(policy="Allow list"):
	return SimpleNamespace(
		name="GW", provider="WhatsApp", direct_policy=policy,
		opt_out_keywords=None, opt_in_keywords=None, opt_out_reply_text=None,
	)


def _ctx(text):
	return {"sender_id": "919738688741", "conversation_id": "919738688741", "message_text": text, "display_name": "T"}


EVENT = SimpleNamespace(name="EV", gateway="GW")


class TestWaConsentKeywords(unittest.TestCase):
	def _run(self, gw, text, known, state=None, template=False):
		with (
			patch.object(gs, "_sender_is_known", return_value=known),
			patch.object(gs, "_sender_negative_state", return_value=state),
			patch.object(gs.policy, "has_received_template", return_value=template),
			patch.object(gs, "_record_opt_out_linked") as out,
			patch.object(gs, "_record_opt_in_linked") as inn,
			patch.object(gs, "_record_inbound_consent"),
			patch.object(gs, "_send_plain_reply") as reply,
			patch.object(gs, "_reject_event", side_effect=lambda e, r: {"status": "Rejected", "reason": r}),
		):
			res = gs._handle_consent_event(EVENT, gw, _ctx(text))
		return res, out, inn, reply

	def test_stop_known_sender_opts_out_and_replies(self):
		res, out, _, reply = self._run(_gw(), "STOP", known=True)
		out.assert_called_once()
		reply.assert_called_once()
		self.assertIn("STOP", res["reason"])

	def test_stop_unknown_sender_on_open_gateway_is_honoured(self):
		# Open policy admits strangers, so their STOP must be recorded and answered, not ignored.
		res, out, _, reply = self._run(_gw("Open"), "STOP", known=False)
		out.assert_called_once()
		reply.assert_called_once()
		self.assertIn("opted out", res["reason"])
		self.assertNotIn("template", res["reason"])

	def test_stop_after_proactive_template_names_template(self):
		res, out, _, _ = self._run(_gw("Allow list"), "STOP", known=False, template=True)
		out.assert_called_once()
		self.assertIn("proactive template", res["reason"])

	def test_stop_unknown_sender_on_allow_list_stays_silent(self):
		res, out, _, reply = self._run(_gw("Allow list"), "STOP", known=False)
		out.assert_not_called()
		reply.assert_not_called()
		self.assertIn("not admitted", res["reason"])

	def test_start_after_opt_out_replies(self):
		res, _, inn, reply = self._run(_gw(), "START", known=True, state=gs.ENTRY_STATE_OPTED_OUT)
		inn.assert_called_once()
		reply.assert_called_once()
		self.assertIn("START", res["reason"])

	def test_check_balance_is_not_consent_and_routes_on(self):
		res, out, inn, reply = self._run(_gw(), "CHECK_BALANCE", known=True)
		self.assertIsNone(res)
		out.assert_not_called()
		inn.assert_not_called()
		reply.assert_not_called()

	def test_check_balance_unknown_sender_not_treated_as_consent(self):
		res, *_ = self._run(_gw("Open"), "CHECK_BALANCE", known=False)
		self.assertIsNone(res)
