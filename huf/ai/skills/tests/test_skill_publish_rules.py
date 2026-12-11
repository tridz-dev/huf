# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Who may set ``publish_over_mcp``: MCP origin, conversions, names, metadata and the client list."""

import json
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.skills.mcp_skills.diff import sha256_normalized
from huf.ai.skills.publishing import validate
from huf.huf.doctype.skill.skill import skill_file_path_error

SERVER = "l4a-rules-server"
PREFIX = "l4a-rules"
REMOTE_TEXT = "Remote instructions from the server."


def _make(name, **fields):
	values = {
		"doctype": "Skill",
		"skill_name": f"{PREFIX}-{name}",
		"title": name,
		"description": f"Skill {name}",
		"instructions": "Local text.",
		**fields,
	}
	doc = frappe.get_doc(values)
	doc.insert(ignore_permissions=True)
	return doc


class RulesCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._cleanup()

	def tearDown(self):
		frappe.set_user("Administrator")
		self._cleanup()

	def _cleanup(self):
		for name in frappe.get_all("Skill", filters={"skill_name": ["like", f"{PREFIX}%"]}, pluck="name"):
			frappe.delete_doc("Skill", name, force=True, ignore_permissions=True)
		if frappe.db.exists("MCP Server", SERVER):
			frappe.delete_doc("MCP Server", SERVER, force=True, ignore_permissions=True)

	def _mcp_skill(self, name="mcp"):
		if not frappe.db.exists("MCP Server", SERVER):
			frappe.get_doc(
				{
					"doctype": "MCP Server",
					"server_name": SERVER,
					"enabled": 1,
					"transport_type": "http",
					"server_url": "http://127.0.0.1:9/mcp",
					"auth_type": "none",
				}
			).insert(ignore_permissions=True)
		return _make(
			name,
			source_type="MCP",
			source_mcp_server=SERVER,
			status="Draft",
			instructions=REMOTE_TEXT,
			skill_files=[{"file_path": "references/a.md", "content": "# A\n"}],
		)

	def _convert(self, doc, **extra):
		doc.source_type = "Local"
		doc.source_mcp_server = ""
		doc.set("skill_files", [])
		for key, value in extra.items():
			doc.set(key, value)


class TestPublishNames(RulesCase):
	def test_a_valid_local_skill_can_be_published(self):
		doc = _make("ok", publish_over_mcp=1)
		self.assertEqual(frappe.db.get_value("Skill", doc.name, "publish_over_mcp"), 1)

	def test_underscores_are_published_as_hyphens(self):
		doc = _make("snake", publish_over_mcp=1, skill_name=f"{PREFIX}_snake")
		self.assertEqual(validate.publish_blockers(doc), [])

	def test_invalid_names_are_refused(self):
		for bad in ("Upper", "-lead", "trail-", "dou--ble", "has space", "x" * 65, "dot.name"):
			with self.subTest(name=bad):
				doc = frappe._dict({"skill_name": bad, "description": "d", "source_type": "Local"})
				self.assertTrue(validate.publish_blockers(doc, check_unique=False), bad)

	def test_a_name_used_by_another_published_skill_is_refused(self):
		_make("dup-a", publish_over_mcp=1, skill_name=f"{PREFIX}_dup")
		with self.assertRaises(frappe.ValidationError):
			_make("dup-b", publish_over_mcp=1, skill_name=f"{PREFIX}-dup")

	def test_an_unpublished_skill_does_not_hold_a_name(self):
		_make("held", skill_name=f"{PREFIX}_held")
		doc = _make("held2", publish_over_mcp=1, skill_name=f"{PREFIX}-held")
		self.assertTrue(doc.publish_over_mcp)

	def test_description_is_required_and_bounded(self):
		with self.assertRaises(frappe.ValidationError):
			_make("nodesc", publish_over_mcp=1, description="   ")
		with self.assertRaises(frappe.ValidationError):
			_make("longdesc", publish_over_mcp=1, description="d" * 1025)

	def test_compatibility_is_bounded_to_500(self):
		_make("compat-ok", publish_over_mcp=1, compatibility="c" * 500)
		with self.assertRaises(frappe.ValidationError):
			_make("compat-bad", publish_over_mcp=1, compatibility="c" * 501)

	def test_checks_only_apply_when_publishing(self):
		doc = _make("lenient", description="", skill_name=f"{PREFIX}_Odd Name")
		self.assertFalse(doc.publish_over_mcp)


class TestPublishMetadata(RulesCase):
	def _publish_with(self, metadata):
		return _make("meta", publish_over_mcp=1, skill_metadata=metadata)

	def test_string_maps_are_accepted(self):
		self._publish_with(json.dumps({"team": "platform", "tier": "1"}))

	def test_bad_metadata_is_refused(self):
		for bad in (
			"not json",
			json.dumps(["a"]),
			json.dumps({"n": 1}),
			json.dumps({"n": None}),
			json.dumps({"io.modelcontextprotocol/anything": "x"}),
			json.dumps({"title": "spoof"}),
			json.dumps({"author": "spoof"}),
		):
			with self.subTest(metadata=bad), self.assertRaises(frappe.ValidationError):
				_make("meta-bad", publish_over_mcp=1, skill_metadata=bad)
			self._cleanup()


