# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Import the ``skills/<name>/SKILL.md`` folders of installed apps as App Provided skills.

Rules:

* The hook path wins. A skill an app declares through ``huf_skills`` is never replaced by its folder.
* A record of another origin (Local, Git, MCP, another app) is never overwritten.
* A skill whose folder disappeared becomes Disabled. Records are never deleted here.
* Imported records start with ``auto_load=0`` and ``publish_over_mcp=0``; later saves keep whatever
  an administrator set. The files own the content: see ``guard.enforce_read_only``.
* Nothing is executed or imported from the app. Everything skipped is logged with its reason, and an
  app that had anything skipped is not marked as scanned, so the next sync looks at it again.
* Site config ``huf_app_skill_folders: 0`` turns the scan off.
"""

from __future__ import annotations

import json
import mimetypes
import os
from collections.abc import Iterable
from typing import Any

import frappe
from frappe.exceptions import ValidationError
from frappe.utils import cint

from huf.ai.skills.app_folders import fsread
from huf.ai.skills.app_folders.guard import SOURCE_PREFIX
from huf.ai.skills.import_support.guards import (
	SkillImportError,
	_check_overwrite_allowed,
	_find_existing_skill,
)
from huf.ai.skills.import_support.links import _ensure_category
from huf.ai.skills.mcp_skills.diff import sha256_text
from huf.ai.skills.publishing.frontmatter import split_skill_md, validate_frontmatter
from huf.ai.skills.publishing.render import parse_skill_md
from huf.huf.doctype.skill.skill import get_skill_files_total_limit

SKILL_DOCTYPE = "Skill"
KILL_SWITCH = "huf_app_skill_folders"
CACHE_PREFIX = "skills_dir:"
CACHE_DOCTYPE = "Agent Settings"
LOG_TITLE = "Skill Folder Sync"


def folders_enabled() -> bool:
	"""Off only when site config sets ``huf_app_skill_folders`` to a false value (0, false, "")."""
	value = frappe.conf.get(KILL_SWITCH)
	return True if value is None else bool(cint(value))


def _installed_apps() -> list[str]:
	return list(frappe.get_installed_apps())


def _same_name(left: str, right: str) -> bool:
	return (left or "").replace("_", "-") == (right or "").replace("_", "-")


# ---------------------------------------------------------------- cache
def _read_cache() -> dict[str, str]:
	try:
		if frappe.db.exists("DocType", CACHE_DOCTYPE):
			raw = frappe.get_single(CACHE_DOCTYPE).get("last_skill_scans")
			if raw:
				value = json.loads(raw)
				return value if isinstance(value, dict) else {}
	except Exception:
		pass
	return {}


def _write_cache(updates: dict[str, str | None]) -> None:
	"""Merge ``updates`` (``None`` removes a key) into the shared scan cache. Best effort."""
	if not updates:
		return
	try:
		if not frappe.db.exists("DocType", CACHE_DOCTYPE):
			return
		settings = frappe.get_single(CACHE_DOCTYPE)
		if not hasattr(settings, "last_skill_scans"):
			return
		cache = _read_cache()
		for key, value in updates.items():
			if value is None:
				cache.pop(key, None)
			else:
				cache[key] = value
		settings.last_skill_scans = json.dumps(cache)
		settings.save(ignore_permissions=True)
	except Exception:
		pass


# ---------------------------------------------------------------- parsing
def _parse_bundle(bundle: fsread.Bundle) -> dict[str, Any]:
	"""Skill field values for a bundle, or raise ``ValueError`` with why it cannot be used."""
	metadata, _body = split_skill_md(bundle.skill_md or "")
	validate_frontmatter(metadata, bundle.name)
	try:
		if json.loads(json.dumps(metadata, allow_nan=False)) != metadata:
			raise ValueError("frontmatter must contain JSON-compatible values")
	except (TypeError, ValueError) as error:
		raise ValueError("frontmatter must contain JSON-compatible values") from error
	fields = parse_skill_md(bundle.skill_md or "")
	fields["skill_name"] = bundle.name
	fields["title"] = fields["title"] or bundle.name.replace("-", " ").title()
	extra = fields.pop("skill_metadata")
	fields["skill_metadata"] = json.dumps(extra, ensure_ascii=False) if extra else ""
	return fields


def _file_rows(files: Iterable[tuple[str, str]]) -> list[dict[str, Any]]:
	return [
		{
			"file_path": path,
			"content": text,
			"size": len(text.encode("utf-8")),
			"mime_type": "text/markdown"
			if path.lower().endswith(".md")
			else (mimetypes.guess_type(path)[0] or "text/plain"),
			"digest": sha256_text(text),
		}
		for path, text in sorted(files)
	]


# ---------------------------------------------------------------- upsert
def _upsert(app: str, bundle: fsread.Bundle, fields: dict[str, Any]) -> str:
	"""Create or update the record for ``bundle``. Returns 'created', 'updated' or 'unchanged'."""
	name = bundle.name
	existing_name = _find_existing_skill(name)
	rows = _file_rows(bundle.files)
	incomplete = 1 if bundle.skipped else 0
	category = _ensure_category(fields.pop("skill_category", None))
	values = {
		**fields,
		"skill_category": category,
		"source_type": "App Provided",
		"source_path": f"{SOURCE_PREFIX}{name}",
		"provider_app": app,
		"files_incomplete": incomplete,
	}

	if existing_name:
		doc = frappe.get_doc(SKILL_DOCTYPE, existing_name)
		_check_overwrite_allowed(
			doc,
			{"source_type": "App Provided"},
			lambda existing: existing.source_type == "App Provided" and existing.provider_app == app,
		)
		current = [
			{"file_path": r.file_path, "content": r.content or ""} for r in doc.get("skill_files") or []
		]
		wanted = [{"file_path": r["file_path"], "content": r["content"]} for r in rows]
		if all((doc.get(k) or "") == (v or "") for k, v in values.items()) and current == wanted:
			return "unchanged"
		for key, value in values.items():
			doc.set(key, value)
		doc.set("skill_files", rows)
		outcome = "updated"
	else:
		doc = frappe.get_doc(
			{
				"doctype": SKILL_DOCTYPE,
				**values,
				"status": "Active",
				"auto_load": 0,
				"publish_over_mcp": 0,
				"skill_files": rows,
			}
		)
		outcome = "created"
	doc.flags.app_folder_scan = True
	if outcome == "created":
		doc.insert(ignore_permissions=True)
	else:
		doc.save(ignore_permissions=True)
	return outcome


def _disable_vanished(app: str, present: set[str]) -> int:
	"""Disable this app's folder skills whose directory is gone. Never deletes."""
	disabled = 0
	rows = frappe.get_all(
		SKILL_DOCTYPE,
		filters={
			"source_type": "App Provided",
			"provider_app": app,
			"source_path": ["like", f"{SOURCE_PREFIX}%"],
		},
		fields=["name", "source_path", "status"],
		limit_page_length=0,
	)
	for row in rows:
		directory = (row.source_path or "")[len(SOURCE_PREFIX) :].split("/", 1)[0]
		if directory in present or row.status == "Disabled":
			continue
		frappe.db.set_value(SKILL_DOCTYPE, row.name, "status", "Disabled")
		disabled += 1
	return disabled


