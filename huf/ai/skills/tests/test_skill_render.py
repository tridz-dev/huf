# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""SKILL.md rendering and parsing: round trip, spec validity and no leakage of internal fields."""

import json

import frappe
import yaml
from frappe.tests import IntegrationTestCase

from huf.ai.skills.publishing import api
from huf.ai.skills.publishing.frontmatter import published_name, validate_frontmatter
from huf.ai.skills.publishing.render import (
	FRONTMATTER_KEYS,
	frontmatter_of,
	parse_skill_md,
	render_skill_md,
)

PREVIEW_SKILL = "l4a-render-preview"
LIMITED_USER = "l4a-render-limited@example.com"

CASES = [
	{
		"skill_name": "plain-skill",
		"title": "Plain Skill",
		"description": "Does one thing.",
		"instructions": "# Plain\n\nSteps.\n",
	},
	{
		"skill_name": "snake_case_skill",
		"title": 'Snake: case & "quotes"',
		"skill_category": "Developer Tools",
		"description": "Line one\nline two: with a colon, a # sign and 'quotes'",
		"version": "1.0",
		"author": "Ünï Çödé ✓",
		"license": "Apache-2.0",
		"compatibility": "Needs network access",
		"allowed_tools": "Bash(git:*) Read",
		"skill_metadata": {"team": "platform", "yes": "no", "n": "123", "empty": ""},
		"instructions": "\r\nCRLF line\r\n﻿BOM inside\n---\nnot a delimiter\n",
	},
	{
		"skill_name": "yaml-hazards",
		"title": "null",
		"description": "true",
		"version": "2026-12-11",
		"author": "~",
		"instructions": "",
	},
]


def _doc(case):
	data = {**case}
	if "skill_metadata" in data:
		data["skill_metadata"] = json.dumps(data["skill_metadata"])
	return frappe._dict({"doctype": "Skill", **data})


def _expected(case):
	fields = {
		"skill_name": published_name(case["skill_name"]),
		"title": case.get("title", ""),
		"skill_category": case.get("skill_category", ""),
		"description": case.get("description", ""),
		"version": case.get("version", ""),
		"author": case.get("author", ""),
		"license": case.get("license", ""),
		"compatibility": case.get("compatibility", ""),
		"allowed_tools": case.get("allowed_tools", ""),
		"skill_metadata": case.get("skill_metadata", {}),
		"instructions": case.get("instructions", ""),
	}
	return fields


