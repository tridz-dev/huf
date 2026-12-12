# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# See license.txt

"""Bench integration tests for MCP Published Capability (T07-PR10).

  bench --site <site> run-tests --app huf \
    --module huf.huf.doctype.mcp_published_capability.test_mcp_published_capability
"""

import json

import frappe

from huf.testing.factories import ensure_non_decision_ai_model
from frappe.tests import IntegrationTestCase

DT = "MCP Published Capability"


def _agent_name():
	name = frappe.db.get_value("Agent", {}, "name")
	if name:
		return name
	provider = frappe.db.get_value("AI Provider", {}, "name")
	model = ensure_non_decision_ai_model()
	if not (provider and model):
		return None
	doc = frappe.get_doc(
		{
			"doctype": "Agent",
			"agent_name": "t07pr10-agent",
			"provider": provider,
			"model": model,
			"instructions": "x",
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def _flow():
	name = frappe.db.get_value("Flow Definition", {"flow_id": "t07pr10-flow"}, "name")
	if name:
		return name
	definition = {
		"schema_version": "1.0.0",
		"profile": "flow",
		"fingerprint": "0" * 64,
		"entry": "start",
		"nodes": [
			{
				"id": "start",
				"type": "trigger.webhook",
				"config": {"method": "POST", "secret": "test-webhook-secret-0123456789abcdef"},
				"next": "finish",
			},
			{"id": "finish", "type": "output", "config": {"value": {"$from": "start"}}},
		],
		"contract": {
			"input_schema": {
				"type": "object",
				"properties": {"email": {"type": "string"}},
				"required": ["email"],
			},
			"output_schema": {"type": "object"},
			"applies_when": [],
			"permission_envelope": {"read": [], "write": [], "http": "none", "code": "none"},
			"limits": {
				"max_nodes": 20,
				"max_rows": 1000,
				"max_output_bytes": 100000,
				"max_parallel_calls": 1,
				"max_foreach_iterations": 1,
				"max_external_calls": 5,
				"max_writes": 0,
				"max_wall_time_ms": 5000,
				"fail_closed": True,
			},
		},
	}
	if getattr(frappe.flags, "currently_saving", None) is None:
		frappe.flags.currently_saving = []
	doc = frappe.get_doc(
		{
			"doctype": "Flow Definition",
			"flow_id": "t07pr10-flow",
			"flow_name": "t07pr10 flow",
			"definition_json": json.dumps(definition),
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def _make(key="t07pr10-cap", **kw):
	d = {
		"doctype": DT,
		"capability_key": key,
		"title": "T",
		"target_type": "Flow",
		"target_name": kw.pop("target_name", None),
	}
	d.update(kw)
	return frappe.get_doc(d)


class TestMCPPublishedCapability(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.flow = _flow()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.delete(DT, {"capability_key": ("like", "t07pr10-%")})

	def test_flow_publish_derives_schema_and_version(self):
		doc = _make(target_name=self.flow).insert()
		schema = json.loads(doc.input_schema)
		self.assertEqual(schema["required"], ["email"])
		self.assertEqual(doc.target_doctype, "Flow Definition")
		self.assertTrue(doc.schema_version)
		self.assertEqual(doc.name, "t07pr10-cap")

	def test_override_schema_changes_version(self):
		a = _make(target_name=self.flow).insert()
		b = _make(
			"t07pr10-cap2",
			target_name=self.flow,
			input_schema=json.dumps({"type": "object", "properties": {"x": {"type": "string"}}}),
		).insert()
		self.assertNotEqual(a.schema_version, b.schema_version)

	def test_agent_target(self):
		agent = _agent_name()
		if not agent:
			self.skipTest("no agent fixture")
		doc = _make("t07pr10-agent", target_type="Agent", target_name=agent).insert()
		self.assertEqual(json.loads(doc.input_schema)["required"], ["input"])

	def test_missing_target_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			_make(target_name="does-not-exist").insert()

	def test_invalid_schema_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			_make(
				target_name=self.flow,
				input_schema='{"type": "object", "properties": {"a": {"type": "nope"}}}',
			).insert()

	def test_bad_key_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			_make("T07PR10 Bad Key", target_name=self.flow).insert()

	def test_duplicate_key_rejected(self):
		_make(target_name=self.flow).insert()
		with self.assertRaises(frappe.DuplicateEntryError):
			_make(target_name=self.flow).insert()

	def test_role_visibility_requires_roles(self):
		with self.assertRaises(frappe.ValidationError):
			_make(target_name=self.flow, visibility="Role").insert()
		doc = _make(target_name=self.flow, visibility="Role", allowed_roles=[{"role": "Huf User"}]).insert()
		self.assertEqual(len(doc.allowed_roles), 1)

	def test_duplicate_role_and_client_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			_make(
				target_name=self.flow,
				visibility="Role",
				allowed_roles=[{"role": "Huf User"}, {"role": "Huf User"}],
			).insert()
		c = {"client_type": "OAuth Client", "client_ref": "abc"}
		with self.assertRaises(frappe.ValidationError):
			_make(target_name=self.flow, clients=[c, dict(c)]).insert()

	def test_policy_required_when_per_policy(self):
		with self.assertRaises(frappe.ValidationError):
			_make(target_name=self.flow, requires_approval="Per Policy").insert()
		doc = _make(target_name=self.flow, requires_approval="Always", approval_policy="stale").insert()
		self.assertFalse(doc.approval_policy)

	def test_negative_rate_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			_make(target_name=self.flow, max_calls_per_hour=-1).insert()

	def test_non_admin_cannot_publish(self):
		email = "t07pr10-user@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": "t07",
					"roles": [{"role": "Huf User"}],
					"send_welcome_email": 0,
				}
			).insert(ignore_permissions=True)
		frappe.set_user(email)
		with self.assertRaises(frappe.PermissionError):
			_make(target_name=self.flow).insert()
