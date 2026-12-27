"""WhatsApp Flows: list/sync, send payload, nfm_reply recording + summary, permission."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.channels import wa_flows
from huf.ai.gateway_adapters import whatsapp_inbound as inbound
from huf.ai.gateway_adapters import whatsapp_messages as wm


def _resp(body, status=200):
	r = MagicMock()
	r.status_code = status
	r.json.return_value = body
	return r


class TestWaFlows(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		settings = frappe.get_doc(
			{
				"doctype": "Integration Settings",
				"service": "whatsapp",
				"credentials": [
					{"key": "phone_number_id", "value": "555" + str(int(frappe.generate_hash(length=7), 16) % 10**8).zfill(8)},
					{"key": "access_token", "value": "tok"},
					{"key": "business_account_id", "value": "waba1"},
					{"key": "webhook_verify_token", "value": "verify"},
					{"key": "app_secret", "value": "sec"},
				],
			}
		).insert(ignore_permissions=True)
		self.gw = frappe.get_doc(
			{
				"doctype": "Gateway", "gateway_name": "Flows " + frappe.generate_hash(length=6), "provider": "WhatsApp",
				"is_enabled": 1, "integration_settings": settings.name, "execution_user": "Administrator",
				"direct_policy": "Allow list",
			}
		).insert(ignore_permissions=True)

	def _flow(self, fid="F1", name="Signup", status="PUBLISHED"):
		return frappe.get_doc(
			{"doctype": "WhatsApp Flow Cache", "gateway": self.gw.name, "flow_id": fid, "flow_name": name, "status": status}
		).insert(ignore_permissions=True)

	def test_list_syncs_cache(self):
		self._flow("OLD", "Gone")
		calls = []

		def http_get(url, params=None, headers=None):
			calls.append(url)
			return _resp({"data": [{"id": "F1", "name": "Signup", "status": "PUBLISHED", "categories": ["SIGN_UP"]}]})

		rows = wa_flows.sync_flows(self.gw.name, http_get=http_get)
		self.assertTrue(calls[0].endswith("/waba1/flows"))
		self.assertEqual([r["flow_id"] for r in rows], ["F1"])
		self.assertEqual(rows[0]["categories"], "SIGN_UP")
		self.assertFalse(frappe.db.exists("WhatsApp Flow Cache", {"flow_id": "OLD"}))

	def test_sync_keeps_a_gone_flow_that_form_answers_still_link_to(self):
		gone = self._flow("GONE", "Old form")
		frappe.get_doc({"doctype": "WhatsApp Flow Response", "gateway": self.gw.name, "flow": gone.name, "flow_token": "huf:GONE:x",
			"response": "{}"}).insert(ignore_permissions=True, ignore_links=True)
		self._flow("OLD", "Unused")

		def http_get(url, params=None, headers=None):
			return _resp({"data": [{"id": "F1", "name": "Signup", "status": "PUBLISHED", "categories": ["SIGN_UP"]}]})

		rows = wa_flows.sync_flows(self.gw.name, http_get=http_get)  # used to fail: LinkExistsError on the delete
		self.assertEqual([r["flow_id"] for r in rows], ["F1"])
		self.assertEqual(frappe.db.get_value("WhatsApp Flow Cache", gone.name, "status"), wa_flows.GONE_STATUS)
		self.assertFalse(frappe.db.exists("WhatsApp Flow Cache", {"flow_id": "OLD"}))
		self.assertEqual(wa_flows.send_flow(self.gw.name, "15550001111", "Old form", "Open")["error"], "flow_not_sendable")

	def test_a_timeout_a_network_failure_and_an_unreadable_answer_are_told_apart(self):
		import requests

		def timeout(url, params=None, headers=None):
			raise requests.ReadTimeout("secret-token-text")

		def down(url, params=None, headers=None):
			raise requests.ConnectionError("secret-token-text")

		for fn, wanted in ((timeout, "Meta did not answer in time."), (down, "Couldn't reach Meta.")):
			with self.assertRaises(frappe.ValidationError) as ctx:
				wa_flows.sync_flows(self.gw.name, http_get=fn)
			self.assertIn(wanted, str(ctx.exception))
			self.assertNotIn("secret-token-text", str(ctx.exception))
		self.assertIn("(ValueError)", wa_flows._unreachable(ValueError("a local bug, not Meta")))

	def test_list_requires_admin(self):
		user = "flows-nobody@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "N", "send_welcome_email": 0}).insert(ignore_permissions=True)
		frappe.set_user(user)
		with self.assertRaises(frappe.PermissionError):
			wa_flows.list_wa_flows(self.gw.name)

	def test_payload_shape(self):
		payload, errors = wm.build_flow_payload(
			"15550001111", "Fill in", flow_id="F1", flow_cta="Open", flow_token="t", screen="S1", flow_data={"a": 1}
		)
		self.assertFalse(errors)
		inter = payload["interactive"]
		self.assertEqual(inter["type"], "flow")
		params = inter["action"]["parameters"]
		self.assertEqual(inter["action"]["name"], "flow")
		self.assertEqual((params["flow_id"], params["flow_cta"], params["flow_token"]), ("F1", "Open", "t"))
		self.assertEqual(params["flow_action_payload"], {"screen": "S1", "data": {"a": 1}})

	def test_send_flow_builds_spec_and_gates(self):
		self._flow()
		sent = {}

		def send(acct, to, kind, spec):
			sent.update(kind=kind, spec=spec)
			return {"message_id": "wamid.1"}

		with (
			patch("huf.ai.whatsapp.management._free_form_gate", return_value=None),
			patch("huf.ai.whatsapp.management._resolve_account_name", return_value="acct"),
			patch("huf.ai.whatsapp.outbound_policy.check_recipient"),
		):
			out = wa_flows.send_flow(self.gw.name, "15550001111", "Signup", "Open", screen="S1", data={"x": 1}, send=send)
		self.assertTrue(out["success"])
		self.assertEqual(sent["kind"], "flow")
		self.assertEqual(sent["spec"]["flow_id"], "F1")
		self.assertTrue(sent["spec"]["flow_token"].startswith("huf:F1:"))
		with patch("huf.ai.whatsapp.management._free_form_gate", return_value={"success": False, "error": "window_closed"}), patch(
			"huf.ai.whatsapp.outbound_policy.check_recipient"
		):
			self.assertEqual(wa_flows.send_flow(self.gw.name, "15550001111", "Signup", "Open")["error"], "window_closed")
		self.assertEqual(wa_flows.send_flow(self.gw.name, "15550001111", "Nope", "Open")["error"], "flow_not_found")

	def test_nfm_reply_summary_text(self):
		msg = {"type": "interactive", "interactive": {"type": "nfm_reply", "nfm_reply": {
			"name": "flow", "response_json": json.dumps({"flow_token": "huf:F1:abc", "city": "Pune", "n": 2})}}}
		self.assertEqual(inbound.render_message_text(msg), "Form submitted: city=Pune, n=2")

	def test_nfm_reply_hook_records_response(self):
		flow = self._flow()
		conv = frappe.get_doc(
			{"doctype": "Channel Conversation", "gateway": self.gw.name, "channel": "whatsapp", "contact_handle": "15550003333"}
		).insert(ignore_permissions=True)
		nfm = {"name": "flow", "response_json": json.dumps({"flow_token": "huf:F1:abc", "city": "Pune"})}
		event = frappe.get_doc(
			{
				"doctype": "Gateway Event", "gateway": self.gw.name, "idempotency_key": frappe.generate_hash(length=12),
				"status": "Queued", "target_type": "Agent", "target_agent": "Fake", "message_text": "x",
				"sender_id": "15550003333", "channel_conversation": conv.name,
				"raw_payload": json.dumps({"message": {"interactive": {"type": "nfm_reply", "nfm_reply": nfm}}}),
			}
		)
		event.insert(ignore_permissions=True, ignore_links=True)
		self.assertIsNone(wa_flows.flow_response_hook({"gateway": self.gw.name, "event": event.name}))
		row = frappe.get_all("WhatsApp Flow Response", {"gateway": self.gw.name}, ["conversation", "flow", "flow_token", "response"])
		self.assertEqual(len(row), 1)
		self.assertEqual((row[0].conversation, row[0].flow, row[0].flow_token), (conv.name, flow.name, "huf:F1:abc"))
		self.assertEqual(json.loads(row[0].response)["city"], "Pune")

	def _nfm_event(self, nfm):
		conv = frappe.get_doc(
			{"doctype": "Channel Conversation", "gateway": self.gw.name, "channel": "whatsapp", "contact_handle": "15550004444"}
		).insert(ignore_permissions=True)
		event = frappe.get_doc(
			{
				"doctype": "Gateway Event", "gateway": self.gw.name, "idempotency_key": frappe.generate_hash(length=12),
				"status": "Queued", "target_type": "Agent", "target_agent": "Fake", "message_text": "x",
				"sender_id": "15550004444", "channel_conversation": conv.name,
				"raw_payload": json.dumps({"message": {"id": "m1", "interactive": {"type": "nfm_reply", "nfm_reply": nfm}}}),
			}
		)
		event.insert(ignore_permissions=True, ignore_links=True)
		return event

	def test_nfm_reply_answers_scrubbed_from_gateway_event(self):
		self._flow()
		answers = {"flow_token": "huf:F1:secrettok1234", "full_name": "Asha Rao", "city": "Pune", "dob": "1990-01-02"}
		event = self._nfm_event({"name": "flow", "body": "Sent", "response_json": json.dumps(answers)})
		wa_flows.flow_response_hook({"gateway": self.gw.name, "event": event.name})
		stored = frappe.db.get_value("Gateway Event", event.name, "raw_payload")
		for needle in ("Asha Rao", "Pune", "1990-01-02", "secrettok1234"):
			self.assertNotIn(needle, stored)
		nfm = json.loads(stored)["message"]["interactive"]["nfm_reply"]
		red = json.loads(nfm["response_json"])
		self.assertEqual(red["_redacted"], "see WhatsApp Flow Response")
		self.assertEqual(red["keys"], ["city", "dob", "full_name"])
		self.assertTrue(red["flow_token"].startswith("huf:F1:***"))
		self.assertEqual(json.loads(stored)["message"]["id"], "m1")  # rest of the payload kept
		self.assertNotIn("body", nfm)

	def test_record_response_receives_full_answers_before_scrub(self):
		self._flow()
		answers = {"flow_token": "huf:F1:abc", "full_name": "Asha Rao", "city": "Pune"}
		event = self._nfm_event({"name": "flow", "response_json": json.dumps(answers)})
		seen = {}
		real = wa_flows.record_response

		def spy(gateway, nfm, conversation=None):
			seen["raw"] = frappe.db.get_value("Gateway Event", event.name, "raw_payload")
			seen["answers"] = json.loads(nfm["response_json"])
			return real(gateway, nfm, conversation)

		with patch.object(wa_flows, "record_response", side_effect=spy):
			wa_flows.flow_response_hook({"gateway": self.gw.name, "event": event.name})
		self.assertEqual(seen["answers"], answers)
		self.assertIn("Asha Rao", seen["raw"])  # still unscrubbed when the recorder ran
		resp = frappe.get_all("WhatsApp Flow Response", {"gateway": self.gw.name}, ["response"])
		self.assertEqual(json.loads(resp[0].response)["full_name"], "Asha Rao")

	def test_form_answers_reach_a_flow_trigger_as_data(self):
		from huf.ai.gateway_adapters import whatsapp_hooks
		from huf.ai.flow.gateways import gateway_payload

		self._flow(name="Pickup address")
		answers = {"flow_token": "huf:F1:abc", "building": "Tower 2", "street": "Marina Walk, Dubai", "notes": "a=b, c=d"}
		event = self._nfm_event({"name": "flow", "response_json": json.dumps(answers)})
		wa_flows.flow_response_hook({"gateway": self.gw.name, "event": event.name})
		event.reload()
		gateway = frappe.get_doc("Gateway", self.gw.name)
		payload = gateway_payload.build_payload(event, gateway, [], whatsapp_hooks.extra_event_fields)
		self.assertEqual(payload["form"], {"building": "Tower 2", "street": "Marina Walk, Dubai", "notes": "a=b, c=d"})
		self.assertEqual(payload["form_name"], "Pickup address")
		self.assertNotIn("flow_token", payload["form"])
		self.assertNotIn("Marina", frappe.db.get_value("Gateway Event", event.name, "raw_payload"))  # still scrubbed on the event

	def test_other_messages_have_no_form(self):
		from huf.ai.gateway_adapters.trigger_extras import whatsapp_fields as wf

		self.assertEqual(wf.form_extras("GWE-NONE"), {})
		self.assertEqual(wf.form_extras(None), {})

	def test_hook_is_idempotent_after_scrub(self):
		self._flow()
		event = self._nfm_event({"response_json": json.dumps({"flow_token": "huf:F1:abc", "city": "Pune"})})
		ctx = {"gateway": self.gw.name, "event": event.name}
		wa_flows.flow_response_hook(ctx)
		wa_flows.flow_response_hook(ctx)
		self.assertEqual(frappe.db.count("WhatsApp Flow Response", {"gateway": self.gw.name}), 1)

	def test_record_failure_leaves_payload_unscrubbed(self):
		self._flow()
		event = self._nfm_event({"response_json": json.dumps({"flow_token": "huf:F1:abc", "city": "Pune"})})
		with patch.object(wa_flows, "record_response", side_effect=RuntimeError("boom")):
			with self.assertRaises(RuntimeError):
				wa_flows.flow_response_hook({"gateway": self.gw.name, "event": event.name})
		self.assertIn("Pune", frappe.db.get_value("Gateway Event", event.name, "raw_payload"))

	def test_other_interactive_types_not_scrubbed(self):
		event = self._nfm_event(None)
		raw = {"message": {"interactive": {"type": "button_reply", "button_reply": {"id": "b1", "title": "Yes please"}}}}
		frappe.db.set_value("Gateway Event", event.name, "raw_payload", json.dumps(raw))
		wa_flows.flow_response_hook({"gateway": self.gw.name, "event": event.name})
		self.assertEqual(json.loads(frappe.db.get_value("Gateway Event", event.name, "raw_payload")), raw)


class TestWaFlowsManage(IntegrationTestCase):
	"""create_flow / upload_flow_json / validate_flow / publish_flow / draft send (Meta Flows management API)."""

	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		self.creds = {"base": "https://graph.example/v21.0", "waba_id": "waba1", "token": "tok-secret"}

	def _post(self, body, status=200):
		calls = []

		def http_post(url, data=None, files=None, headers=None):
			calls.append({"url": url, "data": data, "files": files, "headers": headers})
			return _resp(body, status)

		return http_post, calls

	def test_create_flow_posts_name_categories(self):
		post, calls = self._post({"id": "F9"})
		with patch.object(wa_flows.token_check, "resolve_credentials", return_value=self.creds):
			out = wa_flows.create_flow_api("gw", "form_single_t1", ["SIGN_UP"], http_post=post)
		self.assertEqual(out["id"], "F9")
		self.assertTrue(calls[0]["url"].endswith("/waba1/flows"))
		self.assertEqual(calls[0]["data"]["name"], "form_single_t1")
		self.assertEqual(json.loads(calls[0]["data"]["categories"]), ["SIGN_UP"])

	def test_create_flow_refuses_bad_name(self):
		post, calls = self._post({"id": "F9"})
		with patch.object(wa_flows.token_check, "resolve_credentials", return_value=self.creds):
			with self.assertRaises(frappe.ValidationError):
				wa_flows.create_flow_api("gw", "Bad Name!", ["SIGN_UP"], http_post=post)
		self.assertEqual(calls, [])

	def test_upload_json_returns_validation_errors(self):
		post, calls = self._post({"success": True, "validation_errors": [{"error": "X", "message": "bad"}]})
		with patch.object(wa_flows.token_check, "resolve_credentials", return_value=self.creds):
			out = wa_flows.upload_flow_json_api("gw", "F9", {"version": "7.0", "screens": []}, http_post=post)
		self.assertTrue(calls[0]["url"].endswith("/F9/assets"))
		self.assertEqual(calls[0]["files"]["file"][0], "flow.json")
		self.assertEqual(calls[0]["data"]["asset_type"], "FLOW_JSON")
		self.assertEqual(out["validation_errors"][0]["error"], "X")
		self.assertNotIn("tok-secret", json.dumps(out))

	def test_publish_blocked_when_validation_errors_exist(self):
		post, calls = self._post({"success": True})
		with patch.object(wa_flows, "fetch_flow_validation", return_value=[{"error": "X"}]):
			with patch.object(wa_flows.token_check, "resolve_credentials", return_value=self.creds):
				with self.assertRaises(frappe.ValidationError):
					wa_flows.publish_flow_api("gw", "F9", http_post=post)
		self.assertEqual(calls, [])

	def test_publish_posts(self):
		post, calls = self._post({"success": True})
		with patch.object(wa_flows, "fetch_flow_validation", return_value=[]):
			with patch.object(wa_flows.token_check, "resolve_credentials", return_value=self.creds):
				self.assertTrue(wa_flows.publish_flow_api("gw", "F9", http_post=post)["success"])
		self.assertTrue(calls[0]["url"].endswith("/F9/publish"))

	def test_draft_spec_sets_mode(self):
		spec = wa_flows.build_flow_spec("F9", "Open", "body", draft=True, screen="S1")
		self.assertEqual(spec["mode"], "draft")
		self.assertTrue(spec["flow_token"].startswith("huf:F9:"))
		self.assertNotIn("mode", wa_flows.build_flow_spec("F9", "Open", "body"))

	def test_parsed_response_keeps_flow_token_and_fields(self):
		nfm = {"response_json": json.dumps({"flow_token": "t", "name": "A", "consent": True})}
		self.assertEqual(wa_flows.parsed_response(nfm)["name"], "A")
		self.assertTrue(wa_flows.parsed_response(nfm)["consent"])

	def _as_nobody(self):
		user = "flows-nobody@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "N", "send_welcome_email": 0}).insert(ignore_permissions=True)
		frappe.set_user(user)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_publish_and_validation_refuse_non_admin_before_any_network(self):
		self._as_nobody()
		resolve = MagicMock(return_value=self.creds)
		with patch.object(wa_flows.token_check, "resolve_credentials", resolve):
			with self.assertRaises(frappe.PermissionError):
				wa_flows.fetch_flow_validation("gw", "F9", http_get=MagicMock())
			with self.assertRaises(frappe.PermissionError):
				wa_flows.publish_flow_api("gw", "F9", http_post=MagicMock())
		resolve.assert_not_called()

	def test_signed_token_binds_flow_event_sender_and_expires(self):
		now = frappe.utils.now_datetime()
		token = wa_flows.sign_flow_token("F1", "EV-1", "+15551234567", now=now)
		self.assertTrue(token.startswith("huf:F1:EV-1."))
		self.assertNotIn("15551234567", token)
		self.assertEqual(wa_flows.verify_flow_token(token, sender="15551234567")["event"], "EV-1")
		self.assertIsNone(wa_flows.verify_flow_token(token, sender="15550000000"))
		self.assertIsNone(wa_flows.verify_flow_token(token.replace("EV-1", "EV-2")))
		self.assertIsNone(wa_flows.verify_flow_token("huf:F1:EV-1.abc.1.2"))
		self.assertIsNone(wa_flows.verify_flow_token("", sender="1"))
		self.assertIsNone(wa_flows.verify_flow_token(token, now=frappe.utils.add_to_date(now, hours=25)))

	def test_masked_signed_token_hides_event_and_sender(self):
		token = wa_flows.sign_flow_token("F1", "EV-1", "15551234567")
		masked = wa_flows._mask_token(token)
		self.assertNotIn("EV-1", masked)
		self.assertTrue(masked.startswith("huf:F1:***"))

