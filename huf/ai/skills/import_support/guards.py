# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Permission and origin guards shared by every skill import path.

``importer`` re-exports these names, so ``from huf.ai.skills.importer import
SkillImportError, _check_overwrite_allowed, ...`` keeps working.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import frappe
from frappe import _
from frappe.exceptions import ValidationError

SKILL_DOCTYPE = "Skill"


class SkillImportError(ValidationError):
	"""Raised when a skill import fails."""


def _require_skill_permission(ptype: str = "create") -> None:
	"""Raise ``frappe.PermissionError`` unless the session user holds ``ptype`` on Skill.

	Import writes Skill records with ``ignore_permissions``, so the whitelisted
	entry points must check up front. Hook callers (app skill sync, the builtin
	knowledge skill) reach ``import_skill_from_path`` / ``_create_or_update_skill``
	directly and are deliberately not guarded.
	"""
	frappe.has_permission(SKILL_DOCTYPE, ptype, throw=True)


def _find_existing_skill(skill_name: str) -> str | None:
	"""Return the name of the Skill record for ``skill_name``, if any."""
	existing_name = frappe.db.get_value(SKILL_DOCTYPE, {"skill_name": skill_name}, "name")
	if not existing_name and "-" in skill_name:
		# Records created before names were normalized may still use underscores.
		legacy_name = skill_name.replace("-", "_")
		existing_name = frappe.db.get_value(SKILL_DOCTYPE, {"skill_name": legacy_name}, "name")
	return existing_name


def _check_overwrite_allowed(
	existing_doc: Any,
	source_meta: dict[str, Any],
	origin_guard: Callable[[Any], bool] | None,
) -> None:
	"""Refuse to overwrite a skill that belongs to a different origin.

	An App Provided skill is owned by its app and resynced on migrate, and an MCP
	skill carries remote files that were imported as a Draft for review, so an import
	from any other source type must not replace either. ``origin_guard`` lets a caller
	add its own rule: it receives the existing Skill document and returns True when
	the record may be overwritten.
	"""
	incoming_type = source_meta.get("source_type", "Git")
	if existing_doc.source_type == "App Provided" and incoming_type != "App Provided":
		raise SkillImportError(
			_("Skill '{0}' belongs to app {1}; rename the imported skill.").format(
				existing_doc.skill_name, existing_doc.provider_app or _("(unknown)")
			)
		)
	if existing_doc.source_type == "MCP" and incoming_type != "MCP":
		raise SkillImportError(
			_("Skill '{0}' was imported from an MCP server; refresh it from there or rename the imported skill.").format(
				existing_doc.skill_name
			)
		)
	if origin_guard is not None and not origin_guard(existing_doc):
		raise SkillImportError(
			_("Skill '{0}' comes from a different origin and cannot be overwritten; rename the imported skill.").format(
				existing_doc.skill_name
			)
		)


def check_update_permission(existing_doc: Any) -> None:
	"""Raise ``frappe.PermissionError`` unless the session user may write ``existing_doc``.

	Import saves with ``ignore_permissions``, so an import that overwrites a record
	needs the same ``write`` right as editing it (a create-only role must not overwrite).
	"""
	frappe.has_permission(existing_doc, "write", throw=True)
