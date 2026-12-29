"""Q-67: a template status webhook that arrives while the template's create is still uncommitted.

The race test runs the create and its review webhook on two connections, as a config apply and a web worker do:
the apply writes several templates in one transaction; each template's APPROVED webhook is handled while the create
POST is still being answered. Before the fix this ended with rows that stayed PENDING while the state said APPROVED,
reviews lost to a deadlock, and, when the apply lost the deadlock, template rows that vanished without an error.
"""

from __future__ import annotations

import json
import threading
import time
import traceback
import uuid
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai import gateway_webhook as gw
from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.resilience import delayed_jobs
from huf.ai.whatsapp.template_access import state_store, webhook_order

STATE = "WhatsApp Template State"
TEMPLATES = 3
WEBHOOK_ROWS = 30  # rows the webhook request wrote before (a heavier transaction: the apply loses a deadlock)


def _update(tid, name, waba):
	return {"kind": "status", "waba_id": waba, "event": "APPROVED", "message_template_id": tid,
		"message_template_name": name, "message_template_language": "en"}


class _Resp:
	status_code = 200

	def __init__(self, tid):
		self.tid = tid

	def json(self):
		return {"id": self.tid, "status": "PENDING", "category": "UTILITY"}


class _BridgeCase(IntegrationTestCase):
	def setUp(self):
		if not bridge.is_available():
			self.skipTest("frappe_whatsapp is not installed on this site")
		self.tag = uuid.uuid4().hex[:6]
		self.waba = f"9{uuid.uuid4().int % 10**11:011d}"
		self.account = frappe.get_doc({"doctype": "WhatsApp Account", "account_name": f"q67-{self.tag}", "token": "t",
			"url": "http://127.0.0.1:9", "version": "v25.0", "phone_id": f"p{self.tag}", "business_id": self.waba,
			"app_id": "a1", "status": "Active"}).insert(ignore_permissions=True).name

	def _row(self, docname):
		return frappe.db.get_value("WhatsApp Templates", docname, "status")

	def _state(self, docname):
		return frappe.db.get_value(STATE, bridge.state_key(self.account, docname), ["status", "last_event"])


class TestTemplateWebhookOrder(_BridgeCase):
	def tearDown(self):
		frappe.db.rollback()

	def _create(self, name):
		tid = str(uuid.uuid4().int % 10**15)
		made = bridge.create_template(self.account, {"template_name": name, "category": "UTILITY", "language_code": "en",
			"body": "Hi {{1}}, your order is ready", "sample_values": "Ann"}, http_post=lambda *a, **k: _Resp(tid))
		self.assertTrue(made["success"], made)
		return made["name"], tid

	def test_an_update_for_a_template_being_created_is_parked(self):
		update = _update("123456789", f"q67_new_{self.tag}", self.waba)
		with patch.object(delayed_jobs, "enqueue_after") as later:
			self.assertFalse(webhook_order.defer(update, "gw"))  # nobody is creating it: handled at once, as before
			webhook_order.mark_creating(f"q67_new_{self.tag}", "en")
			self.assertTrue(webhook_order.defer(update, "gw"))
		self.assertEqual(later.call_args.args, (webhook_order._REPLAY, webhook_order.RETRY_DELAYS[0]))
		self.assertEqual(later.call_args.kwargs["attempt"], 1)
		frappe.db.rollback()  # the mark goes with the creating transaction
		self.assertFalse(webhook_order._being_created(update))

	def test_an_update_for_a_stored_template_is_handled_at_once(self):
		_docname, tid = self._create(f"q67_seen_{self.tag}")
		with patch.object(delayed_jobs, "enqueue_after") as later:
			self.assertFalse(webhook_order.defer(_update(tid, "x", self.waba), "gw"))
			self.assertFalse(webhook_order.defer({**_update("1", "x", self.waba), "kind": "quality"}, "gw"))
		later.assert_not_called()

	def test_after_the_last_retry_the_update_is_handled_as_before(self):
		update = _update("123456789", f"q67_late_{self.tag}", self.waba)
		webhook_order.mark_creating(f"q67_late_{self.tag}", "en")
		with patch.object(delayed_jobs, "enqueue_after") as later:
			self.assertTrue(webhook_order.replay(update, "", len(webhook_order.RETRY_DELAYS)))
		later.assert_not_called()
		self.assertEqual(self._state(f"q67_late_{self.tag}-en"), ("APPROVED", "APPROVED"))

	def test_a_replay_once_the_row_exists_updates_row_and_state(self):
		docname, tid = self._create(f"q67_replay_{self.tag}")
		self.assertTrue(webhook_order.replay(_update(tid, f"q67_replay_{self.tag}", self.waba), "", 1))
		self.assertEqual(self._row(docname), "APPROVED")
		self.assertEqual(self._state(docname), ("APPROVED", "APPROVED"))

	def test_the_row_update_touches_only_the_template_with_that_id(self):
		one, tid = self._create(f"q67_one_{self.tag}")
		other, _ = self._create(f"q67_other_{self.tag}")
		change = {"field": "message_template_status_update", "value": {"event": "REJECTED", "message_template_id": tid}}
		self.assertTrue(bridge.forward_status(change))
		self.assertEqual((self._row(one), self._row(other)), ("REJECTED", "PENDING"))
		self.assertFalse(bridge.forward_status({**change, "value": {"event": "APPROVED", "message_template_id": "0"}}))

	def test_a_deadlock_while_storing_state_is_not_swallowed(self):
		with patch.object(frappe, "new_doc", side_effect=frappe.QueryDeadlockError("1213")):
			with self.assertRaises(frappe.QueryDeadlockError):
				state_store.record(docname=f"q67_dl_{self.tag}-en", account=self.account, status="PENDING", source="create")
		with patch.object(frappe, "new_doc", side_effect=RuntimeError("other")):
			self.assertIsNone(state_store.record(docname=f"q67_dl_{self.tag}-en", account=self.account, status="PENDING"))


