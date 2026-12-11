# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Who may publish a Skill over MCP, and what a published Skill must look like.

``publish_blockers`` is pure (it reads the document and the database, writes nothing), so the save
hook and the MCP catalog use the same rules.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import escape_html

from huf.ai.skills.mcp_skills.diff import sha256_normalized, sha256_text
from huf.ai.skills.publishing.frontmatter import (
	MAX_COMPATIBILITY,
	MAX_DESCRIPTION,
	RESERVED_METADATA_PREFIX,
	name_error,
	published_name,
)
from huf.ai.skills.publishing.render import DERIVED_METADATA_KEYS, load_skill_metadata

SKILL_DOCTYPE = "Skill"


def is_converted(doc) -> bool:
	"""True for a skill that carries text imported from an MCP server but is no longer MCP-typed.

	``local_baseline`` is only ever written by the MCP importer, so it also identifies skills that
	were converted before ``converted_from_mcp`` existed.
	"""
	if doc.get("source_type") == "MCP":
		return False
	return bool(doc.get("converted_from_mcp")) or bool((doc.get("local_baseline") or "").strip())


def _converted_blockers(doc) -> list[str]:
	if not is_converted(doc):
		return []
	if not doc.get("confirm_publish_converted"):
		return [
			_(
				"This skill was converted from an MCP import. A System Manager must tick "
				"'Confirm Publishing Converted Skill' before it can be published."
			)
		]
	recorded = (doc.get("converted_instructions_digest") or "").strip()
	if not recorded:
		return [
			_(
				"This skill was converted from an MCP import before its original text was recorded, "
				"so it cannot be shown to differ from the imported text. Re-import it, rewrite it "
				"as a new skill and publish that."
			)
		]
	# The digest is of the normalised text (a record converted by an earlier version holds the raw
	# digest), so a change of line endings, trailing blanks or a BOM does not count as a rewrite.
	text = doc.get("instructions") or ""
	if recorded in (sha256_normalized(text), sha256_text(text)):
		return [
			_(
				"The instructions are still the text imported from the MCP server. Rewrite them before publishing."
			)
		]
	return []


def _metadata_blockers(doc) -> list[str]:
	metadata, error = load_skill_metadata(doc.get("skill_metadata"))
	if error:
		return [_("Invalid metadata: {0}.").format(error)]
	blockers = []
	for key in metadata:
		# Keys come from a SKILL.md or a form and blockers are shown as HTML (the desk dialog) and
		# returned by ``preview_skill_md``, so they are escaped here, once, for both.
		if key.startswith(RESERVED_METADATA_PREFIX):
			blockers.append(_("Metadata key {0} is reserved.").format(escape_html(key)))
		elif key in DERIVED_METADATA_KEYS:
			blockers.append(
				_("Metadata key {0} is set from the skill's own field of that name; remove it here.").format(
					escape_html(key)
				)
			)
	return blockers


def _duplicate_name_blockers(doc, name: str) -> list[str]:
	others = frappe.get_all(
		SKILL_DOCTYPE,
		filters={"publish_over_mcp": 1, "name": ["!=", doc.get("name") or ""]},
		fields=["skill_name"],
		limit_page_length=0,
	)
	if any(published_name(other.skill_name) == name for other in others):
		return [_("Another published skill already uses the name {0}.").format(frappe.bold(name))]
	return []


def publish_blockers(doc, *, check_unique: bool = True) -> list[str]:
	"""Reasons ``doc`` may not be published over MCP; empty when it may."""
	if doc.get("source_type") == "MCP":
		return [
			_(
				"Skills imported from an MCP server cannot be published. Convert the skill to a local "
				"one, rewrite its instructions and publish that."
			)
		]
	blockers: list[str] = []
	name = published_name(doc.get("skill_name"))
	error = name_error(name)
	if error:
		blockers.append(_("Invalid skill name: {0}.").format(error))
	description = doc.get("description") or ""
	if not description.strip():
		blockers.append(_("A description is required to publish a skill."))
	elif len(description) > MAX_DESCRIPTION:
		blockers.append(_("The description is over {0} characters.").format(MAX_DESCRIPTION))
	if len(doc.get("compatibility") or "") > MAX_COMPATIBILITY:
		blockers.append(_("Compatibility is over {0} characters.").format(MAX_COMPATIBILITY))
	blockers.extend(_metadata_blockers(doc))
	if doc.get("files_incomplete"):
		blockers.append(
			_("Some files in this app skill could not be stored (binary, too large or path too long).")
		)
	blockers.extend(_converted_blockers(doc))
	if check_unique and not error:
		blockers.extend(_duplicate_name_blockers(doc, name))
	return blockers