class TestMcpOriginAndConversion(RulesCase):
	def test_an_mcp_skill_cannot_be_published(self):
		doc = self._mcp_skill()
		doc.publish_over_mcp = 1
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)

	def test_b5_one_save_cannot_convert_and_publish(self):
		doc = self._mcp_skill()
		self._convert(doc, publish_over_mcp=1)
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)
		stored = frappe.get_doc("Skill", doc.name)
		self.assertEqual(stored.source_type, "MCP")
		self.assertFalse(stored.publish_over_mcp)

	def test_b5_one_save_cannot_convert_publish_confirm_and_keep_the_text(self):
		doc = self._mcp_skill()
		self._convert(doc, publish_over_mcp=1, confirm_publish_converted=1, converted_from_mcp=1)
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)

	def test_conversion_records_the_flag_and_the_remote_text_digest(self):
		doc = self._mcp_skill()
		self._convert(doc)
		doc.save(ignore_permissions=True)
		doc.reload()
		self.assertEqual(doc.source_type, "Local")
		self.assertTrue(doc.converted_from_mcp)
		self.assertEqual(doc.converted_instructions_digest, sha256_normalized(REMOTE_TEXT))

	def test_a_converted_skill_needs_a_confirmation_and_new_instructions(self):
		doc = self._mcp_skill()
		self._convert(doc)
		doc.save(ignore_permissions=True)

		doc.reload()
		doc.publish_over_mcp = 1
		with self.assertRaises(frappe.ValidationError):  # no confirmation
			doc.save(ignore_permissions=True)

		doc.reload()
		doc.publish_over_mcp = 1
		doc.confirm_publish_converted = 1
		with self.assertRaises(frappe.ValidationError):  # still the remote text
			doc.save(ignore_permissions=True)

		doc.reload()
		doc.publish_over_mcp = 1
		doc.confirm_publish_converted = 1
		doc.instructions = "Rewritten locally."
		doc.save(ignore_permissions=True)
		self.assertTrue(frappe.db.get_value("Skill", doc.name, "publish_over_mcp"))

	def test_clients_cannot_forge_or_clear_the_conversion_flag(self):
		forged = _make("forged", converted_from_mcp=1, converted_instructions_digest="sha256:x")
		forged.reload()
		self.assertFalse(forged.converted_from_mcp)
		self.assertFalse(forged.converted_instructions_digest)

		doc = self._mcp_skill("clear")
		self._convert(doc)
		doc.save(ignore_permissions=True)
		doc.reload()
		doc.converted_from_mcp = 0
		doc.converted_instructions_digest = ""
		doc.save(ignore_permissions=True)
		doc.reload()
		self.assertTrue(doc.converted_from_mcp)
		self.assertEqual(doc.converted_instructions_digest, sha256_normalized(REMOTE_TEXT))

	def test_only_a_system_manager_changes_the_confirmation(self):
		doc = self._mcp_skill()
		self._convert(doc)
		doc.save(ignore_permissions=True)
		doc.reload()
		doc.confirm_publish_converted = 1
		with (
			mock.patch("frappe.get_roles", return_value=["Desk User"]),
			self.assertRaises(frappe.PermissionError),
		):
			doc.save(ignore_permissions=True)

	def test_a_skill_converted_before_the_flag_existed_is_treated_as_converted(self):
		doc = _make("legacy", local_baseline="sha256:" + "0" * 64)
		doc.publish_over_mcp = 1
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)

	def test_changing_the_source_type_of_a_published_skill_is_refused(self):
		doc = _make("retype", publish_over_mcp=1)
		doc.source_type = "Git"
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)


class TestClientAllowlistAndPaths(RulesCase):
	def test_published_clients_is_a_table_of_capability_clients(self):
		field = frappe.get_meta("Skill").get_field("published_clients")
		self.assertEqual((field.fieldtype, field.options), ("Table", "MCP Capability Client"))

	def test_clients_persist_and_default_to_none(self):
		doc = _make("clients", publish_over_mcp=1)
		self.assertEqual(doc.get("published_clients"), [])
		doc.append("published_clients", {"client_type": "Huf API Key", "client_ref": "key-1"})
		doc.save(ignore_permissions=True)
		doc.reload()
		self.assertEqual(
			[(row.client_type, row.client_ref) for row in doc.published_clients], [("Huf API Key", "key-1")]
		)

	def test_hidden_path_segments_are_refused(self):
		for path in (".env", "a/.hidden", ".git/config", "ok/.x/y.md"):
			with self.subTest(path=path):
				self.assertTrue(skill_file_path_error(path))
		self.assertIsNone(skill_file_path_error("references/guide.md"))
		self.assertIsNone(skill_file_path_error("a.b/c.d.md"))

	def test_a_hidden_supporting_file_cannot_be_saved(self):
		with self.assertRaises(frappe.ValidationError):
			_make("hidden", skill_files=[{"file_path": "refs/.secret", "content": "x"}])

	def test_files_incomplete_blocks_publishing_and_cannot_be_cleared_by_hand(self):
		doc = frappe._dict(
			{"skill_name": "partial", "description": "d", "source_type": "Local", "files_incomplete": 1}
		)
		self.assertTrue(validate.publish_blockers(doc, check_unique=False))
		saved = _make("flag", files_incomplete=1)
		saved.reload()
		self.assertFalse(saved.files_incomplete)
