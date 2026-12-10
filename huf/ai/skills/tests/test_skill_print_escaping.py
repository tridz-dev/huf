# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Remote skill text must not become script in Frappe's print view or report view.

Skill instructions and supporting-file content are stored verbatim (no sanitiser, so generics such as
``Array<SceneNode>`` survive). They are Code fields so every desk renderer escapes them; a Long Text
field with ignore_xss_filter would be printed raw.
"""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.www.printview import get_rendered_template

IMG_PAYLOAD = "<img src=x onerror=alert(1)>"
SCRIPT_PAYLOAD = "<script>alert(1)</script>"
GENERIC = "Pass `Array<SceneNode>` here; a -> b && c"


def _skill_doc(instructions, content):
	return frappe.get_doc(
		{
			"doctype": "Skill",
			"skill_name": "print-escape-probe",
			"title": "Probe",
			"description": "Probe",
			"instructions": instructions,
			"skill_files": [{"file_path": "references/a.md", "content": content}],
		}
	)


class TestSkillPrintEscaping(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")

	def _render(self, doc):
		return get_rendered_template(doc, print_format=None, meta=doc.meta)

	def test_standard_print_format_escapes_instructions_payload(self):
		html = self._render(_skill_doc(f"hello {IMG_PAYLOAD} {GENERIC}", "x"))
		self.assertNotIn(IMG_PAYLOAD, html)
		self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html)

	def test_standard_print_format_never_prints_supporting_file_content(self):
		html = self._render(_skill_doc("x", f"{SCRIPT_PAYLOAD}\n{IMG_PAYLOAD}"))
		self.assertNotIn(SCRIPT_PAYLOAD, html)
		self.assertNotIn(IMG_PAYLOAD, html)
		self.assertNotIn("alert(1)", html)

	def test_fields_are_code_fields_hidden_from_print_where_children_are_unescaped(self):
		skill, skill_file = frappe.get_meta("Skill"), frappe.get_meta("Skill File")
		for field in (skill.get_field("instructions"), skill_file.get_field("content")):
			self.assertEqual((field.fieldtype, field.ignore_xss_filter), ("Code", 0))
		self.assertEqual(skill_file.get_field("content").print_hide, 1)
		self.assertEqual(skill.get_field("skill_files").print_hide, 1)

	def test_text_is_still_stored_unchanged_after_a_real_insert(self):
		body = f"{GENERIC}\n{IMG_PAYLOAD}\n```tsx\n<Frame layout=\"auto\">x</Frame>\n```\n"
		ref = f"const a: Map<string, Array<number>> = 1;\n{SCRIPT_PAYLOAD}\n"
		doc = _skill_doc(body, ref)
		doc.insert(ignore_permissions=True)
		try:
			stored = frappe.get_doc("Skill", doc.name)
			self.assertEqual(stored.instructions, body)
			self.assertEqual(stored.skill_files[0].content, ref)
			self.assertEqual(frappe.db.get_value("Skill", doc.name, "instructions"), body)
		finally:
			frappe.delete_doc("Skill", doc.name, force=True, ignore_permissions=True)