class TestSkillRender(IntegrationTestCase):
	def test_round_trip_equals_the_fields(self):
		for case in CASES:
			with self.subTest(skill=case["skill_name"]):
				text, _frontmatter = render_skill_md(_doc(case))
				self.assertEqual(parse_skill_md(text), _expected(case))

	def test_frontmatter_dict_is_what_yaml_loads_from_the_text(self):
		for case in CASES:
			with self.subTest(skill=case["skill_name"]):
				text, frontmatter = render_skill_md(_doc(case))
				block = text.split("---\n", 2)[1]
				self.assertEqual(yaml.safe_load(block), frontmatter)

	def test_unicode_line_separators_survive_the_round_trip(self):
		# U+0085, U+2028 and U+2029 are YAML line breaks: a plain or single-quoted scalar folds them.
		case = {
			"skill_name": "nel-skill",
			"title": "T\x85 two",
			"description": "a\x85  b",
			"license": "l\u2029m",
			"compatibility": "c\u2028 d",
			"skill_metadata": {"k\x85": "v\x85\x85"},
			"instructions": "body",
		}
		text, frontmatter = render_skill_md(_doc(case))
		self.assertEqual(frontmatter["description"], "a\x85  b")
		self.assertEqual(frontmatter["metadata"]["k\x85"], "v\x85\x85")
		self.assertEqual(yaml.safe_load(text.split("---\n", 2)[1]), frontmatter)
		self.assertEqual(parse_skill_md(text), _expected(case))

	def test_rendered_frontmatter_passes_the_spec_rules(self):
		for case in CASES:
			with self.subTest(skill=case["skill_name"]):
				_text, frontmatter = render_skill_md(_doc(case))
				validate_frontmatter(frontmatter, published_name(case["skill_name"]))

	def test_key_order_is_fixed(self):
		_text, frontmatter = render_skill_md(_doc(CASES[1]))
		self.assertEqual(list(frontmatter), list(FRONTMATTER_KEYS))
		self.assertEqual(list(frontmatter["metadata"])[:4], ["title", "category", "version", "author"])

	def test_empty_optional_fields_are_left_out(self):
		frontmatter = frontmatter_of(_doc({"skill_name": "bare", "description": "d"}))
		self.assertEqual(frontmatter, {"name": "bare", "description": "d"})

	def test_instructions_are_emitted_byte_for_byte(self):
		text, _frontmatter = render_skill_md(_doc(CASES[1]))
		self.assertTrue(text.endswith(CASES[1]["instructions"]))

	def test_nothing_internal_reaches_the_output(self):
		sentinel = "LEAK-CANARY"
		doc = _doc(
			{
				"skill_name": "leak-check",
				"description": "d",
				"instructions": "body",
				"source_type": "MCP",
				"source_url": f"https://{sentinel}.example/url",
				"source_path": f"{sentinel}/path",
				"source_ref": f"{sentinel}-ref",
				"source_mcp_server": f"{sentinel}-server",
				"source_digest": f"sha256:{sentinel}",
				"local_baseline": f"sha256:{sentinel}",
				"provider_app": f"{sentinel}-app",
				"discovery_mode": f"{sentinel}-mode",
				"converted_instructions_digest": f"{sentinel}-digest",
				"owner": f"{sentinel}@example.com",
				"name": f"{sentinel}-docname",
			}
		)
		text, frontmatter = render_skill_md(doc)
		self.assertNotIn(sentinel, text)
		self.assertNotIn(sentinel, json.dumps(frontmatter))

	def test_a_reserved_or_derived_metadata_key_cannot_override_a_field(self):
		doc = _doc(
			{
				"skill_name": "override",
				"description": "d",
				"title": "Real title",
				"skill_metadata": {"title": "Spoofed", "io.modelcontextprotocol/x": "y", "ok": "1"},
			}
		)
		self.assertEqual(frontmatter_of(doc)["metadata"]["title"], "Real title")

	def test_parse_refuses_a_file_without_frontmatter(self):
		with self.assertRaises(ValueError):
			parse_skill_md("# no frontmatter\n")
		with self.assertRaises(ValueError):
			parse_skill_md("---\n- a\n- list\n---\nbody")


class TestPreviewApi(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._cleanup()
		if not frappe.db.exists("User", LIMITED_USER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": LIMITED_USER,
					"first_name": "Limited",
					"user_type": "Website User",
					"send_welcome_email": 0,
				}
			).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Skill",
				"skill_name": PREVIEW_SKILL,
				"title": "Preview",
				"description": "Preview me",
				"instructions": "Body",
			}
		).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		self._cleanup()

	def _cleanup(self):
		if frappe.db.exists("Skill", PREVIEW_SKILL):
			frappe.delete_doc("Skill", PREVIEW_SKILL, force=True, ignore_permissions=True)

	def test_preview_renders_the_record(self):
		result = api.preview_skill_md(PREVIEW_SKILL)
		self.assertEqual(result["name"], PREVIEW_SKILL)
		self.assertTrue(result["skill_md"].startswith("---\nname: l4a-render-preview\n"))
		self.assertTrue(result["skill_md"].endswith("Body"))
		self.assertEqual(result["blockers"], [])

	def test_preview_needs_read_permission_on_the_skill(self):
		frappe.set_user(LIMITED_USER)
		with self.assertRaises(frappe.PermissionError):
			api.preview_skill_md(PREVIEW_SKILL)

	def test_a_user_without_read_cannot_tell_a_missing_skill_from_a_forbidden_one(self):
		frappe.set_user(LIMITED_USER)
		for name in (PREVIEW_SKILL, "l4a-render-does-not-exist"):
			with self.subTest(skill=name), self.assertRaises(frappe.PermissionError):
				api.preview_skill_md(name)

	def test_preview_is_get_only(self):
		methods = frappe.allowed_http_methods_for_whitelisted_func[api.preview_skill_md]
		# Frappe 16.64+ adds the safe QUERY method next to GET; no method that writes may be allowed.
		self.assertIn("GET", methods)
		self.assertEqual(set(methods) - {"GET", "QUERY"}, set())
