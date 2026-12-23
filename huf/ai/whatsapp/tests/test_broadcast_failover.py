# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""HUFCRM-04b: cross-channel failover from a failed WhatsApp broadcast row."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from huf.ai.whatsapp.broadcast.support import failover
from huf.ai.whatsapp.broadcast import status as bs

BC = "WhatsApp Broadcast"
RC = "WhatsApp Broadcast Recipient"
B = "ZZFO-BC"
GW = "GW-FO"
R = "ZZFO-R1"
TS = 1761800000
UNDELIVERABLE = [{"code": 131026, "title": "Undeliverable"}]


def _consent(allowed=("sms", "email")):
	return lambda ch, to, purpose="marketing": (True, "ok") if ch in allowed else (False, "no_opt_in")


class FailoverCase(FrappeTestCase):
	"""Shared fixture/helpers; has no test_ methods so subclasses do not rerun each other."""

	def setUp(self):
		self.addCleanup(self._cleanup)
		self._cleanup()
		frappe.db.sql(f"insert into `tab{BC}` (name, gateway, status, template, creation, modified) values (%s, %s, 'Running', 'tpl', now(), now())", (B, GW))
		self.sms = MagicMock(return_value={"ok": True, "id": "SM1", "status": "queued", "error": None})
		self.email = MagicMock(return_value={"ok": True, "id": "COM1", "status": "sent", "error": None})
		self.senders = {"sms": self.sms, "email": self.email}

	def _cleanup(self):
		try:
			frappe.db.rollback()
			frappe.db.delete(RC, {"broadcast": B})
			frappe.db.delete(BC, {"name": B})
		finally:
			frappe.db.commit()

	def _row(self, channels='["sms","email"]', body="Fallback text", kind="", status="sent", email="a@example.com"):
		frappe.db.sql(
			f"insert into `tab{RC}` (name, broadcast, recipient, status, wamid, attempts, fallback_channels, fallback_body, fallback_body_kind, fallback_email, creation, modified)"
			" values (%s, %s, '15550009999', %s, 'wamid.fo1', 1, %s, %s, %s, %s, now(), now())",
			(R, B, status, channels, body, kind, email),
		)

	def _fail(self, errors=UNDELIVERABLE, status="failed", allowed=("sms", "email")):
		"""Apply the webhook status (enqueue patched), then run each queued job directly like a worker would."""
		with patch("frappe.enqueue") as enq:
			applied = bs.apply_status("wamid.fo1", status, TS, errors, gateway=GW)
		frappe.db.commit()  # enqueue_after_commit: the worker only ever sees committed rows (it rolls back on early exit)
		with patch("huf.ai.channels.channel_consent.has_consent", _consent(allowed)), patch.dict(failover.__dict__, {"_send_sms": self.sms, "_send_email": self.email}):
			for call in enq.call_args_list:
				failover.run_failover_job(call.kwargs["recipient_name"])
		self.enqueued = enq
		return applied

	def _doc(self):
		d = frappe.db.get_value(RC, R, ["status", "channel_delivered", "fallback_attempts"], as_dict=True)
		return d, json.loads(d.fallback_attempts or "[]")

