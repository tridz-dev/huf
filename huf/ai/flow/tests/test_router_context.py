# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""The AI router sends the model only what it needs (Q-33) and keeps non-ASCII text readable (Q-34)."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from huf.ai.flow import engine as flow_engine
from huf.ai.flow.support import router_text
from huf.ai.graph.executor import GraphContext

OPTIONS = [{"label": "طلب", "node_id": "order"}, {"label": "مساعدة", "node_id": "help"}]
DATA = {
	"text": "أريد تتبع طلبي", "message": "أريد تتبع طلبي", "sender_id": "971500000123", "display_name": "Layla Hassan",
	"earlier_answer": "my address is Building 4",
}


class _Run:
	name = "run-1"
	flow_id = "f"
	context_json = "{}"


def _prompt_for(config, data=DATA):
	seen = {}
	ctx = GraphContext(dict(data))
	ctx.node_outputs["n1"] = {"answer": "private step output"}
	cfg = {"prompt": "Route this", "options": OPTIONS, "default": "help", **config}
	with (
		patch("huf.ai.run_budget.assert_ai_enabled"),
		patch.object(flow_engine, "_context_of", return_value=ctx),
		patch.object(flow_engine, "resolve_router_model", return_value=("OpenAI", "m")),
		patch.object(flow_engine, "_router_completion", side_effect=lambda p, prov, mod: seen.setdefault("p", p) and "طلب"),
	):
		out = flow_engine._exec_router_llm(_Run(), {"id": "r"}, cfg, {})
	return seen["p"], out


class TestRouterContext(unittest.TestCase):
	def test_message_mode_sends_only_the_message_text(self):
		prompt, out = _prompt_for({"context": "message"})
		self.assertIn("أريد تتبع طلبي", prompt)
		for private in ("971500000123", "Layla", "Building 4", "private step output", "sender_id"):
			self.assertNotIn(private, prompt)
		self.assertEqual(out["next_node_id"], "order")

	def test_message_mode_without_a_message_sends_an_empty_context(self):
		self.assertEqual(router_text.router_context("message", {"amount": 5, "sender_id": "1"}), {})

	def test_an_absent_or_full_context_keeps_the_old_behaviour(self):
		for cfg in ({}, {"context": "full"}, {"context": "something-else"}):
			prompt, _ = _prompt_for(cfg)
			self.assertIn("971500000123", prompt)
			self.assertIn("private step output", prompt)

	def test_the_instruction_can_share_a_field_on_purpose(self):
		prompt, _ = _prompt_for({"context": "message", "prompt": "Customer is {input.display_name}"})
		self.assertIn("Customer is Layla Hassan", prompt)
		self.assertNotIn("971500000123", prompt)

	def test_arabic_reaches_the_model_as_arabic_not_escapes(self):
		for cfg in ({"context": "message"}, {}):
			prompt, _ = _prompt_for(cfg)
			self.assertIn("أريد تتبع طلبي", prompt)
			self.assertNotIn("\\u", prompt)
		self.assertIn("- طلب", prompt)

	def test_the_prompt_is_still_capped_and_valid_json(self):
		prompt = router_text.build_router_llm_prompt("p", OPTIONS, {"text": "ع" * 6000})
		body = prompt.split("## Workflow input\n", 1)[1]
		self.assertEqual(len(body), 4000)
		self.assertTrue(json.loads(router_text.build_router_llm_prompt("p", OPTIONS, {"a": "عربي"}).split("## Workflow input\n", 1)[1]))

	def test_a_new_flow_gets_message_context_on_routers_that_name_none(self):
		defn = {"nodes": [
			{"id": "r1", "type": "router.llm", "config": {"prompt": "p"}},
			{"id": "r2", "type": "router.llm", "config": {"prompt": "p", "context": "full"}},
			{"id": "c", "type": "condition", "config": {}},
		]}
		out = router_text.default_router_context(defn)
		self.assertEqual([n["config"].get("context") for n in out["nodes"]], ["message", "full", None])
		self.assertEqual(router_text.default_router_context({"nodes": {"r": {"type": "router.llm"}}})["nodes"]["r"]["config"]["context"], "message")
		self.assertEqual(router_text.default_router_context({}), {})


class TestSaveDefaults(unittest.TestCase):
	def test_a_new_flow_is_saved_with_message_context_and_an_existing_one_is_left_alone(self):
		import frappe

		from huf.ai.flow.api import save_flow_definition

		frappe.set_user("Administrator")
		flow_id = f"_test-router-ctx-{frappe.generate_hash(length=6)}"
		from huf.huf.doctype.flow_definition.test_flow_definition import _valid_definition

		defn = _valid_definition(flow_id)
		defn["nodes"][0]["next"] = "r"
		defn["nodes"].insert(1, {"id": "r", "type": "router.llm", "config": {"prompt": "p", "options": [{"label": "a", "node_id": "finish"}], "default": "finish"}})
		try:
			save_flow_definition(flow_id, json.dumps(defn))
			stored = json.loads(frappe.db.get_value("Flow Definition", flow_id, "definition_json"))
			self.assertEqual(next(n for n in stored["nodes"] if n["id"] == "r")["config"]["context"], "message")
			legacy = json.loads(json.dumps(defn))
			save_flow_definition(flow_id, json.dumps(legacy))  # a later save never adds it by itself
			stored = json.loads(frappe.db.get_value("Flow Definition", flow_id, "definition_json"))
			self.assertEqual(next(n for n in stored["nodes"] if n["id"] == "r")["config"].get("context"), None)
		finally:
			frappe.db.rollback()
			if frappe.db.exists("Flow Definition", flow_id):
				frappe.delete_doc("Flow Definition", flow_id, force=True, ignore_permissions=True)
			frappe.db.commit()
