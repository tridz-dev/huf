"""Tests for the whole-solution manifest, test and deploy plan (T06-PR9). Needs a bench site.

Run with: bench --site <site> run-tests --module huf.ai.flow.builder.tests.test_solution
"""

import json
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.app_seeding import hub_orchestrator as hub
from huf.ai.app_seeding.hub_orchestrator import BUILDER_TOOL_NAMES
from huf.ai.flow.builder import service, solution
from huf.ai.flow.testrun.effects import TOOL_EFFECTS
from huf.ai.tools import _registry

TOOLS = ("get_solution_plan", "test_solution", "deploy_solution_plan")
SEED = Path(frappe.get_app_path("huf")) / "huf" / "agents" / "hub-orchestrator.json"


def _seed_playbook_version() -> int:
	return hub._playbook_block(_seed_instructions())[1]


def _seed_instructions() -> str:
	return json.loads(SEED.read_text(encoding="utf-8"))["instructions"]


class TestPlaybookAndWiring(IntegrationTestCase):
	def test_registered_attached_and_classified(self):
		names = {t["tool_name"] for t in _registry.SOLUTION_MANIFEST_TOOLS}
		self.assertEqual(names, set(TOOLS))
		self.assertTrue(set(TOOLS) <= set(BUILDER_TOOL_NAMES))
		for t in _registry.SOLUTION_MANIFEST_TOOLS:
			self.assertTrue(t["function_path"].startswith("huf.ai.flow.builder.solution."))
			self.assertNotIn("requires_confirmation", t)  # no tool here publishes anything
			self.assertIn(t["tool_name"], TOOL_EFFECTS)
			self.assertIn(t["tool_name"], {x["tool_name"] for x in _registry.ALL_INTEGRATION_TOOLS})
		self.assertEqual(TOOL_EFFECTS["deploy_solution_plan"], "reads")

	def test_seed_has_playbook_and_keeps_publish_carve_out(self):
		text = _seed_instructions()
		block, version = hub._playbook_block(text)
		self.assertEqual(version, _seed_playbook_version())
		for step in ("DISCOVER", "FORK or DRAFT", "PATCH", "VALIDATE", "DRY-RUN", "DIFF AND APPROVAL"):
			self.assertIn(step, block)
		for tool in TOOLS:
			self.assertIn(tool, block)
		self.assertIn("Never claim success", block)
		for needle in ("list_gateways", "ONLY source of valid step types", "no log or data.log step", "confirm=true", "/huf/flows/<flow_id>"):
			self.assertIn(needle, block)
		self.assertIn("PUBLISHING FLOWS (exception to the confirm=true rule below)", text)
		self.assertIn(hub.INSTRUCTIONS_MARKER, text)

	def test_merge_appends_block_without_touching_admin_text(self):
		current = "Custom admin rules. HUB DELEGATE v1\nKeep me."
		merged = hub._merge_playbook(current, _seed_instructions())
		self.assertTrue(merged.startswith(current))
		self.assertEqual(hub._playbook_block(merged)[1], _seed_playbook_version())

	def test_merge_idempotent_and_upgrades_old_block_only(self):
		seeded = _seed_instructions()
		current = hub._merge_playbook("Admin text HUB DELEGATE v1", seeded)
		self.assertIsNone(hub._merge_playbook(current, seeded))
		old = "Admin HUB DELEGATE v1\n[FLOW BUILDER PLAYBOOK v0]\nold\n[/FLOW BUILDER PLAYBOOK v0]\nTail text"
		merged = hub._merge_playbook(old, seeded)
		self.assertTrue(merged.startswith("Admin HUB DELEGATE v1\n"))
		self.assertTrue(merged.endswith("\nTail text"))
		self.assertNotIn("v0]", merged)
		self.assertEqual(hub._playbook_block(merged)[1], _seed_playbook_version())

	def test_merge_upgrades_a_v1_playbook(self):
		seeded = _seed_instructions()
		old = "Admin HUB DELEGATE v1\n[FLOW BUILDER PLAYBOOK v1]\nold\n[/FLOW BUILDER PLAYBOOK v1]\nTail"
		merged = hub._merge_playbook(old, seeded)
		self.assertEqual(hub._playbook_block(merged)[1], _seed_playbook_version())
		self.assertTrue(merged.endswith("\nTail"))

	def test_merge_noop_when_seed_has_no_block(self):
		self.assertIsNone(hub._merge_playbook("a", "no block here"))

	def test_ensure_appends_to_customised_current_instructions(self):
		current = "Custom HUB DELEGATE v1 text"
		with (
			patch("frappe.db.exists", return_value=True),
			patch("frappe.db.get_value", return_value=current),
			patch("frappe.db.set_value") as set_value,
		):
			self.assertTrue(hub.ensure_hub_orchestrator_instructions())
		stored = set_value.call_args[0][3]
		self.assertTrue(stored.startswith(current))
		self.assertIn(f"FLOW BUILDER PLAYBOOK v{_seed_playbook_version()}", stored)

	def test_ensure_leaves_up_to_date_instructions(self):
		with (
			patch("frappe.db.exists", return_value=True),
			patch("frappe.db.get_value", return_value=_seed_instructions()),
			patch("frappe.db.set_value") as set_value,
		):
			self.assertFalse(hub.ensure_hub_orchestrator_instructions())
		set_value.assert_not_called()

	def test_ensure_legacy_instructions_still_fully_refreshed(self):
		with (
			patch("frappe.db.exists", return_value=True),
			patch("frappe.db.get_value", return_value="old prompt without marker"),
			patch("frappe.db.set_value") as set_value,
		):
			self.assertTrue(hub.ensure_hub_orchestrator_instructions())
		self.assertEqual(set_value.call_args[0][3], _seed_instructions())