class TestTemplateWebhookRace(_BridgeCase):
	"""Two connections, committed data: the create's transaction against concurrent review webhooks."""

	def setUp(self):
		super().setUp()
		frappe.db.commit()
		self.names = [f"q67_race_{self.tag}_{i}" for i in range(TEMPLATES)]

	def tearDown(self):
		frappe.db.rollback()
		for name in self.names:
			doc = f"{name}-en"
			frappe.db.delete(STATE, {"template": doc})
			frappe.db.delete("WhatsApp Button", {"parent": doc})
			frappe.db.delete("WhatsApp Templates", {"name": doc})
			frappe.db.delete("WhatsApp Template Extra", {"template": doc})
		frappe.db.delete("DefaultValue", {"parent": f"__q67_{self.tag}"})
		frappe.db.delete("WhatsApp Account", {"name": self.account})
		frappe.db.commit()
		for entry, _due in delayed_jobs.pending(1000):
			if self.tag in str(entry.get("kwargs")):
				delayed_jobs._conn().zrem(delayed_jobs._set_key(), json.dumps(entry, sort_keys=True, default=str))

	def _webhook(self, tid, name, errors, site, sites_path):
		frappe.init(site=site, sites_path=sites_path)
		frappe.connect()
		try:
			frappe.set_user("Guest")
			for i in range(WEBHOOK_ROWS):
				frappe.get_doc({"doctype": "DefaultValue", "parent": f"__q67_{self.tag}", "parenttype": "__default",
					"defkey": f"k{i}", "defvalue": "x"}).db_insert()
			# exactly what the webhook handler does with each template update (gateway_webhook._handle_batched_payload)
			update = _update(tid, name, self.waba)
			if not bridge.defer_template_update(update, "") and gw._record_template_update(update, ""):
				bridge.forward_status({"field": "message_template_status_update",
					"value": {k: v for k, v in update.items() if k not in ("kind", "waba_id")}})
			frappe.db.commit()
		except Exception:  # noqa: BLE001 - reported by the test
			errors.append(traceback.format_exc())
			frappe.db.rollback()
		finally:
			frappe.destroy()

	def test_reviews_that_race_their_creates_settle_and_no_row_vanishes(self):
		site, sites_path = frappe.local.site, frappe.local.sites_path
		threads, errors = [], []

		def post(url, json=None, **kwargs):
			tid = str(uuid.uuid4().int % 10**15)
			thread = threading.Thread(target=self._webhook, args=(tid, json["name"], errors, site, sites_path))
			thread.start()
			threads.append(thread)
			time.sleep(0.3)  # the review webhook is handled while the create POST is still being answered
			return _Resp(tid)

		with patch.object(delayed_jobs, "_ensure_tick"):
			for name in self.names:
				frappe.db.savepoint("item")
				made = bridge.create_template(self.account, {"template_name": name, "category": "UTILITY",
					"language_code": "en", "body": "Hi {{1}}, your order is ready", "sample_values": "Ann"}, http_post=post)
				self.assertTrue(made["success"], made)
			frappe.db.commit()
			for thread in threads:
				thread.join(60)
			self.assertEqual(errors, [], "\n".join(errors))
			# what a worker does with the parked updates once they are due
			for entry, _due in delayed_jobs.pending(1000):
				if entry["method"] == webhook_order._REPLAY and self.tag in str(entry["kwargs"]):
					delayed_jobs._conn().zrem(delayed_jobs._set_key(), json.dumps(entry, sort_keys=True, default=str))
					webhook_order.replay(**entry["kwargs"])
					frappe.db.commit()

		frappe.db.rollback()
		for name in self.names:
			doc = f"{name}-en"
			self.assertEqual(self._row(doc), "APPROVED", doc)  # None: the row vanished
			self.assertEqual(self._state(doc), ("APPROVED", "APPROVED"), doc)
