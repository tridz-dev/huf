# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Event outbox: emit, dedupe, redaction, the five producers, retention, the feed and the stream."""

from __future__ import annotations

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.channels import conversation as conv
from huf.ai.channels import handoff, reply_api
from huf.ai.events import emit as emit_mod
from huf.ai.events import feed, producers, retention
from huf.ai.events.access import Viewer
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.events import handlers as endpoint
from huf.api.v1.errors import NotFoundError, ValidationError
from huf.huf.doctype.flow_definition.test_flow_definition import _valid_definition

DOCTYPE = "Huf Event"
BUNDLE = "evt/test"
READER = "evt-reader@example.com"
NOBODY = "evt-nobody@example.com"


def _ctx(user="Administrator", scopes=None):
	return RequestContext(user=user, auth_mode=AuthMode.SESSION, credential_scopes=scopes)


def _types(items):
	return [i["type"] for i in items]


class TestEvents(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.delete(DOCTYPE)
		frappe.local.form_dict = frappe._dict()
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(self._clean)
		self.addCleanup(lambda: setattr(frappe.local, "form_dict", frappe._dict()))

	def _clean(self):
		frappe.db.rollback()
		frappe.db.delete(DOCTYPE)
		frappe.db.commit()

	def _list(self, **form):
		frappe.local.form_dict = frappe._dict(form)
		return endpoint.handle_list_events(_ctx())

	# --- emit -----------------------------------------------------------------

	def test_emit_writes_a_thin_event_with_an_increasing_id(self):
		a = emit_mod.emit("config.applied", "bundle", BUNDLE, bundle=BUNDLE, data={"revision": 1})
		b = emit_mod.emit("config.applied", "bundle", BUNDLE, bundle=BUNDLE, data={"revision": 2})
		self.assertTrue(int(b) > int(a))
		row = frappe.db.get_value(DOCTYPE, int(a), ["event_type", "subject_kind", "subject_name", "bundle", "actor"], as_dict=True)
		self.assertEqual((row.event_type, row.subject_kind, row.subject_name, row.bundle), ("config.applied", "bundle", BUNDLE, BUNDLE))

	def test_a_transition_key_makes_the_event_once(self):
		first = emit_mod.emit("message.status_changed", "message", "wamid.1", transition_key="sent")
		again = emit_mod.emit("message.status_changed", "message", "wamid.1", transition_key="sent")
		other = emit_mod.emit("message.status_changed", "message", "wamid.1", transition_key="read")
		self.assertTrue(first and other)
		self.assertIsNone(again)
		self.assertEqual(frappe.db.count(DOCTYPE), 2)

	def test_data_is_redacted_capped_and_a_failure_never_raises(self):
		secret = "EAAGabcdefghijklmnop"
		eid = emit_mod.emit("config.applied", "bundle", BUNDLE, data={"access_token": "x" * 12, "note": secret})
		stored = frappe.db.get_value(DOCTYPE, int(eid), "data")
		self.assertNotIn(secret, stored)
		self.assertNotIn("xxxxxxxxxxxx", stored)
		big = emit_mod.emit("config.applied", "bundle", BUNDLE, data={"blob": "a" * 5000})
		self.assertEqual(json.loads(frappe.db.get_value(DOCTYPE, int(big), "data")), {"truncated": True})
		with patch.object(frappe, "get_doc", side_effect=RuntimeError("db down")):
			self.assertIsNone(emit_mod.emit("config.applied", "bundle", BUNDLE))

	def test_a_disabled_type_is_dropped(self):
		with patch.dict(frappe.conf, {"huf_events_disabled_types": ["flow_run.step_entered"]}):
			self.assertIsNone(emit_mod.emit("flow_run.step_entered", "flow_run", "r1"))
		self.assertTrue(emit_mod.emit("flow_run.step_entered", "flow_run", "r1"))

	# --- producers --------------------------------------------------------------

	def test_delivery_status_hook_emits_one_event_per_status(self):
		handlers = frappe.get_hooks("huf_gateway_delivery_status")
		self.assertIn("huf.ai.events.producers.on_delivery_status", handlers)
		for status in ("sent", "delivered", "delivered", "read"):  # Meta redelivers
			producers.on_delivery_status(gateway="g1", provider_message_id="wamid.X", status=status)
		items = self._list(types="message.status_changed")["items"]
		self.assertEqual([i["data"]["status"] for i in items], ["sent", "delivered", "read"])
		self.assertEqual({i["subject"]["name"] for i in items}, {"wamid.X"})
		producers.on_delivery_status(gateway="g1", provider_message_id="wamid.F", status="failed", error_code="131026")
		self.assertEqual(self._list(types="message.status_changed")["items"][-1]["data"], {"status": "failed", "error_code": "131026"})

	def test_template_status_hook_and_operation_completion(self):
		self.assertIn("huf.ai.events.producers.on_template_status", frappe.get_hooks("huf_template_status_changed"))
		producers.operation_submitted("WhatsAppTemplate", "pickup_reminder-en", "op_t1", BUNDLE)
		update = {"message_template_name": "pickup_reminder", "message_template_language": "en", "status": "PENDING"}
		producers.on_template_status("pickup_reminder-en", "PENDING", update)
		producers.on_template_status("pickup_reminder-en", "APPROVED", {**update, "status": "APPROVED"})
		producers.on_template_status("pickup_reminder-en", "APPROVED", {**update, "status": "APPROVED"})  # redelivered
		items = self._list()["items"]
		self.assertEqual(_types(items), ["operation.submitted", "whatsapp_template.status_changed", "whatsapp_template.status_changed", "operation.completed"])
		done = items[-1]
		self.assertEqual((done["correlation"]["operation_id"], done["bundle"]), ("op_t1", BUNDLE))
		producers.operation_submitted("WhatsAppTemplate", "bad-en", "op_t2", BUNDLE)
		producers.on_template_status("bad-en", "REJECTED", {"status": "REJECTED", "reason": "INVALID_FORMAT"})
		failed = self._list(types="operation.failed")["items"][0]
		self.assertEqual((failed["correlation"]["operation_id"], failed["data"]["reason"]), ("op_t2", "INVALID_FORMAT"))

	def test_flow_run_emits_step_and_completion_events(self):
		from huf.ai.flow.triggers import start_flow_run

		flow = "evt-flow"
		if frappe.db.exists("Flow Definition", flow):
			frappe.delete_doc("Flow Definition", flow, force=True, ignore_permissions=True)
		defn = _valid_definition(flow)
		frappe.get_doc({"doctype": "Flow Definition", "flow_id": flow, "flow_name": flow, "status": "Active", "definition_json": json.dumps(defn)}).insert(ignore_permissions=True)
		self.addCleanup(lambda: frappe.delete_doc("Flow Definition", flow, force=True, ignore_permissions=True))
		run = start_flow_run(flow, {}, "Webhook", enqueue=False)
		items = self._list(types="flow_run.*")["items"]
		self.assertEqual(_types(items), ["flow_run.step_entered", "flow_run.step_entered", "flow_run.completed"])
		self.assertEqual([i["data"].get("node_id") for i in items[:2]], ["start", "finish"])
		self.assertEqual({i["subject"]["name"] for i in items}, {run.name})
		self.assertEqual({i["flow"] for i in items}, {flow})
		self.assertEqual(items[0]["correlation"]["run_id"], run.name)

	def test_a_chat_run_event_carries_the_gateway_of_its_trigger_payload(self):
		run = frappe._dict(name="evt-run-1", flow_id="evt-flow", status="Running", gateway_event=None, trigger_payload=json.dumps({"gateway": "evt-gw", "text": "hi"}))
		producers.on_flow_event(run, "flow_node_start", {"node_id": "t", "node_type": "trigger.whatsapp"})
		item = self._list(gateway="evt-gw")["items"][0]
		self.assertEqual((item["type"], item["gateway"], item["flow"]), ("flow_run.step_entered", "evt-gw", "evt-flow"))
		run.trigger_payload = {"gateway": "evt-gw2"}  # an already parsed payload works too
		producers.on_flow_event(run, "flow_completed", {"node_id": "end"})
		self.assertEqual(self._list(gateway="evt-gw2")["items"][0]["type"], "flow_run.completed")

	def _conversation(self):
		sfx = frappe.generate_hash(length=6)
		settings = frappe.get_doc({"doctype": "Integration Settings", "service": "whatsapp", "credentials": [
			{"key": "phone_number_id", "value": "555" + str(int(frappe.generate_hash(length=7), 16) % 10**8).zfill(8)},
			{"key": "access_token", "value": "tok"}, {"key": "webhook_verify_token", "value": "verify"}, {"key": "app_secret", "value": "sec"}]}).insert(ignore_permissions=True)
		gw = frappe.get_doc({"doctype": "Gateway", "gateway_name": f"Evt {sfx}", "provider": "WhatsApp", "is_enabled": 1, "integration_settings": settings.name,
			"execution_user": "Administrator", "direct_policy": "Allow list"}).insert(ignore_permissions=True)
		return gw, conv.get_or_create_conversation(gw.name, "15550004444")

	def test_handoff_and_return_emit_once(self):
		gw, conversation = self._conversation()
		with patch.object(handoff, "send_free_text"):
			handoff.handoff_conversation(conversation, summary="x")
			handoff.handoff_conversation(conversation, summary="again")  # already handed off
		with patch.object(reply_api, "_require_reply"):
			reply_api.return_to_ai(conversation.name)
		items = self._list(gateway=gw.name)["items"]
		self.assertEqual(_types(items), ["conversation.handoff_started", "conversation.handoff_returned"])
		self.assertEqual({i["subject"]["name"] for i in items}, {conversation.name})

	def test_config_apply_emits_applied_with_the_revision(self):
		from huf.api.v1.config import engine, schemas
		from huf.api.v1.config.options import PlanOptions

		manifests = schemas.parse_request({"manifests": [{"apiVersion": "huf.dev/v1", "kind": "Skill", "metadata": {"name": "evt-skill"}, "spec": {"title": "evt-skill", "status": "Active"}}]})[0]
		self.addCleanup(lambda: [frappe.delete_doc(dt, n, force=True, ignore_permissions=True) for dt, f in (
			("Skill", {"name": "evt-skill"}), ("Huf Config Resource", {"resource_name": "evt-skill"}), ("Huf Config Revision", {"bundle": BUNDLE})) for n in frappe.get_all(dt, filters=f, pluck="name")])
		res = engine.apply(manifests, opts=PlanOptions(bundle=BUNDLE, source_ref="test:1"))
		self.assertTrue(res["applied"], res)
		item = self._list(types="config.applied", bundle=BUNDLE)["items"][0]
		self.assertEqual((item["data"]["revision"], item["data"]["source_ref"], item["subject"]["name"]), (res["revision"], "test:1", BUNDLE))
		engine.apply(manifests, opts=PlanOptions(bundle=BUNDLE, source_ref="test:1"))  # a no-op apply writes no revision, so no event
		self.assertEqual(len(self._list(types="config.applied")["items"]), 1)

	# --- feed, permission, stream -------------------------------------------------

	def test_feed_pages_by_cursor_and_filters_by_type_bundle_and_wildcard(self):
		for i in range(5):
			emit_mod.emit("config.applied", "bundle", BUNDLE, bundle=BUNDLE, data={"n": i})
		emit_mod.emit("operation.completed", "WhatsAppTemplate", "t", bundle="other")
		page = self._list(limit=2)
		self.assertEqual((len(page["items"]), page["has_more"]), (2, True))
		rest = self._list(after=page["last_event_id"], limit=100)
		self.assertEqual(len(rest["items"]), 4)
		self.assertFalse(rest["has_more"])
		self.assertEqual(len(self._list(bundle="other")["items"]), 1)
		self.assertEqual(len(self._list(types="operation.*")["items"]), 1)
		self.assertEqual(len(self._list(types="config.applied,operation.completed")["items"]), 6)
		with self.assertRaises(ValidationError):
			self._list(types="nope.type")
		with self.assertRaises(ValidationError):
			self._list(after="abc")

	def test_get_one_event_and_the_catalogue(self):
		eid = emit_mod.emit("config.applied", "bundle", BUNDLE, bundle=BUNDLE)
		self.assertEqual(endpoint.handle_get_event(_ctx(), eid)["id"], eid)
		with self.assertRaises(NotFoundError):
			endpoint.handle_get_event(_ctx(), "999999")
		self.assertIn("flow_run.step_entered", [t["type"] for t in endpoint.handle_event_types(_ctx())["types"]])

	def test_an_events_scope_is_required(self):
		from huf.api.v1.errors import AuthorizationError

		with self.assertRaises(AuthorizationError):
			endpoint.handle_list_events(_ctx(scopes=["flows:read"]))
		endpoint.handle_list_events(_ctx(scopes=["events:read"]))

	def test_events_are_filtered_by_what_the_caller_may_read(self):
		for email in (READER, NOBODY):
			if not frappe.db.exists("User", email):
				frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}).insert(ignore_permissions=True)
				self.addCleanup(lambda e=email: frappe.delete_doc("User", e, force=True, ignore_permissions=True))
		gw, _ = self._conversation()
		emit_mod.emit("message.status_changed", "message", "w1", gateway=gw.name, transition_key="sent")
		emit_mod.emit("config.applied", "bundle", BUNDLE, bundle=BUNDLE)
		frappe.get_doc({"doctype": "DocShare", "user": READER, "share_doctype": "Gateway", "share_name": gw.name, "read": 1}).insert(ignore_permissions=True)
		seen = {u: _types(feed.fetch(Viewer(u), 0)[0]) for u in ("Administrator", READER, NOBODY)}
		self.assertEqual(seen["Administrator"], ["message.status_changed", "config.applied"])
		self.assertEqual(seen[READER], ["message.status_changed"])  # the gateway, never the config event
		self.assertEqual(seen[NOBODY], [])
		_, cursor, _ = feed.fetch(Viewer(NOBODY), 0)
		self.assertTrue(cursor > 0)  # the cursor moves past events the caller may not see

	def test_stream_replays_resumes_and_ends(self):
		for i in range(3):
			emit_mod.emit("config.applied", "bundle", BUNDLE, bundle=BUNDLE, data={"n": i})
		with patch.object(endpoint, "SSE_MAX_TAIL_SECONDS", 0):
			chunks = list(endpoint._stream(Viewer("Administrator"), 0, None, None, None))
			self.assertEqual(len(chunks), 3)
			self.assertTrue(chunks[0].startswith("id: ") and "event: config.applied" in chunks[0])
			first_id = chunks[0].split("\n")[0].removeprefix("id: ")
			resumed = list(endpoint._stream(Viewer("Administrator"), int(first_id), None, None, None))
			self.assertEqual(len(resumed), 2)
			self.assertEqual(list(endpoint._stream(Viewer("Administrator"), 10**9, None, None, None)), [])
		body = json.loads(chunks[0].split("data: ")[1])
		self.assertEqual((body["type"], body["bundle"]), ("config.applied", BUNDLE))

	def test_stream_route_returns_an_event_stream_response(self):
		with patch.object(endpoint, "SSE_MAX_TAIL_SECONDS", 0):
			response = endpoint.handle_event_stream(_ctx())
			self.assertEqual(response.mimetype, "text/event-stream")
			self.assertEqual(response.headers["Cache-Control"], "no-cache")

	def test_retention_deletes_only_old_events(self):
		old = emit_mod.emit("config.applied", "bundle", "old")
		new = emit_mod.emit("config.applied", "bundle", "new")
		frappe.db.set_value(DOCTYPE, int(old), "creation", frappe.utils.add_to_date(frappe.utils.now_datetime(), days=-31), update_modified=False)
		self.assertEqual(retention.purge_expired(), 1)
		self.assertFalse(frappe.db.exists(DOCTYPE, int(old)))
		self.assertTrue(frappe.db.exists(DOCTYPE, int(new)))
		with patch.dict(frappe.conf, {"huf_events_retention_days": 0}):
			self.assertEqual(retention.purge_expired(), 0)
