# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Review fixes for publishing: plain-text blockers, normalised text checks, Duplicate and the baseline."""

import json

import frappe

from huf.ai.skills.mcp_skills.diff import (
	legacy_normalize_text,
	normalize_text,
	sha256_normalized,
	sha256_text,
)
from huf.ai.skills.publishing import api, validate
from huf.ai.skills.tests.test_skill_publish_rules import PREFIX, REMOTE_TEXT, RulesCase, _make

HOSTILE_KEY = "io.modelcontextprotocol/<img src=x onerror=alert(document.domain)>"


class TestBlockersArePlainTextAndEscapedOnce(RulesCase):
	"""``publish_blockers`` returns plain text; HTML escaping happens once, where a message is thrown."""

	def test_blockers_are_plain_text(self):
		doc = frappe._dict(
			{
				"skill_name": "esc",
				"description": "d",
				"source_type": "Local",
				"skill_metadata": json.dumps({HOSTILE_KEY: "1", "io.modelcontextprotocol/a&b<c>": "x & y"}),
			}
		)
		blockers = validate.publish_blockers(doc, check_unique=False)
		joined = "\n".join(blockers)
		self.assertIn(HOSTILE_KEY, joined)
		self.assertIn("io.modelcontextprotocol/a&b<c>", joined)
		self.assertNotIn("&lt;", joined)
		self.assertNotIn("&amp;", joined)
		self.assertNotIn("<strong>", joined)

	def test_a_publish_refusal_escapes_the_key_exactly_once(self):
		with self.assertRaises(frappe.ValidationError):
			_make("esc-throw", publish_over_mcp=1, skill_metadata=json.dumps({HOSTILE_KEY: "1"}))
		message = json.dumps(frappe.local.message_log)
		self.assertIn("&lt;img src=x onerror=alert(document.domain)&gt;", message)
		self.assertNotIn("&amp;lt;", message)  # not escaped twice
		self.assertNotIn("<img", message)  # and not raw
		frappe.clear_messages()

	def test_a_refusal_with_an_ampersand_in_the_key_is_escaped_once(self):
		with self.assertRaises(frappe.ValidationError):
			_make(
				"amp-throw",
				publish_over_mcp=1,
				skill_metadata=json.dumps({"io.modelcontextprotocol/a&b": "1"}),
			)
		message = json.dumps(frappe.local.message_log)
		self.assertIn("a&amp;b", message)
		self.assertNotIn("&amp;amp;", message)
		frappe.clear_messages()

	def test_preview_skill_md_returns_the_key_as_plain_text(self):
		doc = _make("esc-preview", skill_metadata=json.dumps({HOSTILE_KEY: "1"}))
		blockers = api.preview_skill_md(doc.name)["blockers"]
		self.assertTrue(any(HOSTILE_KEY in blocker for blocker in blockers), blockers)
		self.assertFalse(any("&lt;" in blocker or "&amp;" in blocker for blocker in blockers), blockers)

	def test_the_duplicate_name_blocker_is_plain_text(self):
		first = _make("dupname", publish_over_mcp=1)
		other = _make("dup-name-other")
		other.skill_name = f"{PREFIX}_dupname"  # the same published name as the first
		blockers = validate.publish_blockers(other)
		self.assertTrue(blockers, blockers)
		text = " ".join(blockers)
		self.assertIn(f"{PREFIX}-dupname", text)
		self.assertNotIn("<strong>", text)
		self.assertNotIn("<", text)
		self.assertTrue(first.publish_over_mcp)


class TestNormalisedTextCheck(RulesCase):
	def _converted(self, name="norm"):
		doc = self._mcp_skill(name)
		self._convert(doc)
		doc.save(ignore_permissions=True)
		doc.reload()
		return doc

	def _try_publish(self, doc, text):
		doc.reload()
		doc.publish_over_mcp = 1
		doc.confirm_publish_converted = 1
		doc.instructions = text
		doc.save(ignore_permissions=True)

	def test_normalisation_ignores_bom_line_endings_and_trailing_blanks(self):
		self.assertEqual(normalize_text("﻿a  \r\nb\t\r\n\r\n"), "a b")
		self.assertEqual(sha256_normalized(REMOTE_TEXT), sha256_normalized(f"﻿{REMOTE_TEXT}  \r\n\n"))

	def test_a_whitespace_only_edit_does_not_count_as_a_rewrite(self):
		doc = self._converted()
		self.assertEqual(doc.converted_instructions_digest, sha256_normalized(REMOTE_TEXT))
		for variant in (
			f"{REMOTE_TEXT}\n",
			f"{REMOTE_TEXT}   \n\n",
			REMOTE_TEXT.replace(" ", "  ", 1).replace("  ", " ", 1) + "\r\n",
			f"﻿{REMOTE_TEXT}",
			f"\n\n  {REMOTE_TEXT}\t",
			f"{REMOTE_TEXT}\u200b",  # a zero-width space at the end
			f"{REMOTE_TEXT[:5]}\u200b{REMOTE_TEXT[5:]}",  # and one inside a word
			REMOTE_TEXT.replace(" ", "  ", 1),  # a double space inside a line
			REMOTE_TEXT.replace(" ", "\n\n", 1),  # an extra blank line
			"    " + REMOTE_TEXT,  # indentation
			REMOTE_TEXT.upper(),  # case
			REMOTE_TEXT.replace(" ", "\u00a0"),  # non-breaking spaces
		):
			with self.subTest(variant=variant), self.assertRaises(frappe.ValidationError):
				self._try_publish(doc, variant)

	def test_a_record_holding_the_earlier_normalised_digest_is_still_checked(self):
		doc = self._converted("olddigest")
		frappe.db.set_value(
			"Skill",
			doc.name,
			"converted_instructions_digest",
			sha256_text(legacy_normalize_text(REMOTE_TEXT)),
		)
		with self.assertRaises(frappe.ValidationError):
			self._try_publish(doc, f"{REMOTE_TEXT}\n\n")

	def test_a_real_rewrite_still_publishes(self):
		doc = self._converted("real")
		self._try_publish(doc, f"{REMOTE_TEXT} And a local rule.")
		self.assertTrue(frappe.db.get_value("Skill", doc.name, "publish_over_mcp"))

	def test_a_record_holding_the_old_raw_digest_is_still_checked(self):
		doc = self._converted("rawdigest")
		raw = f"{REMOTE_TEXT}  "  # trailing blanks only: the raw and the normalised digest differ
		frappe.db.set_value("Skill", doc.name, "converted_instructions_digest", sha256_text(raw))
		with self.assertRaises(frappe.ValidationError):
			self._try_publish(doc, raw)