def validate_publish(doc) -> None:
	"""Save-time gate for ``publish_over_mcp``. Throws with every blocker."""
	if not doc.get("publish_over_mcp"):
		return
	before = doc.get_doc_before_save()
	if before is not None and before.source_type != doc.source_type:
		frappe.throw(
			_(
				"Change the source type and publish in separate saves. Publishing is refused in a save "
				"that changes the source type."
			)
		)
	blockers = publish_blockers(doc)
	if blockers:
		frappe.throw("<br>".join(blockers), title=_("Cannot publish over MCP"))


def _known_imported_digests() -> set[str]:
	"""Digests of text that came from an MCP server: current MCP skills and converted records."""
	digests = {
		digest
		for digest in frappe.get_all(
			SKILL_DOCTYPE,
			filters={"converted_from_mcp": 1},
			pluck="converted_instructions_digest",
			limit_page_length=0,
		)
		if digest
	}
	for text in frappe.get_all(
		SKILL_DOCTYPE, filters={"source_type": "MCP"}, pluck="instructions", limit_page_length=0
	):
		digests.add(sha256_normalized(text))
		digests.add(sha256_text(text or ""))
	return digests


def _flags_for_new_skill(doc) -> None:
	"""Conversion fields of a skill being inserted (a new record, a Duplicate or an API insert).

	Nothing a client sends is trusted: a record is marked converted only when the digest it carries,
	or the digest of its own text, is one the site already holds for MCP text. A Duplicate of a
	converted skill therefore stays converted (the hidden fields are copied), while a forged flag
	or digest is dropped. The confirmation is never carried over.
	"""
	sent = (doc.get("converted_instructions_digest") or "").strip()
	doc.confirm_publish_converted = 0
	doc.converted_from_mcp = 0
	doc.converted_instructions_digest = ""
	if doc.source_type == "MCP" or doc.flags.get("app_folder_scan"):
		return
	own = sha256_normalized(doc.get("instructions"))
	known = _known_imported_digests() if (sent or (doc.get("instructions") or "").strip()) else set()
	if sent in known:
		doc.converted_from_mcp = 1
		doc.converted_instructions_digest = sent
	elif own in known:
		doc.converted_from_mcp = 1
		doc.converted_instructions_digest = own


def sync_conversion_flags(doc) -> None:
	"""Keep the server-controlled conversion fields true to the stored record.

	A client may send any value for these, so each save re-derives them from the previous version.
	Only a System Manager may change the confirmation, and a conversion clears it. The import
	baseline is only ever written by the MCP importer, so a client cannot clear it to make a
	converted record look like an ordinary local skill.
	"""
	before = doc.get_doc_before_save()
	if before is None:
		_flags_for_new_skill(doc)
		doc.files_incomplete = 0 if not doc.flags.get("app_folder_scan") else doc.files_incomplete
		return
	doc.converted_from_mcp = before.converted_from_mcp
	doc.converted_instructions_digest = before.converted_instructions_digest
	doc.local_baseline = before.local_baseline
	if not doc.flags.get("app_folder_scan"):
		doc.files_incomplete = before.files_incomplete
	converting = before.source_type == "MCP" and doc.source_type != "MCP"
	if converting:
		doc.converted_from_mcp = 1
		doc.converted_instructions_digest = sha256_normalized(before.instructions)
		doc.confirm_publish_converted = 0
	elif bool(doc.confirm_publish_converted) != bool(before.confirm_publish_converted):
		if "System Manager" not in frappe.get_roles():
			frappe.throw(
				_("Only a System Manager can confirm publishing a converted skill."), frappe.PermissionError
			)
