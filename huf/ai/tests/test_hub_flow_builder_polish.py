"""Hub flow builder polish: problems with fixes in the save call, webhook secret steps, copy line first, cards for copies.

Run with: bench --site <site> run-tests --app huf --module huf.ai.tests.test_hub_flow_builder_polish
"""

import json
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.app_seeding import hub_orchestrator as hub
from huf.ai.flow.builder import discovery, service, trigger_catalog
from huf.ai.flow.builder.helpers import problems
from huf.ai.tools.hub import flow_builder, flow_guidance

WEBHOOK_OPS = [
	{"op": "add_node", "type": "state.set", "id": "keep", "config": {"key": "last", "value": {"$from": "input"}}},
	{"op": "add_node", "type": "output", "id": "end", "config": {}},
	{"op": "connect", "from": "keep", "to": "end"},
]
WEBHOOK = {"kind": "webhook", "config": {"method": "POST"}}


def _seeded() -> str:
	seed = Path(frappe.get_app_path("huf")) / "huf" / "agents" / "hub-orchestrator.json"
	return json.loads(seed.read_text(encoding="utf-8"))["instructions"]


class TestPolishPure(IntegrationTestCase):
	def test_output_value_fix_names_the_payload_reference(self):
		fix = problems.fix_for("SCHEMA", "output", "config.value")
		self.assertIn('{"$from": "input"}', fix)
		self.assertIn("End", fix)

	def test_webhook_secret_fix_and_message_have_concrete_steps(self):
		for text in (problems.fix_for("BLANK", "trigger.webhook", "config.secret"), flow_guidance.WEBHOOK_SECRET_MESSAGE):
			for step in ("canvas", "select the webhook trigger step", "Secret", "save"):
				self.assertIn(step, text)

	def test_every_problem_gets_a_one_line_fix(self):
		self.assertTrue(problems.fix_for("UNSET_TRIGGER", "trigger.unset", "type"))
		self.assertTrue(problems.fix_for("X", "agent.run", "config.prompt").startswith("Set prompt"))
		self.assertTrue(problems.fix_for("X", None, None))

	def test_webhook_trigger_notes_carry_the_verified_syntax(self):
		notes = trigger_catalog.TRIGGER_KINDS["webhook"]["notes"]
		self.assertIn('{"$from": "input"}', notes)
		self.assertIn("{{trigger.body}}", notes)  # named only as the form that does not work
		self.assertIn("no trigger root", notes)

	def test_playbook_is_new_and_carries_the_rules(self):
		text = _seeded()
		block, version = hub._playbook_block(text)
		self.assertGreaterEqual(version, 5)
		for needle in ("FIRST line", "Original still runs", "has no step for", "validation_problems", "never leave a required field empty"):
			self.assertIn(needle.lower(), block.lower())

	def test_message_first_puts_user_message_first(self):
		out = flow_guidance.message_first({"ok": True, "flow_id": "F", "user_message": "Original still runs: x."})
		self.assertEqual(next(iter(out)), "user_message")
		self.assertTrue(out["user_message"].startswith("Original still runs"))

	def test_original_message_starts_with_the_original_line(self):
		msg = flow_guidance.original_message("F1", "Daily", "every day at 9:00 AM")
		self.assertTrue(msg.startswith("Original still runs: every day at 9:00 AM."))

	def test_step_types_note_and_examples(self):
		from huf.ai.flow.builder import node_hints

		self.assertIn("log", node_hints.STEP_TYPES_NOTE)
		self.assertEqual(node_hints.EXAMPLES["output"], {"value": {"$from": "input"}})


class TestPolishOnSite(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._made = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in self._made:
			frappe.db.delete("Flow Version", {"flow": name})
			if frappe.db.exists("Flow Definition", name):
				frappe.delete_doc("Flow Definition", name, force=True, ignore_permissions=True)
		frappe.db.rollback()

	def test_output_row_is_marked_required_with_an_example(self):
		row = next(i for i in discovery.list_node_types(query="output")["items"] if i["type"] == "output")
		self.assertIn("value", row["required_config"])
		self.assertEqual(row["example_config"], {"value": {"$from": "input"}})

	def test_create_returns_problems_with_fixes_in_the_same_call(self):
		res = service.create_flow_draft("Polish hook", ops=WEBHOOK_OPS, trigger=WEBHOOK, confirm=True)
		self._made.append(res["flow_id"])
		self.assertTrue(res["ok"], res)
		self.assertFalse(res["publishable"])
		by_node = {p["node_id"]: p for p in res["validation_problems"]}
		self.assertIn("end", by_node)
		self.assertIn('{"$from": "input"}', by_node["end"]["fix"])
		secret = next(p for p in res["validation_problems"] if p["field"].endswith("secret"))
		self.assertIn("canvas", secret["fix"])
		self.assertIn("select the webhook trigger step", res["user_message"])

	def test_preview_returns_problems_too_and_clean_draft_is_publishable(self):
		res = service.create_flow_draft("Polish sched", ops=[{"op": "add_node", "type": "output", "id": "end", "config": {"value": {"$from": "input"}}}], trigger={"kind": "schedule", "config": {"cron": "0 9 * * *"}})
		self.assertFalse(res["saved"])
		self.assertTrue(res["publishable"], res)
		self.assertEqual(res["validation_problems"], [])

	def test_fork_puts_original_line_first_and_carries_a_card(self):
		made = service.create_flow_draft("Polish fork src", ops=[{"op": "add_node", "type": "output", "id": "end", "config": {"value": "x"}}], trigger={"kind": "schedule", "config": {"cron": "0 9 * * *"}}, confirm=True)
		self._made.append(made["flow_id"])
		frappe.db.set_value("Flow Definition", made["flow_id"], "status", "Active")
		res = flow_builder.fork_flow_to_draft(flow_id=made["flow_id"])
		self._made.append(res["flow_id"])
		self.assertEqual(next(iter(res)), "user_message")
		self.assertTrue(res["user_message"].startswith("Original still runs:"))
		self.assertEqual(res["render"]["kind"], "flow_draft")
		self.assertTrue(res["render"]["data"]["is_draft_copy"])
		upd = flow_builder.update_flow_draft(flow_id=res["flow_id"], ops=[{"op": "update_node_config", "node_id": "end", "config": {"value": "y"}}], confirm=True)
		self.assertTrue(upd["user_message"].startswith("Original still runs:"))
		self.assertEqual(upd["render"]["kind"], "flow_draft")
		prev = flow_builder.preview_flow_publish(flow_id=res["flow_id"])
		self.assertTrue(prev["user_message"].startswith("Original still runs:"))
		self.assertIn("Original still runs", prev["render"]["data"]["user_message"])
		self.assertIn("validation", prev["render"]["data"])
