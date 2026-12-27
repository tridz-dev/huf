# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""The WhatsApp template provider behind core's plug-in points, against the fake Graph API.

Direct mode (Huf's own store) end to end: the lookup, the core readers (send guard, flow preflight, reply composer,
template usage) and the ``/gateways/{gateway}/templates`` routes. Bridge mode (frappe_whatsapp) where it is installed.
"""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.channels.outbound import guard_steps
from huf.ai.channels.templates import lookup
from huf.ai.flow.runs import preflight
from huf.ai.whatsapp.template_access import lookup as wa_lookup
from huf.ai.whatsapp.templates_direct import ops, store
from huf.ai.whatsapp.tests.test_templates_direct import GW, _Base
from huf.api.v1 import registry
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.errors import ApiError, AuthorizationError, NotFoundError

NAME, LANG = "td_order_update", "en_US"


def _call(method, path, form=None, scopes=None):
	route, params = registry.match(path, method)
	frappe.local.form_dict = frappe._dict(form or {})
	ctx = RequestContext(user=frappe.session.user, auth_mode=AuthMode.SESSION, credential_scopes=scopes)
	return route.resolve_handler()(ctx, **params)


class TestDirectTemplates(_Base):
	def _approved(self, **over):
		made = ops.create(GW, self._payload(**over))
		self.assertTrue(made["success"], made)
		store.apply_status(None, GW, over.get("template_name", NAME), over.get("language_code", LANG), status="APPROVED")
		return made

	def test_lookup_finds_a_direct_template_in_the_neutral_shape(self):
		made = self._approved()
		found = lookup.find_template(GW, NAME)
		self.assertEqual((found["provider"], found["ref"], found["language"], found["status"]), ("whatsapp_direct", made["record"], LANG, "APPROVED"))
		self.assertEqual(found["parameters"]["body"], [{"index": 1, "sample": "Sam"}, {"index": 2, "sample": "A100"}])
		self.assertEqual(lookup.find_template(GW, made["record"])["name"], NAME)  # by record id too
		self.assertIsNone(lookup.find_template(GW, NAME, "de"))
		self.assertEqual([t["name"] for t in lookup.list_templates(GW, status="APPROVED")], [NAME])

	def test_two_languages_without_one_given_are_ambiguous(self):
		self._approved()
		self._approved(language_code="de")
		with self.assertRaises(lookup.TemplateAmbiguous):
			lookup.find_template(GW, NAME)
		self.assertEqual(lookup.find_template(GW, NAME, "de")["language"], "de")

	def test_core_readers_see_direct_templates(self):
		self._approved()
		request = {"channel": "whatsapp", "gateway": GW, "template": NAME, "recipient": "+15550001234",
			"token_names": ["a", "b"]}
		self.assertEqual(guard_steps.check_template(request), {"allow": True})
		self.assertEqual(guard_steps.check_template({**request, "token_names": ["a"]})["reason"], "template_params_invalid")
		self.assertTrue(preflight.template_exists(NAME, GW))
		self.assertFalse(preflight.template_exists("td_missing", GW))
		from huf.ai.channels import reply_api
		from huf.ai.solutions import template_usage

		rows = reply_api.list_templates(GW)["templates"]
		self.assertEqual([(r["template_name"], r["language_code"], r["provider"]) for r in rows], [(NAME, LANG, "whatsapp_direct")])
		self.assertEqual(template_usage.template_identity(NAME, GW), (f"gateway:{GW}", NAME, LANG))

	def test_a_template_that_is_not_approved_blocks_the_send(self):
		ops.create(GW, self._payload())
		request = {"channel": "whatsapp", "gateway": GW, "template": NAME, "recipient": "+15550001234", "token_names": ["a", "b"]}
		self.assertEqual(guard_steps.check_template(request)["reason"], "template_not_approved")
		self.assertEqual(lookup.list_templates(GW, status="APPROVED"), [])

	def test_rest_list_get_status(self):
		self._approved()
		listed = _call("GET", f"gateways/{GW}/templates", {"status": "approved"}, scopes=["templates:read"])
		self.assertEqual([t["name"] for t in listed["templates"]], [NAME])
		self.assertNotIn("components", listed["templates"][0]["extra"])
		got = _call("GET", f"gateways/{GW}/templates/{NAME}", scopes=["templates:read"])
		self.assertEqual((got["status"], len(got["parameters"]["body"])), ("APPROVED", 2))
		status = _call("GET", f"gateways/{GW}/templates/{NAME}/status", scopes=["templates:read"])
		self.assertEqual((status["status"], status["refreshed"]), ("APPROVED", False))
		with self.assertRaises(AuthorizationError):  # a refresh writes, so it needs the write scope
			_call("GET", f"gateways/{GW}/templates/{NAME}/status", {"refresh": "1"}, scopes=["templates:read"])
		self.assertTrue(_call("GET", f"gateways/{GW}/templates/{NAME}/status", {"refresh": "1"})["refreshed"])
		with self.assertRaises(NotFoundError):
			_call("GET", f"gateways/{GW}/templates/td_missing")
		with self.assertRaises(NotFoundError):
			_call("GET", "gateways/no-such-gw/templates")
		with self.assertRaises(AuthorizationError):
			_call("GET", f"gateways/{GW}/templates", scopes=["templates:write"])

	def test_rest_create_edit_delete(self):
		with self.assertRaises(AuthorizationError):
			_call("POST", f"gateways/{GW}/templates", self._payload(), scopes=["templates:read"])
		made = _call("POST", f"gateways/{GW}/templates", self._payload(), scopes=["templates:write"])
		self.assertEqual((made["success"], made["status"]), (True, "PENDING"))
		with self.assertRaises(ApiError) as again:
			_call("POST", f"gateways/{GW}/templates", self._payload())
		self.assertEqual(again.exception.code, "create_failed")
		self.server.approve(NAME, LANG)
		store.apply_status(None, GW, NAME, LANG, status="APPROVED")
		edited = _call("POST", f"gateways/{GW}/templates/{NAME}", {"template": "Hello {{1}}, order {{2}} is on its way.",
			"sample_values": "Sam,A100", "category": "UTILITY"}, scopes=["templates:write"])
		self.assertEqual((edited["success"], edited["status"]), (True, "PENDING"))
		self.assertIn("on its way", lookup.find_template(GW, NAME)["body"])
		deleted = _call("POST", f"gateways/{GW}/templates/{NAME}/delete", {"language": LANG}, scopes=["templates:write"])
		self.assertTrue(deleted["success"])
		self.assertIsNone(lookup.find_template(GW, NAME))
		self.assertNotIn((NAME, LANG), self.server.templates)


class TestDirectParameters(IntegrationTestCase):
	def test_header_buttons_and_named_body(self):
		components = [
			{"type": "HEADER", "format": "IMAGE"},
			{"type": "BODY", "text": "Hi {{first_name}}, code {{code}}",
				"example": {"body_text_named_params": [{"param_name": "first_name", "example": "Sam"}]}},
			{"type": "BUTTONS", "buttons": [
				{"type": "QUICK_REPLY", "text": "Stop"},
				{"type": "URL", "text": "Open", "url": "https://example.com/{{1}}"},
				{"type": "URL", "text": "Home", "url": "https://example.com/"},
				{"type": "COPY_CODE", "example": "ABC"},
			]},
		]
		fmt, params = wa_lookup.direct_parameters(components)
		self.assertEqual(fmt, "NAMED")
		self.assertEqual(params["body"], [{"name": "first_name", "sample": "Sam"}, {"name": "code", "sample": None}])
		self.assertEqual(params["header"], {"type": "IMAGE", "required": True, "default_link": None})
		self.assertEqual([(b["index"], b["sub_type"], b["required"]) for b in params["buttons"]],
			[(0, "quick_reply", False), (1, "url", True), (3, "copy_code", True)])
		self.assertFalse(params["carousel"])
		self.assertEqual(wa_lookup.direct_parameters(None), ("POSITIONAL", {"body": [], "header": None, "buttons": [], "carousel": False}))


class TestBridgeTemplates(IntegrationTestCase):
	"""frappe_whatsapp rows of the gateway's own account (skipped without frappe_whatsapp)."""

	ACC, BGW = "ta-acc", "ta-bridge-gw"

	def setUp(self):
		if not frappe.db.exists("DocType", "WhatsApp Templates"):
			self.skipTest("frappe_whatsapp not installed")
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		frappe.get_doc({"doctype": "Gateway", "name": self.BGW, "gateway_name": self.BGW, "provider": "WhatsApp",
			"whatsapp_account": self.ACC}).db_insert()
		for account, lang in ((self.ACC, "en"), ("ta-other-acc", "fr")):
			frappe.get_doc({"doctype": "WhatsApp Templates", "name": f"ta_hello-{lang}", "template_name": f"ta_hello_{lang}",
				"actual_name": "ta_hello", "language_code": lang, "category": "MARKETING", "template": "Hello {{1}}",
				"status": "APPROVED", "whatsapp_account": account}).db_insert()

	def test_only_the_gateways_account_is_seen(self):
		found = lookup.find_template(self.BGW, "ta_hello")
		self.assertEqual((found["provider"], found["ref"], found["category"]), ("whatsapp_bridge", "ta_hello-en", "MARKETING"))
		self.assertEqual(found["parameters"]["body"][0]["index"], 1)
		self.assertEqual(found["extra"]["account"], self.ACC)
		self.assertIsNone(lookup.find_template(self.BGW, "ta_hello", "fr"))
		self.assertEqual([t["ref"] for t in lookup.list_templates(self.BGW)], ["ta_hello-en"])
		self.assertTrue(preflight.template_exists("ta_hello", self.BGW))

	def test_a_contradicting_state_marks_the_template_blocked(self):
		with patch.object(wa_lookup, "state_blocks", return_value=True):
			found = lookup.find_template(self.BGW, "ta_hello")
		self.assertTrue(found["blocked"])
		request = {"channel": "whatsapp", "gateway": self.BGW, "template": "ta_hello", "recipient": "+15550001234", "token_names": ["a"]}
		with patch.object(wa_lookup, "state_blocks", return_value=True):
			self.assertEqual(guard_steps.check_template(request)["reason"], "template_not_approved")


class TestStateBlocks(IntegrationTestCase):
	def test_state_row_that_contradicts_approved_blocks(self):
		cases = (
			(None, False),
			({"status": "APPROVED"}, False),
			({"status": "", "last_event": "REINSTATED"}, False),
			({"status": "PAUSED"}, True),
			({"status": "APPROVED", "last_event": "FLAGGED"}, True),
		)
		for state, blocks in cases:
			with (
				self.subTest(state=state),
				patch.object(frappe.db, "exists", return_value=True),
				patch.object(frappe.db, "get_value", return_value=state),
			):
				self.assertEqual(wa_lookup.state_blocks("acct", "tpl-en"), blocks)