class TestFailover(FailoverCase):
	def test_chain_sms_fails_then_email(self):
		self._row()
		self.sms.return_value = {"ok": False, "id": None, "status": "failed", "error": "boom"}
		self._fail()
		d, att = self._doc()
		self.assertEqual([(a["channel"], a["status"]) for a in att], [("sms", "failed"), ("email", "sent")])
		self.assertEqual(d.channel_delivered, "email")
		self.assertEqual(d.status, "failed")

	def test_sms_success_stops_chain(self):
		self._row()
		self._fail()
		d, att = self._doc()
		self.assertEqual(d.channel_delivered, "sms")
		self.assertEqual(len(att), 1)
		self.email.assert_not_called()

	def test_consent_skip(self):
		self._row()
		self._fail(allowed=("email",))
		d, att = self._doc()
		self.assertEqual(att[0]["status"], "skipped")
		self.assertEqual(att[0]["reason"], "no_opt_in")
		self.assertEqual(d.channel_delivered, "email")
		self.sms.assert_not_called()

	def test_duplicate_webhook_fires_once(self):
		self._row()
		self._fail()
		self.assertEqual(self.enqueued.call_count, 1)
		self._fail()
		self.assertEqual(self.enqueued.call_count, 0)  # duplicate webhook: status did not advance, nothing queued
		self.assertEqual(self.sms.call_count, 1)
		# a duplicate job is also blocked by the claim
		with patch("huf.ai.channels.channel_consent.has_consent", _consent()), patch.dict(failover.__dict__, {"_send_sms": self.sms}):
			self.assertFalse(failover.run_failover_job(R))
		self.assertEqual(self.sms.call_count, 1)

	def test_late_delivered_audited_only(self):
		self._row()
		self._fail()
		bs.apply_status("wamid.fo1", "delivered", TS + 5, gateway=GW)
		d, att = self._doc()
		self.assertEqual(d.status, "delivered")
		self.assertEqual(d.channel_delivered, "sms")
		self.assertEqual(att[-1]["status"], "delivered_late")
		self.assertEqual(self.sms.call_count, 1)
		self.email.assert_not_called()

	def test_normal_delivery_records_whatsapp(self):
		self._row()
		bs.apply_status("wamid.fo1", "delivered", TS, gateway=GW)
		self.assertEqual(self._doc()[0].channel_delivered, "whatsapp")

	def test_apply_status_does_not_commit_or_call_providers(self):
		self._row()
		with patch("frappe.enqueue") as enq, patch.object(frappe.db, "commit") as commit, patch.dict(
			failover.__dict__, {"_send_sms": self.sms, "_send_email": self.email}
		):
			bs.apply_status("wamid.fo1", "failed", TS, UNDELIVERABLE, gateway=GW)
		commit.assert_not_called()
		self.sms.assert_not_called()
		self.email.assert_not_called()
		self.assertEqual(enq.call_count, 1)
		kw = enq.call_args.kwargs
		self.assertEqual((kw["queue"], kw["enqueue_after_commit"], kw["recipient_name"]), ("short", True, R))
		self.assertTrue(kw["deduplicate"])
		self.assertEqual(self._doc()[1], [])

	def test_otp_email_refused(self):
		self._row(channels='["email"]', kind="otp")
		self._fail()
		_, att = self._doc()
		self.assertEqual(att[0]["status"], "refused")
		self.email.assert_not_called()

	def test_no_fallback_without_body(self):
		self._row(body="")
		self._fail()
		self.assertEqual(self._doc()[1], [])
		self.sms.assert_not_called()

	def test_non_retry_safe_and_user_stop_never_fail_over(self):
		self._row()
		self._fail(errors=[{"code": 131050, "title": "stop"}])
		self.assertEqual(self._doc()[1], [])
		self.sms.assert_not_called()

	def test_parse_channels(self):
		self.assertEqual(failover.parse_channels('["SMS","sms","push","email"]'), ["sms", "email"])
		self.assertEqual(failover.parse_channels("not json"), [])


class TestFailoverClaimOrder(FailoverCase):
	"""The claim is committed before any provider call and replaced by the result afterwards."""

	def test_claim_visible_before_send_and_replaced_after(self):
		self._row()
		seen = {}

		def sms(gw, to, body):
			seen["during"] = json.loads(frappe.db.get_value(RC, R, "fallback_attempts") or "[]")
			return {"ok": True, "id": "SM1", "status": "queued", "error": None}

		self.sms = MagicMock(side_effect=sms)
		self.senders = {"sms": self.sms}
		self._fail()
		self.assertEqual([a["status"] for a in seen["during"]], ["attempting"])
		_d, attempts = self._doc()
		self.assertNotIn("attempting", [a["status"] for a in attempts])
		self.assertEqual(attempts[0]["channel"], "sms")

	def test_late_wa_delivered_during_attempt_is_kept(self):
		self._row()

		def sms(gw, to, body):
			failover.note_wa_delivered(R, "delivered")
			return {"ok": True, "id": "SM1", "status": "queued", "error": None}

		self.sms = MagicMock(side_effect=sms)
		self._fail()
		_d, attempts = self._doc()
		self.assertEqual([a["channel"] for a in attempts], ["sms", "whatsapp"])


GUARD_CALLS: list[tuple[str, str]] = []


def _refuse_sms(broadcast, recipient, channel, to, body_kind):
	GUARD_CALLS.append((channel, to))
	return {"refuse": "NO_SMS_CONSENT"} if channel == "sms" else None


def _raises(**kw):
	raise RuntimeError("guard down")