class TestSolution(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.conv = self._conversation()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _conversation(self, recent=None):
		data = {"_recent_resources": recent} if recent else None
		doc = frappe.get_doc(
			{
				"doctype": "Agent Conversation",
				"title": f"t06-pr9-{frappe.generate_hash(length=6)}",
				"session_id": f"t06-pr9-{frappe.generate_hash(length=10)}",
				"is_active": 1,
				"conversation_data": frappe.as_json(data) if data else None,
			}
		)
		doc.insert(ignore_permissions=True)
		return doc.name

	def _flow(self, valid=True):
		ops = [
			{"op": "add_node", "type": "trigger.schedule", "id": "t1", "config": {"cron": "0 9 * * *"}},
			{"op": "set_trigger", "node_id": "t1"},
			{"op": "remove_node", "node_id": "empty_trigger"},
		]
		if not valid:
			ops = []
		return service.create_flow_draft("T06-PR9 fixture", ops=ops, confirm=True)["flow_id"]

	# -- manifest ------------------------------------------------------------

	def test_empty_manifest(self):
		plan = solution.get_solution_plan(conversation_id=self.conv)
		m = plan["manifest"]
		self.assertIsNone(m["solution"])
		self.assertEqual((m["flows"], m["agents"], m["apps"]), ([], [], []))

	def test_adopt_previews_then_confirm_links_flow(self):
		fid = self._flow()
		before = frappe.db.count("Solution")
		preview = solution.get_solution_plan(conversation_id=self.conv, flow_ids=[fid])
		self.assertFalse(preview["adoption"]["applied"])
		self.assertEqual(frappe.db.count("Solution"), before)
		self.assertFalse(frappe.db.get_value("Flow Definition", fid, "solution"))
		done = solution.get_solution_plan(conversation_id=self.conv, flow_ids=[fid], confirm="true")
		name = done["adoption"]["solution"]
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "solution"), name)
		self.assertEqual(done["manifest"]["solution"], name)
		self.assertEqual([f["flow_id"] for f in done["manifest"]["flows"]], [fid])
		sol = frappe.get_doc("Solution", name)
		self.assertEqual((sol.status, sol.test_mode), ("Paused", 1))  # groups only, routes no traffic

	def test_second_adopt_reuses_solution(self):
		a, b = self._flow(), self._flow()
		first = solution.get_solution_plan(conversation_id=self.conv, flow_ids=[a], confirm=True)
		second = solution.get_solution_plan(conversation_id=self.conv, flow_ids=[b], confirm=True)
		self.assertEqual(first["adoption"]["solution"], second["adoption"]["solution"])
		self.assertEqual(len(second["manifest"]["flows"]), 2)

	def test_adopt_refuses_bad_input(self):
		with self.assertRaises(frappe.DoesNotExistError):
			solution.get_solution_plan(conversation_id=self.conv, flow_ids=["nope"], confirm=True)
		with self.assertRaises(frappe.ValidationError):
			solution.adopt_flows(self.conv, [], True)
		with self.assertRaises(frappe.ValidationError):
			solution.adopt_flows(self.conv, ["x"] * (solution.MAX_MEMBERS + 1), True)

	def test_flow_in_another_solution_refused(self):
		fid = self._flow()
		other = self._conversation()
		solution.get_solution_plan(conversation_id=other, flow_ids=[fid], confirm=True)
		with self.assertRaises(frappe.ValidationError):
			solution.get_solution_plan(conversation_id=self.conv, flow_ids=[fid], confirm=True)

	def test_app_owned_flow_refused(self):
		fid = self._flow()
		with patch.object(frappe.db, "get_value", wraps=frappe.db.get_value):
			doc = frappe.get_doc("Flow Definition", fid)
			doc.owner_app = "x"
			with patch("huf.ai.tools.hub.flow_builder._readable_flow", return_value=doc):
				with self.assertRaises(frappe.ValidationError):
					solution.adopt_flows(self.conv, [fid], True)

	def test_unknown_or_missing_conversation(self):
		for bad in (None, "", "no-such-conversation"):
			with self.assertRaises(frappe.DoesNotExistError):
				solution.get_solution_plan(conversation_id=bad)

	def test_manifest_includes_agents_and_apps_from_recent_resources(self):
		agent = frappe.db.get_value("Agent", {}, "name")
		if not agent:
			self.skipTest("no Agent record on this site")
		conv = self._conversation(
			[{"type": "agent", "name": agent}, {"type": "agent", "name": "ghost agent"}, {"type": "app", "name": "ghost"}]
		)
		m = solution.build_manifest(conv)
		self.assertEqual([a["name"] for a in m["agents"]], [agent])  # unknown names are dropped
		self.assertEqual(m["apps"], [])

	def test_manifest_is_bounded(self):
		with patch.object(solution, "MAX_MEMBERS", 2):
			ids = [self._flow() for _ in range(3)]
			for fid in ids:
				frappe.db.set_value("Flow Definition", fid, "solution", solution._ensure_solution(self.conv))
			m = solution.build_manifest(self.conv)
		self.assertEqual(len(m["flows"]), 2)
		self.assertTrue(m["truncated"])

	# -- permissions ---------------------------------------------------------

	def _user(self, email, roles):
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{"doctype": "User", "email": email, "first_name": "T06", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		user = frappe.get_doc("User", email)
		user.roles = []
		for role in roles:
			user.append("roles", {"role": role})
		user.save(ignore_permissions=True)
		return email

	def test_tools_need_builder_role(self):
		email = self._user("t06pr9-plain@example.com", [])
		frappe.set_user(email)
		for fn in (solution.get_solution_plan, solution.test_solution, solution.deploy_solution_plan):
			with self.assertRaises(frappe.PermissionError):
				fn(conversation_id=self.conv)

	def test_kill_switch_blocks_all(self):
		with patch.dict(frappe.conf, {"huf_hub_flow_builder_enabled": 0}):
			for fn in (solution.get_solution_plan, solution.test_solution, solution.deploy_solution_plan):
				with self.assertRaises(frappe.PermissionError):
					fn(conversation_id=self.conv)

	def test_other_users_conversation_not_readable(self):
		email = self._user("t06pr9-mgr@example.com", ["System Manager"])
		frappe.set_user(email)
		with patch("frappe.has_permission", side_effect=lambda dt, *a, **k: dt != "Agent Conversation"):
			with self.assertRaises(frappe.DoesNotExistError):
				solution.get_solution_plan(conversation_id=self.conv)

	def test_creating_solution_needs_create_permission(self):
		fid = self._flow()
		real = frappe.has_permission
		with patch(
			"frappe.has_permission", side_effect=lambda dt, *a, **k: False if dt == "Solution" else real(dt, *a, **k)
		):
			with self.assertRaises(frappe.PermissionError):
				solution.get_solution_plan(conversation_id=self.conv, flow_ids=[fid], confirm=True)
		self.assertFalse(frappe.db.get_value("Flow Definition", fid, "solution"))

	# -- test_solution -------------------------------------------------------

	def test_test_solution_empty(self):
		res = solution.test_solution(conversation_id=self.conv)
		self.assertTrue(res["empty"])
		self.assertFalse(res["ok"])

	def test_test_solution_reports_invalid_flow_and_skips_dry_run(self):
		fid = self._flow(valid=False)
		solution.get_solution_plan(conversation_id=self.conv, flow_ids=[fid], confirm=True)
		res = solution.test_solution(conversation_id=self.conv)
		checks = {(c["check"]): c for c in res["checks"] if c["name"] == fid}
		self.assertFalse(checks["validate"]["ok"])
		self.assertTrue(checks["dry_run"]["skipped"])
		self.assertFalse(res["ok"])
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "status"), "Draft")

	def test_test_solution_runs_only_in_test_mode(self):
		fid = self._flow()
		solution.get_solution_plan(conversation_id=self.conv, flow_ids=[fid], confirm=True)
		seen = {}

		def fake_dry_run(doc, graph, payload, wait=True):
			seen["flow"] = doc.name
			return {"ok": True, "status": "Success", "run_mode": "test", "flow_run_id": "FR-1", "waiting_for": None}

		with (
			patch("huf.ai.flow.builder.testing.dry_run", side_effect=fake_dry_run),
			patch("huf.ai.tools.hub.flow_builder.build_validation_report", return_value={"ok": True}),
		):
			res = solution.test_solution(conversation_id=self.conv)
		rows = {c["check"]: c for c in res["checks"] if c["name"] == fid}
		self.assertTrue(rows["validate"]["ok"])
		self.assertTrue(rows["dry_run"]["ok"])
		self.assertEqual(rows["dry_run"]["run_mode"], "test")
		self.assertEqual(seen["flow"], fid)
		self.assertTrue(res["ok"])

	def test_dry_run_limit_and_failure_modes(self):
		fid = self._flow()
		with patch("huf.ai.tools.hub.flow_builder.build_validation_report", return_value={"ok": True}):
			rows = solution._test_flow(fid, 0)
			self.assertTrue(rows[1]["skipped"])
			with patch("huf.ai.flow.builder.testing.dry_run", side_effect=frappe.ValidationError("rate limited")):
				rows = solution._test_flow(fid, 1)
			self.assertFalse(rows[1]["ok"])
			paused = {"ok": False, "status": "Waiting", "waiting_for": {"type": "approval"}}
			with patch("huf.ai.flow.builder.testing.dry_run", return_value=paused):
				rows = solution._test_flow(fid, 1)
			self.assertTrue(rows[1]["ok"])  # paused for approval is reported, never approved or failed

	def test_agent_and_app_checks(self):
		agent = {"name": "A", "tools": ["gone-tool"], "disabled": True, "tables": []}

		class Doc:
			name, provider, model, instructions = "A", None, None, ""

		with patch("frappe.get_doc", return_value=Doc()):
			rows = solution._test_agent(agent)
		self.assertEqual([r["ok"] for r in rows], [False, False])
		self.assertIn("gone-tool", rows[1]["detail"])
		app = {"app_id": "X"}
		row = frappe._dict(agent="A", capabilities=json.dumps({"file_upload": True}))
		with (
			patch("frappe.db.get_value", return_value=row),
			patch("frappe.db.exists", return_value=True),
			patch("frappe.get_doc", return_value=frappe._dict(allow_file_upload=0)),
		):
			bad = solution._test_app(app)
		self.assertFalse(bad[0]["ok"])
		self.assertIn("file_upload", bad[0]["detail"])
		with (
			patch("frappe.db.get_value", return_value=frappe._dict(agent="A", capabilities="{nope")),
			patch("frappe.db.exists", return_value=True),
		):
			self.assertFalse(solution._test_app(app)[0]["ok"])

	# -- deploy plan ---------------------------------------------------------

	def test_deploy_plan_is_ordered_gated_and_executes_nothing(self):
		fid = self._flow()
		solution.get_solution_plan(conversation_id=self.conv, flow_ids=[fid], confirm=True)
		manifest = {
			"solution": "S", "agents": [{"name": "A1", "disabled": True, "tools": [], "tables": []}],
			"flows": [{"flow_id": fid, "name": "f", "status": "Draft", "owner_app": None},
				{"flow_id": "live", "name": "l", "status": "Active", "owner_app": None}],
			"apps": [{"app_id": "app1", "agent": "A1", "enabled": False}, {"app_id": "app2", "agent": "A1", "enabled": True}],
		}
		with patch.object(solution, "build_manifest", return_value=manifest):
			plan = solution.deploy_solution_plan(conversation_id=self.conv)
		self.assertTrue(plan["executes_nothing"])
		self.assertEqual([s["kind"] for s in plan["steps"]], ["agent", "flow", "app"])
		self.assertEqual([s["order"] for s in plan["steps"]], [1, 2, 3])
		agent_step, flow_step, app_step = plan["steps"]
		self.assertEqual((agent_step["tool"], agent_step["gate"]), ("publish_agent", "confirm"))
		self.assertEqual((flow_step["tool"], flow_step["gate"]), ("publish_flow_draft", "parked_approval"))
		self.assertEqual(len(flow_step["args"]["fingerprint"]), 64)
		self.assertEqual((app_step["tool"], app_step["app_id"] if "app_id" in app_step else app_step["name"]), ("install_app", "app1"))
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "status"), "Draft")

	def test_deploy_plan_flags_unpublishable_flow(self):
		fid = self._flow(valid=False)
		solution.get_solution_plan(conversation_id=self.conv, flow_ids=[fid], confirm=True)
		plan = solution.deploy_solution_plan(conversation_id=self.conv)
		step = plan["steps"][0]
		self.assertFalse(step["ready"])
		self.assertIn("validate_flow_draft", step["reason"])

	def test_no_publish_path_in_module(self):
		src = Path(solution.__file__).read_text()
		for forbidden in ("publish_approved", "_set_flow_status", "record_publication", "install_app(", "publish_agent("):
			self.assertNotIn(forbidden, src)

	# -- scripted end to end (no LLM) ---------------------------------------

	def test_scripted_solution_flow_has_no_side_effects_until_approval(self):
		fid = self._flow()
		plan = solution.get_solution_plan(conversation_id=self.conv, flow_ids=[fid], confirm=True)
		self.assertEqual(plan["manifest"]["flows"][0]["status"], "Draft")
		res = solution.test_solution(conversation_id=self.conv)
		self.assertTrue([c for c in res["checks"] if c["name"] == fid])
		deploy = solution.deploy_solution_plan(conversation_id=self.conv)
		self.assertEqual(deploy["steps"][0]["gate"], "parked_approval")
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "status"), "Draft")
		self.assertEqual(frappe.db.count("Flow Version", {"flow": fid}), 0)
