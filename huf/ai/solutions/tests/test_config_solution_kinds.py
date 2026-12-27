# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``Solution`` and ``RoutingRules`` config kinds: natural key, no duplicate on retry, entry-point sync, go-live issues."""

from __future__ import annotations

import unittest

import frappe
from frappe.tests import IntegrationTestCase

from huf.api.v1.config import engine, kind_schemas, schemas
from huf.api.v1.config.options import PlanOptions
from huf.huf.doctype.flow_definition.test_flow_definition import _valid_definition

GW = "cfgsol-gw"
SOL = "cfgsol-pickup"
FLOW = "cfgsol-flow"


def _parse(*manifests):
	return schemas.parse_request({"manifests": list(manifests)})[0]


def _m(kind, name, **spec):
	return {"apiVersion": "huf.dev/v1", "kind": kind, "metadata": {"name": name}, "spec": spec}


def _flow(name=FLOW):
	return _m("Flow", name, definition=_valid_definition(name))


def _solution(name=SOL, **spec):
	body = {"gateway": GW, "purpose": "bookings", "target": {"type": "Flow", "name": FLOW},
		"entry_points": [{"match_type": "Keyword", "match_values": ["book", "pickup"]}], **spec}
	return _m("Solution", name, **body)


def _rules(*rules, name=GW):
	return _m("RoutingRules", name, rules=list(rules))


class TestShape(unittest.TestCase):
	def test_schemas_and_validation(self):
		sol = kind_schemas.kind_schema("Solution")["properties"]["spec"]["properties"]
		for key in ("gateway", "target", "entry_points", "status", "test_mode", "purpose"):
			self.assertIn(key, sol)
		self.assertIn("rules", kind_schemas.kind_schema("RoutingRules")["properties"]["spec"]["properties"])
		bad = (
			_solution(entry_points=[{"match_type": "Keyword"}]),
			_solution(entry_points=[{"match_type": "Nope"}]),
			_solution(status="Live", test_mode=True),
			_solution(target={"type": "Team", "name": "x"}),
			_m("Solution", "x", purpose="orders"),
		)
		for manifest in bad:
			with self.assertRaises(Exception, msg=str(manifest)):
				engine.validate_manifests(_parse(manifest))
		with self.assertRaises(Exception):
			engine.validate_manifests(_parse(_rules({"rule_type": "keyword", "target_type": "bogus"})))
		engine.validate_manifests(_parse(_solution(), _rules({"rule_type": "fallback", "target_type": "human"})))