class TestFailoverGuardHook(FailoverCase):
	"""``whatsapp_broadcast_failover_guard``: an owning app is asked before every leg, fails closed."""

	def setUp(self):
		super().setUp()
		GUARD_CALLS.clear()

	def _with_paths(self, paths):
		return patch.object(failover, "_guard_paths", return_value=paths)

	def test_guard_refuses_one_leg_and_the_next_channel_is_tried(self):
		self._row()
		with self._with_paths([f"{__name__}._refuse_sms"]):
			self._fail()
		d, att = self._doc()
		self.assertEqual([(a["channel"], a["status"], a.get("reason")) for a in att][:2], [("sms", "refused", "NO_SMS_CONSENT"), ("email", "sent", None)])
		self.sms.assert_not_called()
		self.assertEqual(d.channel_delivered, "email")
		self.assertEqual([c for c, _to in GUARD_CALLS], ["sms", "email"])

	def test_guard_that_raises_refuses_every_leg(self):
		self._row()
		with self._with_paths([f"{__name__}._raises"]):
			self._fail()
		d, att = self._doc()
		self.assertEqual({(a["status"], a.get("reason")) for a in att}, {("refused", failover.GUARD_ERROR)})
		self.sms.assert_not_called()
		self.email.assert_not_called()
		self.assertFalse(d.channel_delivered)

	def test_owner_app_without_a_failover_handler_runs_no_chain(self):
		self._row()
		frappe.db.set_value(BC, B, "send_guard_app", "zz_missing_app", update_modified=False)
		frappe.db.commit()
		with self._with_paths([]):
			self._fail()
		d, att = self._doc()
		self.assertEqual([(a["channel"], a["status"], a.get("reason")) for a in att], [("chain", "refused", failover.GUARD_MISSING)])
		self.sms.assert_not_called()
		self.email.assert_not_called()

	def test_run_chain_guard_is_optional(self):
		with patch("huf.ai.channels.channel_consent.has_consent", _consent()):
			attempts, delivered = failover.run_chain(["sms"], phone="15550009999", email=None, body="x", senders=self.senders)
		self.assertEqual(delivered, "sms")


def _allow_dlt(**kw):
	return {"dlt": {"template_id": "T-77", "entity_id": "E-1", "header_id": "H-2", "junk": "x"}, "dlt_required": True}


def _require_dlt_only(**kw):
	return {"dlt_required": True}


class TestFailoverDlt(FailoverCase):
	"""FX-HF: the SMS leg carries the DLT ids from the guard answer; a required but missing template refuses the leg."""

	def _with_paths(self, paths):
		return patch.object(failover, "_guard_paths", return_value=paths)

	def test_sms_leg_gets_the_dlt_ids_and_email_does_not(self):
		self._row(channels='["sms"]')
		with self._with_paths([f"{__name__}._allow_dlt"]):
			self._fail()
		self.sms.assert_called_once()
		self.assertEqual(self.sms.call_args.kwargs["dlt"], {"template_id": "T-77", "entity_id": "E-1", "header_id": "H-2"})

	def test_email_leg_is_not_given_dlt(self):
		with patch("huf.ai.channels.channel_consent.has_consent", _consent()):
			attempts, delivered = failover.run_chain(
				["email"], phone=None, email="a@example.com", body="x", senders=self.senders, guard=lambda c, t: {"dlt_required": True}
			)
		self.assertEqual(delivered, "email")
		self.email.assert_called_once_with(None, "a@example.com", "x")

	def test_required_without_template_refuses_the_sms_leg(self):
		self._row(channels='["sms","email"]')
		with self._with_paths([f"{__name__}._require_dlt_only"]):
			self._fail()
		d, att = self._doc()
		self.sms.assert_not_called()
		self.assertEqual((att[0]["channel"], att[0]["status"], att[0]["reason"]), ("sms", "refused", failover.DLT_MISSING))
		self.assertEqual(d.channel_delivered, "email")

	def test_plain_sender_without_dlt_keeps_the_three_argument_call(self):
		with patch("huf.ai.channels.channel_consent.has_consent", _consent()):
			failover.run_chain(["sms"], phone="15550009999", email=None, body="x", senders=self.senders)
		self.sms.assert_called_once_with(None, "+15550009999", "x")

	def test_adapter_exposes_dlt_to_send_sms_hooks_only_during_the_send(self):
		from huf.ai.gateway_adapters.sms import send_sms_message

		seen = {}

		def fake_send_sms(receiver_list, msg):
			seen["dlt"] = frappe.flags.get("sms_dlt")
			frappe.flags.sms_dlt_applied = True  # a DLT-aware consumer confirms it sent the template id

		def silent_send_sms(receiver_list, msg):
			pass  # a consumer that ignores the DLT ids

		real_get_hooks = frappe.get_hooks

		def get_hooks(hook=None, *a, **kw):
			return ["test.dlt_consumer"] if hook == "send_sms" else real_get_hooks(hook, *a, **kw)

		with patch("frappe.get_hooks", get_hooks):
			with patch("frappe.core.doctype.sms_settings.sms_settings.send_sms", fake_send_sms):
				res = send_sms_message({"mode": "frappe_sms"}, "+911234567890", "hi", dlt={"template_id": "T-9"})
			self.assertTrue(res["ok"], res)
			self.assertEqual(seen["dlt"], {"template_id": "T-9"})
			self.assertFalse(frappe.flags.get("sms_dlt"))
			self.assertFalse(frappe.flags.get("sms_dlt_applied"))
			# fail closed: no confirmation from the consumer means FAILED, not sent
			with patch("frappe.core.doctype.sms_settings.sms_settings.send_sms", silent_send_sms):
				res = send_sms_message({"mode": "frappe_sms"}, "+911234567890", "hi", dlt={"template_id": "T-9"})
			self.assertFalse(res["ok"])
			self.assertIn("SMS_DLT_NOT_APPLIED", res["error"])