class TestDuplicateAndBaseline(RulesCase):
	def _converted(self, name):
		doc = self._mcp_skill(name)
		self._convert(doc)
		doc.save(ignore_permissions=True)
		doc.reload()
		return doc

	def _duplicate(self, source, name):
		copy = frappe.copy_doc(source, ignore_no_copy=False)  # what the form's Duplicate does
		copy.skill_name = f"{PREFIX}-{name}"
		copy.insert(ignore_permissions=True)
		copy.reload()
		return copy

	def test_a_duplicate_of_a_converted_skill_stays_converted_and_unpublished(self):
		source = self._converted("dup-src")
		source.instructions = "Rewritten locally."
		source.publish_over_mcp = 1
		source.confirm_publish_converted = 1
		source.save(ignore_permissions=True)
		source.reload()

		copy = self._duplicate(source, "dup-copy")
		self.assertTrue(copy.converted_from_mcp)
		self.assertEqual(copy.converted_instructions_digest, source.converted_instructions_digest)
		self.assertFalse(copy.confirm_publish_converted)
		self.assertFalse(copy.publish_over_mcp)
		self.assertTrue(validate.is_converted(copy))

		copy.publish_over_mcp = 1
		with self.assertRaises(frappe.ValidationError):  # no confirmation on the copy
			copy.save(ignore_permissions=True)

	def test_an_api_copy_that_carries_every_field_cannot_publish_either(self):
		source = self._converted("dup-api")
		source.instructions = "Rewritten locally."
		source.publish_over_mcp = 1
		source.confirm_publish_converted = 1
		source.save(ignore_permissions=True)
		copy = frappe.copy_doc(source, ignore_no_copy=True)  # publish and confirm flags included
		copy.skill_name = f"{PREFIX}-dup-api-copy"
		with self.assertRaises(frappe.ValidationError):  # the confirmation never travels
			copy.insert(ignore_permissions=True)

	def test_a_duplicate_still_carries_the_text_check(self):
		source = self._converted("dup-text")
		copy = self._duplicate(source, "dup-text-copy")  # remote text, copied as is
		copy.reload()
		copy.publish_over_mcp = 1
		copy.confirm_publish_converted = 1
		with self.assertRaises(frappe.ValidationError):  # still the imported text
			copy.save(ignore_permissions=True)

	def test_pasting_the_imported_text_into_a_new_skill_marks_it_converted(self):
		self._mcp_skill("paste-src")
		pasted = _make("pasted", instructions=f"{REMOTE_TEXT}  \r\n")
		pasted.reload()
		self.assertTrue(pasted.converted_from_mcp)
		self.assertEqual(pasted.converted_instructions_digest, sha256_normalized(REMOTE_TEXT))
		pasted.publish_over_mcp = 1
		with self.assertRaises(frappe.ValidationError):
			pasted.save(ignore_permissions=True)

	def test_a_forged_digest_on_insert_is_still_dropped(self):
		forged = _make("forged-digest", converted_from_mcp=1, converted_instructions_digest="sha256:x")
		forged.reload()
		self.assertFalse(forged.converted_from_mcp)
		self.assertFalse(forged.converted_instructions_digest)

	def test_the_baseline_cannot_be_cleared_by_a_save(self):
		doc = _make("baseline", local_baseline="sha256:" + "0" * 64)
		doc.local_baseline = ""
		doc.save(ignore_permissions=True)
		doc.reload()
		self.assertEqual(doc.local_baseline, "sha256:" + "0" * 64)
		doc.publish_over_mcp = 1
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)

	def test_the_baseline_cannot_be_changed_by_a_save_either(self):
		doc = self._mcp_skill("baseline-set")
		stored = "sha256:" + "a" * 64
		frappe.db.set_value("Skill", doc.name, "local_baseline", stored)
		doc.reload()
		doc.local_baseline = "sha256:" + "f" * 64
		doc.save(ignore_permissions=True)
		doc.reload()
		self.assertEqual(doc.local_baseline, stored)
