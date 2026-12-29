# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``WhatsAppGateway`` config kind: one manifest sets up a number (credential, gateway, hours, holidays, consent)."""

from __future__ import annotations

import json
import unittest

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai import secrets as stash
from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.permissions_api import create_service_user
from huf.ai.service_access import service_users
from huf.ai.whatsapp.setup import config_kinds, credential_sync
from huf.api.v1.config import engine, kind_schemas, schemas

NAME = "cfgwa-biz1"
EXEC_USER = "cfgwa-exec@example.com"
HOST = "127.0.0.1:8615"
TOKEN = "EAAG-cfgwa-not-a-real-token"
APP_SECRET = "cfgwa-app-secret-not-real"
VERIFY = "cfgwa-verify-not-real"
PHONE_ID = "100000000777"


def _parse(*manifests):
	return schemas.parse_request({"manifests": list(manifests)})[0]


def _manifest(ref=None, name=NAME, **spec):
	body = {
		"mode": "sandbox", "graph_api_url": f"http://{HOST}", "phone_number_id": PHONE_ID,
		"business_account_id": "200000000777", "app_id": "300000000777", "execution_user": EXEC_USER, "is_enabled": True,
		"business_hours_enabled": True, "after_hours_mode": "away_message", "away_message": "We are closed.",
		"business_hours": [{"weekday": "Monday", "start_time": "09:00", "end_time": "17:30"}],
		"holidays": [{"holiday_date": "2026-12-25", "description": "Christmas"}],
		"opt_out_keywords": "stop, unsubscribe", "inbound_sender_limit": 15,
		**spec,
	}
	if ref:
		body["credentials"] = {"secretRef": ref}
	return {"apiVersion": "huf.dev/v1", "kind": "WhatsAppGateway", "metadata": {"name": name}, "spec": body}


class TestKindShape(unittest.TestCase):
	def test_registered_and_schema_lists_the_connection_keys(self):
		schema = kind_schemas.kind_schema("WhatsAppGateway")["properties"]["spec"]["properties"]
		for key in ("mode", "graph_api_url", "phone_number_id", "credentials", "business_hours", "holidays", "direct_policy"):
			self.assertIn(key, schema)
		self.assertNotIn("access_token", schema)

	def test_inline_secrets_and_non_stash_refs_are_refused(self):
		for spec in ({"access_token": "x"}, {"app_secret": "x"}, {"webhook_verify_token": "x"}):
			with self.assertRaises(Exception):
				engine.validate_manifests(_parse(_manifest(**spec)))
		with self.assertRaises(Exception):
			engine.validate_manifests(_parse(_manifest("huf_site_key")))
		with self.assertRaises(Exception):
			engine.validate_manifests(_parse(_manifest("stash://SS-1", business_hours=[{"weekday": "Monday", "start_time": "9am"}])))
		engine.validate_manifests(_parse(_manifest("stash://SS-1")))

	def test_time_helper(self):
		from datetime import timedelta

		self.assertEqual(config_kinds._clock("9:05"), "09:05:00")
		self.assertEqual(config_kinds._clock(timedelta(hours=9, minutes=5)), "09:05:00")
		self.assertEqual(config_kinds._clock("25:00"), "")