class TestFailoverRerun(FailoverCase):
	"""FX-HF: re-run a deferred chain (everything refused) once, claim-safe and idempotent."""

	def _deferred_chain(self):
		self._row()
		prior = [{"channel": "sms", "status": "refused", "reason": "QUIET_HOURS_DEFERRED"}, {"channel": "email", "status": "refused", "reason": "QUIET_HOURS_DEFERRED"}]
		frappe.db.sql(f"update `tab{RC}` set status='failed', fallback_attempts=%s where name=%s", (json.dumps(prior), R))
		frappe.db.commit()

	def _run(self, **kw):
		with patch("huf.ai.channels.channel_consent.has_consent", _consent()), patch.dict(failover.__dict__, {"_send_sms": self.sms, "_send_email": self.email}):
			return failover.run_failover_job(R, rerun=True, **kw)

	def test_rerun_sends_once_keeps_history_and_second_call_is_a_noop(self):
		self._deferred_chain()
		self.assertTrue(self._run())
		d, att = self._doc()
		self.assertEqual(d.channel_delivered, "sms")
		self.assertEqual([(a["channel"], a["status"]) for a in att], [("sms", "queued"), ("sms", "refused"), ("email", "refused")])
		self.assertFalse(self._run())
		self.sms.assert_called_once()

	def test_rerun_refuses_a_chain_that_sent_or_is_running(self):
		for status in ("sent", "attempting"):
			self._cleanup()
			self.setUp()
			self._row()
			frappe.db.sql(f"update `tab{RC}` set status='failed', fallback_attempts=%s where name=%s", (json.dumps([{"channel": "sms", "status": status}]), R))
			frappe.db.commit()
			self.assertFalse(self._run(), status)
			self.sms.assert_not_called()

	def test_rerun_needs_a_prior_chain_and_plain_job_still_refuses_a_claimed_row(self):
		self._row()
		frappe.db.sql(f"update `tab{RC}` set status='failed' where name=%s", (R,))
		frappe.db.commit()
		self.assertFalse(self._run())  # nothing to re-run: the first chain is run_failover_job's job
		prior = [{"channel": "sms", "status": "refused", "reason": "QUIET_HOURS_DEFERRED"}]
		frappe.db.sql(f"update `tab{RC}` set fallback_attempts=%s where name=%s", (json.dumps(prior), R))
		frappe.db.commit()
		with patch("huf.ai.channels.channel_consent.has_consent", _consent()), patch.dict(failover.__dict__, {"_send_sms": self.sms}):
			self.assertFalse(failover.run_failover_job(R))

	def test_enqueue_rerun_is_deduplicated_per_recipient(self):
		with patch("frappe.enqueue") as enq:
			self.assertTrue(failover.enqueue_rerun(R))
		kw = enq.call_args.kwargs
		self.assertEqual((kw["job_id"], kw["rerun"], kw["deduplicate"], kw["enqueue_after_commit"]), (f"huf-wa-failover-rerun-{R}", True, True, True))