class TestSolutionKinds(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._cleanup()
		frappe.get_doc({"doctype": "Gateway", "gateway_name": GW, "provider": "Telegram", "is_enabled": 0, "direct_policy": "Pairing"}).insert(ignore_permissions=True)
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")
		self._cleanup()

	def _cleanup(self):
		frappe.db.rollback()
		for sol in frappe.get_all("Solution", filters={"title": ["like", "cfgsol-%"]}, pluck="name"):
			for b in frappe.get_all("Gateway Binding", filters={"solution": sol}, pluck="name"):
				frappe.delete_doc("Gateway Binding", b, force=True, ignore_permissions=True)
			frappe.delete_doc("Solution", sol, force=True, ignore_permissions=True)
		for b in frappe.get_all("Gateway Binding", filters={"gateway": GW}, pluck="name"):
			frappe.delete_doc("Gateway Binding", b, force=True, ignore_permissions=True)
		for name in frappe.get_all("Flow Definition", filters={"flow_id": ["like", "cfgsol-%"]}, pluck="name"):
			frappe.delete_doc("Flow Definition", name, force=True, ignore_permissions=True)
		if frappe.db.exists("Gateway", GW):
			frappe.delete_doc("Gateway", GW, force=True, ignore_permissions=True)
		for dt, filt in (("Huf Config Resource", {"resource_name": ["like", "cfgsol-%"]}), ("Huf Config Revision", {"bundle": ["like", "cfgsol/%"]})):
			for name in frappe.get_all(dt, filters=filt, pluck="name"):
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _plan(self, *manifests, **opts):
		return engine.plan(_parse(*manifests), PlanOptions(**opts), save=False)

	def _apply(self, *manifests, **opts):
		return engine.apply(_parse(*manifests), opts=PlanOptions(**opts))

	def _solution_doc(self):
		return frappe.get_doc("Solution", frappe.db.get_value("Solution", {"title": SOL}))

	def test_create_is_idempotent_and_never_adds_a_second_solution(self):
		res = self._apply(_flow(), _solution())
		self.assertTrue(res["applied"], res)
		self.assertEqual(frappe.db.count("Solution", {"title": SOL}), 1)
		doc = self._solution_doc()
		self.assertEqual((doc.status, doc.primary_target_type, doc.primary_flow, doc.purpose), ("Paused", "Flow", FLOW, "bookings"))
		bindings = frappe.get_all("Gateway Binding", filters={"solution": doc.name}, fields=["gateway", "match_type", "match_value", "flow"])
		self.assertEqual([(b.gateway, b.match_type, b.match_value, b.flow) for b in bindings], [(GW, "Keyword", "book, pickup", FLOW)])
		again = self._plan(_flow(), _solution())
		self.assertEqual(again["summary"]["noop"], 2, again)
		self.assertTrue(self._apply(_flow(), _solution())["applied"])
		self.assertEqual(frappe.db.count("Solution", {"title": SOL}), 1)

	def test_keyword_order_is_not_a_change_but_an_added_keyword_is_an_entry_update(self):
		self._apply(_flow(), _solution())
		reordered = _solution(entry_points=[{"match_type": "Keyword", "match_values": ["pickup", "book"]}])
		self.assertEqual(self._plan(_flow(), reordered)["summary"]["noop"], 2)
		more = _solution(entry_points=[{"match_type": "Keyword", "match_values": ["book", "pickup"]},
			{"match_type": "Catch-all", "match_values": [], "cap_per_day": 50}])
		item = self._plan(_flow(), more)["items"][1]
		self.assertEqual(item["action"], "update")
		self.assertEqual(item["changes"][0]["entries"], [{"entry": "Catch-all:", "action": "add"}])
		self.assertTrue(self._apply(_flow(), more)["applied"])
		self.assertEqual(frappe.db.count("Gateway Binding", {"solution": self._solution_doc().name}), 2)
		back = self._apply(_flow(), _solution())
		self.assertTrue(back["applied"], back)
		self.assertEqual(frappe.db.count("Gateway Binding", {"solution": self._solution_doc().name}), 1)

	def test_going_live_and_pausing(self):
		self.assertTrue(self._apply(_flow(), _solution(status="Live"))["applied"])
		doc = self._solution_doc()
		self.assertEqual((doc.status, doc.test_mode), ("Live", 0))
		self.assertEqual(self._plan(_flow(), _solution(status="Live"))["summary"]["noop"], 2)
		self.assertTrue(self._apply(_flow(), _solution(status="Paused"))["applied"])
		self.assertEqual(self._solution_doc().status, "Paused")

	def test_go_live_preconditions_are_plan_issues(self):
		manifest = _solution(status="Live", entry_points=[])
		manifest["spec"].pop("target")
		item = self._plan(manifest)["items"][0]
		self.assertEqual(item["action"], "error")
		self.assertEqual({i["code"] for i in item["issues"]}, {"solution.no_target", "solution.no_entry_point"})
		self.assertFalse(frappe.db.exists("Solution", {"title": SOL}))

	def test_retarget_and_prune(self):
		opts = {"bundle": "cfgsol/b", "prune": True}
		self.assertTrue(self._apply(_flow(), _flow("cfgsol-flow2"), _solution(), **opts)["applied"])
		retarget = _solution(target={"type": "Flow", "name": "cfgsol-flow2"})
		self.assertTrue(self._apply(_flow(), _flow("cfgsol-flow2"), retarget, **opts)["applied"])
		doc = self._solution_doc()
		self.assertEqual(doc.primary_flow, "cfgsol-flow2")
		self.assertEqual(frappe.db.get_value("Gateway Binding", {"solution": doc.name}, "flow"), "cfgsol-flow2")
		res = self._apply(_flow(), _flow("cfgsol-flow2"), **opts)
		self.assertTrue(res["applied"], res)
		self.assertFalse(frappe.db.exists("Solution", {"title": SOL}))
		self.assertEqual(frappe.db.count("Gateway Binding", {"gateway": GW}), 0)

	def test_routing_rules_replace_all_by_solution_manifest_name(self):
		rule = {"rule_type": "keyword", "match_value": "invoice", "target_type": "solution", "target": SOL, "priority": 1}
		fallback = {"rule_type": "fallback", "target_type": "human"}
		plan = self._plan(_flow(), _solution(status="Live"), _rules(rule, fallback))
		self.assertTrue(plan["ok"], plan)  # the solution is created in this request, so its target check waits for apply
		res = self._apply(_flow(), _solution(status="Live"), _rules(rule, fallback))
		self.assertTrue(res["applied"], res)
		sol = self._solution_doc().name
		rows = frappe.get_doc("Gateway", GW).routing_rules
		self.assertEqual([(r.rule_type, r.target_type, r.target) for r in rows], [("keyword", "solution", sol), ("fallback", "human", "")])
		self.assertEqual(self._plan(_flow(), _solution(status="Live"), _rules(rule, fallback))["summary"]["noop"], 3)
		one = self._apply(_flow(), _solution(status="Live"), _rules(fallback))
		self.assertTrue(one["applied"], one)
		self.assertEqual(len(frappe.get_doc("Gateway", GW).routing_rules), 1)

	def test_routing_rules_plan_reports_a_rule_to_a_missing_solution(self):
		bad = {"rule_type": "keyword", "match_value": "x", "target_type": "solution", "target": "cfgsol-nothing"}
		item = self._plan(_rules(bad))["items"][0]
		self.assertEqual(item["action"], "error")
		self.assertEqual(item["issues"][0]["path"], "/spec/rules/0")
		missing = {"rule_type": "keyword", "target_type": "human"}
		self.assertEqual(self._plan(_rules(missing))["items"][0]["issues"][0]["code"], "routing_rule.invalid")

	def test_routing_rules_prune_clears_the_rules_but_keeps_the_gateway(self):
		opts = {"bundle": "cfgsol/r", "prune": True}
		fallback = {"rule_type": "fallback", "target_type": "human"}
		self.assertTrue(self._apply(_rules(fallback), **opts)["applied"])
		self.assertEqual(len(frappe.get_doc("Gateway", GW).routing_rules), 1)
		self.assertTrue(self._apply(_flow(), **opts)["applied"])
		self.assertTrue(frappe.db.exists("Gateway", GW))
		self.assertEqual(len(frappe.get_doc("Gateway", GW).routing_rules), 0)