def _disable_uninstalled(installed: set[str]) -> int:
	"""Disable folder skills of apps that are no longer installed on this site."""
	apps = frappe.get_all(
		SKILL_DOCTYPE,
		filters={"source_type": "App Provided", "source_path": ["like", f"{SOURCE_PREFIX}%"]},
		pluck="provider_app",
		limit_page_length=0,
	)
	return sum(_disable_vanished(app, set()) for app in sorted(set(apps)) if app and app not in installed)


def release_to_hook(skill: str) -> None:
	"""Hand a folder-backed record to the ``huf_skills`` hook that now declares it."""
	row = frappe.db.get_value(SKILL_DOCTYPE, skill, ["source_type", "source_path"], as_dict=True)
	if row and row.source_type == "App Provided" and (row.source_path or "").startswith(SOURCE_PREFIX):
		frappe.db.set_value(SKILL_DOCTYPE, skill, "source_path", "")


# ---------------------------------------------------------------- one app
def _scan_app(app: str, hook_names: set[str], cache: dict[str, str], use_cache: bool) -> dict[str, Any]:
	report: dict[str, Any] = {
		"app": app,
		"created": 0,
		"updated": 0,
		"unchanged": 0,
		"disabled": 0,
		"skipped": [],
		"cache": None,
	}
	try:
		path = frappe.get_app_source_path(app, "skills")
	except Exception:
		path = ""
	root_fd, refusal = fsread.open_root(path) if path else (None, None)
	if refusal:
		report["skipped"].append((app, refusal))
		return report
	if root_fd is None:
		# No folder: anything this app's folder created before is now disabled.
		report["disabled"] = _disable_vanished(app, set())
		report["cache"] = f"{CACHE_PREFIX}{app}"
		report["cache_value"] = None
		return report

	try:
		fingerprint = fsread.tree_fingerprint(root_fd)
		if use_cache and cache.get(f"{CACHE_PREFIX}{app}") == fingerprint:
			report["cache_hit"] = True
			return report

		names, notes = fsread.list_skill_dirs(root_fd)
		report["skipped"].extend((name, why) for name, why in (n.split(": ", 1) for n in notes))
		limit = get_skill_files_total_limit()
		for name in names:
			bundle = fsread.read_bundle(root_fd, name, limit)
			if bundle.error:
				report["skipped"].append((name, bundle.error))
				continue
			if any(_same_name(name, declared) for declared in hook_names):
				continue  # the app's huf_skills hook declares it: the hook wins
			try:
				fields = _parse_bundle(bundle)
				outcome = _upsert(app, bundle, fields)
			except SkillImportError as error:
				report["skipped"].append((name, f"another skill already uses this name ({error})"))
				continue
			except (ValueError, ValidationError) as error:
				frappe.clear_messages()
				report["skipped"].append((name, f"invalid skill: {error}"))
				continue
			except Exception as error:
				# One hostile or broken skill must not stop the rest of the app's skills.
				frappe.clear_messages()
				reason = f"could not be imported ({type(error).__name__}: {str(error)[:200]})"
				frappe.log_error(title=LOG_TITLE, message=f"App {app}: skill {name} {reason}")
				report["skipped"].append((name, reason))
				continue
			report[outcome] += 1
			for item in bundle.skipped:
				report["skipped"].append((name, f"file not stored: {item}"))
		report["disabled"] = _disable_vanished(app, set(names))
		if not report["skipped"]:
			report["cache"] = f"{CACHE_PREFIX}{app}"
			report["cache_value"] = fingerprint
	finally:
		os.close(root_fd)
	return report