class TestWhatsAppGatewayKind(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._made = []
		self._cleanup()
		self._prev_hosts = frappe.local.conf.get("whatsapp_sandbox_graph_hosts")
		frappe.local.conf["whatsapp_sandbox_graph_hosts"] = [HOST]
		files = patch("huf.ai.gateway_adapters.whatsapp_parts.sandbox_graph.site_file_hosts", return_value=set())  # the site's own file is not under test
		files.start()
		self.addCleanup(files.stop)
		if not frappe.db.exists("Role", "Huf Gateway User"):
			frappe.get_doc({"doctype": "Role", "role_name": "Huf Gateway User"}).insert(ignore_permissions=True)
		if not frappe.db.exists("User", EXEC_USER):
			user = frappe.get_doc(
				{"doctype": "User", "email": EXEC_USER, "first_name": "CfgWa", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
			user.add_roles("Huf Gateway User")
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")
		if self._prev_hosts is None:
			frappe.local.conf.pop("whatsapp_sandbox_graph_hosts", None)
		else:
			frappe.local.conf["whatsapp_sandbox_graph_hosts"] = self._prev_hosts
		self._cleanup()

	def _cleanup(self):
		frappe.db.rollback()
		if frappe.db.exists("Gateway", NAME):
			settings = frappe.db.get_value("Gateway", NAME, "integration_settings")
			frappe.delete_doc("Gateway", NAME, force=True, ignore_permissions=True)
			if settings:
				frappe.delete_doc("Integration Settings", settings, force=True, ignore_permissions=True)
		for name in frappe.get_all("Huf Config Resource", filters={"resource_name": ["like", "cfgwa-%"]}, pluck="name"):
			frappe.delete_doc("Huf Config Resource", name, force=True, ignore_permissions=True)
		for name in self._made:
			if frappe.db.exists("Huf Secret Stash", name):
				frappe.delete_doc("Huf Secret Stash", name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _stash(self, **over):
		values = {"access_token": TOKEN, "app_secret": APP_SECRET, "webhook_verify_token": VERIFY, **over}
		ref = stash.stash_secret(values, "config test")["credentials_ref"]
		self._made.append(ref)
		return f"stash://{ref}"

	def _plan(self, *m):
		return engine.plan(_parse(*m))

	def _apply(self, *m, **kw):
		return engine.apply(_parse(*m), **kw)

	def _creds(self):
		return credential_sync.credentials_of(frappe.get_doc("Integration Settings", frappe.db.get_value("Gateway", NAME, "integration_settings")))

	# --- plan -------------------------------------------------------------------

	def test_plan_shows_a_placeholder_never_a_secret_and_consumes_nothing(self):
		ref = self._stash()
		plan = self._plan(_manifest(ref))
		self.assertTrue(plan["ok"], plan)
		item = plan["items"][0]
		self.assertEqual(item["action"], "create")
		self.assertIn({"field": "credentials.secretRef", "from": None, "to": "<from stash>"}, item["changes"])
		text = json.dumps(plan)
		for needle in (TOKEN, APP_SECRET, VERIFY, ref):
			self.assertNotIn(needle, text)
		self.assertEqual(stash.inspect_stash(ref.removeprefix("stash://"))["state"], "ok")
		self.assertFalse(frappe.db.exists("Gateway", NAME))

	def test_unlisted_sandbox_host_and_live_with_a_url_are_refused(self):
		ref = self._stash()
		item = self._plan(_manifest(ref, graph_api_url="http://evil.example:9999"))["items"][0]
		self.assertEqual((item["action"], item["error"]["code"]), ("error", "sandbox_host_not_allowed"))
		item = self._plan(_manifest(ref, mode="live"))["items"][0]
		self.assertEqual(item["action"], "error")
		self.assertIn("only for mode sandbox", item["error"]["message"])
		frappe.local.conf["whatsapp_sandbox_graph_hosts"] = []
		item = self._plan(_manifest(ref))["items"][0]
		self.assertEqual(item["error"]["code"], "sandbox_host_not_allowed")

	def test_creating_needs_credentials_and_a_complete_stash(self):
		item = self._plan(_manifest(None))["items"][0]
		self.assertEqual(item["error"]["code"], "secret_ref_required")
		partial = self._stash()
		partial_ref = stash.stash_secret({"access_token": TOKEN}, "config test")["credentials_ref"]
		self._made.append(partial_ref)
		item = self._plan(_manifest(f"stash://{partial_ref}"))["items"][0]
		self.assertEqual(item["error"]["code"], "secret_ref_field_missing")
		self.assertIn("app_secret", item["error"]["message"])
		item = self._plan(_manifest(self._stash(), phone_number_id=""))["items"][0]
		self.assertEqual(item["action"], "error")
		self.assertEqual(partial.startswith("stash://"), True)

	# --- apply ------------------------------------------------------------------

	def test_apply_writes_credential_gateway_hours_holidays_and_consent_in_one_call(self):
		ref = self._stash()
		res = self._apply(_manifest(ref))
		self.assertTrue(res["applied"], res)
		self.assertNotIn(TOKEN, json.dumps(res))
		gw = frappe.get_doc("Gateway", NAME)
		self.assertEqual((gw.provider, gw.is_enabled, gw.execution_user), ("WhatsApp", 1, EXEC_USER))
		self.assertEqual(gw.phone_number_id, PHONE_ID)
		self.assertEqual((gw.opt_out_keywords, gw.inbound_sender_limit, gw.after_hours_mode), ("stop, unsubscribe", 15, "away_message"))
		self.assertEqual([(r.weekday, str(r.start_time), str(r.end_time)) for r in gw.business_hours], [("Monday", "9:00:00", "17:30:00")])
		self.assertEqual([(str(r.holiday_date), r.description) for r in gw.holidays], [("2026-12-25", "Christmas")])
		creds = self._creds()
		self.assertEqual(
			(creds["access_token"], creds["app_secret"], creds["webhook_verify_token"], creds["graph_api_url"]),
			(TOKEN, APP_SECRET, VERIFY, f"http://{HOST}"),
		)
		self.assertEqual(stash.inspect_stash(ref.removeprefix("stash://"))["state"], "consumed")

	def test_the_kind_sets_an_open_number_and_refuses_it_without_the_acknowledgement(self):
		"""``direct_policy: Open`` is opt-in (#1306): the tick box and a sender limit. The kind carries both."""
		plan = self._plan(_manifest(self._stash(), direct_policy="Open"))
		self.assertFalse(plan["ok"], plan)  # no open_direct_ack: the gateway rule refuses it at apply
		res = self._apply(_manifest(self._stash(), direct_policy="Open"))
		self.assertFalse(res["applied"], res)
		self.assertFalse(frappe.db.exists("Gateway", NAME) and frappe.db.get_value("Gateway", NAME, "direct_policy") == "Open")
		res = self._apply(_manifest(self._stash(), direct_policy="Open", open_direct_ack=True, inbound_sender_limit=20))
		self.assertTrue(res["applied"], res)
		gw = frappe.get_doc("Gateway", NAME)
		self.assertEqual((gw.direct_policy, gw.open_direct_ack, gw.inbound_sender_limit), ("Open", 1, 20))

	def test_reapplying_the_same_manifest_with_the_spent_ref_is_a_noop(self):
		ref = self._stash()
		self._apply(_manifest(ref))
		again = self._apply(_manifest(ref))
		self.assertTrue(again["applied"], again)
		self.assertEqual((again["summary"]["noop"], again["items"][0]["status"]), (1, "unchanged"))

	def test_a_changed_window_updates_only_the_hours_and_keeps_the_secret(self):
		ref = self._stash()
		self._apply(_manifest(ref))
		changed = _manifest(ref, business_hours=[{"weekday": "Monday", "start_time": "08:00", "end_time": "17:30"}])
		plan = self._plan(changed)
		self.assertEqual([c["field"] for c in plan["items"][0]["changes"]], ["business_hours"])
		self.assertTrue(self._apply(changed)["applied"])
		self.assertEqual(str(frappe.get_doc("Gateway", NAME).business_hours[0].start_time), "8:00:00")
		self.assertEqual(self._creds()["access_token"], TOKEN)
		without_ref = _manifest(None, away_message="Back tomorrow.")
		self.assertTrue(self._apply(without_ref)["applied"])
		self.assertEqual(frappe.db.get_value("Gateway", NAME, "away_message"), "Back tomorrow.")
		self.assertEqual(self._creds()["access_token"], TOKEN)

	def test_the_kind_links_a_catalog_and_product_messages_can_use_it(self):
		"""An app attaches its catalog to a number (a practice number too) without a desk edit (Q-24 rest)."""
		from huf.ai.channels.commerce import messages

		self.assertIn("catalog_id", kind_schemas.kind_schema("WhatsAppGateway")["properties"]["spec"]["properties"])
		ref = self._stash()
		self._apply(_manifest(ref))
		self.assertFalse(frappe.db.get_value("Gateway", NAME, "catalog_id"))
		with_catalog = _manifest(ref, catalog_id="cat-practice-1")
		self.assertEqual([c["field"] for c in self._plan(with_catalog)["items"][0]["changes"]], ["catalog_id"])
		self.assertTrue(self._apply(with_catalog)["applied"])
		self.assertEqual(frappe.db.get_value("Gateway", NAME, "catalog_id"), "cat-practice-1")
		payload, errors = messages.build_products_payload("+15550001111", frappe.db.get_value("Gateway", NAME, "catalog_id"), ["SKU-1"])
		self.assertEqual((errors, payload["interactive"]["action"]["catalog_id"]), ([], "cat-practice-1"))
		_none, errors = messages.build_products_payload("+15550001111", "", ["SKU-1"])  # what a number without one gets
		self.assertEqual([e["code"] for e in errors], ["catalog_required"])

	def test_a_new_ref_rotates_the_secrets_and_a_new_host_is_checked(self):
		self._apply(_manifest(self._stash()))
		fresh = self._stash(access_token="rotated-token-value")
		plan = self._plan(_manifest(fresh))
		self.assertEqual(plan["summary"]["update"], 1)
		self.assertTrue(self._apply(_manifest(fresh))["applied"])
		self.assertEqual(self._creds()["access_token"], "rotated-token-value")
		bad = self._plan(_manifest(None, graph_api_url="http://evil.example:9999"))["items"][0]
		self.assertEqual(bad["error"]["code"], "sandbox_host_not_allowed")

	def test_gateway_edit_removes_nothing_the_manifest_does_not_list(self):
		self._apply(_manifest(self._stash()))
		minimal = _manifest(None)
		for key in ("business_hours", "holidays"):
			minimal["spec"].pop(key)
		self.assertTrue(self._apply(minimal)["applied"])
		gw = frappe.get_doc("Gateway", NAME)
		self.assertEqual((len(gw.business_hours), len(gw.holidays)), (1, 1))

	def test_failed_atomic_apply_gives_the_stash_back(self):
		ref = self._stash()
		bad = {"apiVersion": "huf.dev/v1", "kind": "Agent", "metadata": {"name": "cfgwa-agent"}, "spec": {"provider": "No Such Provider"}}
		res = self._apply(_manifest(ref), bad, atomic=True)
		self.assertFalse(res["applied"])
		self.assertFalse(frappe.db.exists("Gateway", NAME))
		self.assertEqual(stash.inspect_stash(ref.removeprefix("stash://"))["state"], "ok")

	def test_prune_removes_the_gateway_and_its_credential(self):
		from huf.api.v1.config.options import PlanOptions

		opts = PlanOptions(bundle="cfgwa/bundle", prune=True)
		first = engine.apply(_parse(_manifest(self._stash())), opts=opts)
		self.assertTrue(first["applied"], first)
		settings = frappe.db.get_value("Gateway", NAME, "integration_settings")
		res = engine.apply([], opts=opts)
		self.assertTrue(res["applied"], res)
		self.assertFalse(frappe.db.exists("Gateway", NAME))
		self.assertFalse(frappe.db.exists("Integration Settings", settings))
		for name in frappe.get_all("Huf Config Revision", filters={"bundle": "cfgwa/bundle"}, pluck="name"):
			frappe.delete_doc("Huf Config Revision", name, force=True, ignore_permissions=True)

	# --- permission -------------------------------------------------------------

	def test_only_integration_managers_may_plan_or_apply(self):
		email = "cfgwa-nobody@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": "Nobody", "send_welcome_email": 0}).insert(ignore_permissions=True)
			self.addCleanup(lambda: (frappe.set_user("Administrator"), frappe.delete_doc("User", email, force=True, ignore_permissions=True)))
		ref = self._stash()
		frappe.set_user(email)
		item = self._plan(_manifest(ref))["items"][0]
		self.assertEqual((item["action"], item["error"]["code"]), ("error", "authorization_failed"))

	def test_a_channel_builder_service_user_can_apply_without_system_manager(self):
		service_users.ensure_service_role()
		out = create_service_user(f"cfgwa-svc-{frappe.generate_hash(length=5)}", service_users.SERVICE_ROLE)
		self.addCleanup(lambda: (frappe.set_user("Administrator"), frappe.db.delete("Huf API Key", {"owner": out["user"]}),
			frappe.db.delete("Huf User Role", {"user": out["user"]}), frappe.delete_doc("User", out["user"], force=True, ignore_permissions=True)))
		frappe.db.commit()
		frappe.set_user(out["user"])
		self.assertNotIn("System Manager", frappe.get_roles())
		plan = self._plan(_manifest(None, graph_api_url=f"http://{HOST}"))
		self.assertEqual(plan["items"][0]["error"]["code"], "secret_ref_required")
		stash_for_user = stash.stash_secret({"access_token": TOKEN, "app_secret": APP_SECRET, "webhook_verify_token": VERIFY}, "svc")["credentials_ref"]
		self._made.append(stash_for_user)
		res = self._apply(_manifest(f"stash://{stash_for_user}"))
		self.assertTrue(res["applied"], res)
		frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists("Gateway", NAME))
		self.assertEqual(self._creds()["access_token"], TOKEN)


class TestSandboxAccountUrl(IntegrationTestCase):
	def test_a_sandbox_credential_gives_its_account_the_allowed_graph_host(self):
		if not bridge.is_available():
			self.skipTest("frappe_whatsapp is not installed on this site")
		prev = frappe.local.conf.get("whatsapp_sandbox_graph_hosts")
		frappe.local.conf["whatsapp_sandbox_graph_hosts"] = [HOST]
		phone_id = "100000000778"
		try:
			creds = {"phone_number_id": phone_id, "business_account_id": "2", "app_id": "3", "access_token": "t", "graph_api_url": f"http://{HOST}"}
			name = credential_sync.upsert_account(creds, {"verified_name": "Cfgwa Sandbox"})
			self.assertEqual(frappe.db.get_value("WhatsApp Account", name, "url"), f"http://{HOST}")
			live = credential_sync.upsert_account({**creds, "graph_api_url": ""}, {"verified_name": "Cfgwa Sandbox"})
			self.assertEqual(frappe.db.get_value("WhatsApp Account", live, "url"), bridge.GRAPH_HOST)
		finally:
			frappe.db.rollback()
			if prev is None:
				frappe.local.conf.pop("whatsapp_sandbox_graph_hosts", None)
			else:
				frappe.local.conf["whatsapp_sandbox_graph_hosts"] = prev