# ---------------------------------------------------------------- entry point
def sync_app_skill_folders(
	apps: list[str] | None = None, hook_names: Iterable[str] = (), use_cache: bool = True
) -> dict[str, Any]:
	"""Scan the ``skills/`` folder of ``apps`` (default: every installed app).

	``hook_names`` are the skill names apps declare through ``huf_skills``; those win over folders.
	Returns counters plus ``skipped``: ``{"app", "skill", "reason"}`` for everything left out.
	"""
	summary: dict[str, Any] = {
		"enabled": folders_enabled(),
		"created": 0,
		"updated": 0,
		"unchanged": 0,
		"disabled": 0,
		"skipped": [],
	}
	if not summary["enabled"] or not frappe.db.exists("DocType", SKILL_DOCTYPE):
		return summary

	installed_apps = _installed_apps()
	installed = set(installed_apps)
	targets = apps if apps is not None else installed_apps
	declared = set(hook_names)
	if apps is None:
		summary["disabled"] += _disable_uninstalled(installed)
	cache = _read_cache() if use_cache else {}
	cache_updates: dict[str, str | None] = {}
	for app in targets:
		try:
			if app not in installed:
				summary["disabled"] += _disable_vanished(app, set())
				continue
			report = _scan_app(app, declared, cache, use_cache)
		except Exception as error:
			frappe.log_error(title=LOG_TITLE, message=f"App {app}: folder scan failed: {error}")
			summary["skipped"].append({"app": app, "skill": "*", "reason": f"scan failed: {error}"})
			continue
		for key in ("created", "updated", "unchanged", "disabled"):
			summary[key] += report[key]
		for skill, reason in report["skipped"]:
			summary["skipped"].append({"app": app, "skill": skill, "reason": reason})
		if report["skipped"]:
			lines = "\n".join(f"- {skill}: {reason}" for skill, reason in report["skipped"][:50])
			frappe.log_error(title=LOG_TITLE, message=f"App {app}: skills left out of the import:\n{lines}")
		if report.get("cache"):
			cache_updates[report["cache"]] = report.get("cache_value")
	if use_cache:
		_write_cache(cache_updates)
	return summary


def forget_folder_scans(apps: Iterable[str]) -> None:
	"""Drop the folder fingerprint of ``apps`` so the next cached sync reads them again."""
	_write_cache({f"{CACHE_PREFIX}{app}": None for app in apps})
