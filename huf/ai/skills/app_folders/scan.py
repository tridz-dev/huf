# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Import the ``skills/<name>/SKILL.md`` folders of installed apps as App Provided skills.

Rules:

* The hook path wins. A skill an app declares through ``huf_skills`` is never replaced by its folder;
  the skip is logged and reported as ``hook_wins``.
* A record of another origin (Local, Git, MCP, another app) is never overwritten.
* A skill whose folder disappeared becomes Disabled, and Active again when the folder returns (an
  administrator's own Disabled is left alone). Records are never deleted here.
* A folder skill an administrator deleted stays deleted: the scan leaves that folder alone until the
  app's folder goes away (or ``clear_deleted`` is called). A folder that only holds skills in
  sub-folders (``skills/<group>/<name>/``) is a container: Frappe serves those, Huf does not import
  them, and it is not an error.
* Imported records start with ``auto_load=0`` and ``publish_over_mcp=0``; later saves keep whatever
  an administrator set. The files own the content: see ``guard.enforce_read_only``.
* Nothing is executed or imported from the app. Everything skipped is logged with its reason, and an
  app that had anything skipped is not marked as scanned, so the next sync looks at it again.
* Site config ``huf_app_skill_folders: 0`` turns the scan off.
"""

from __future__ import annotations

import hashlib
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
from huf.ai.skills.mcp_skills.diff import sha256_text, stored_form
from huf.ai.skills.publishing.frontmatter import split_skill_md, validate_frontmatter
from huf.ai.skills.publishing.render import parse_skill_md
from huf.huf.doctype.skill.skill import get_skill_files_total_limit

SKILL_DOCTYPE = "Skill"
KILL_SWITCH = "huf_app_skill_folders"
CACHE_PREFIX = "skills_dir:"
CACHE_DOCTYPE = "Agent Settings"
LOG_TITLE = "Skill Folder Sync"
DELETED_PREFIX = "deleted:"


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


def _deleted_key(app: str, directory: str) -> str:
	return f"{DELETED_PREFIX}{app}:{directory}"


def deleted_dirs(app: str) -> set[str]:
	"""Folders of ``app`` whose skill an administrator deleted."""
	prefix = f"{DELETED_PREFIX}{app}:"
	return {key[len(prefix) :] for key in _read_cache() if key.startswith(prefix)}


def remember_deleted(app: str, directory: str) -> None:
	"""Record that the skill of ``app``'s folder ``directory`` was deleted on purpose (best effort)."""
	_write_cache({_deleted_key(app, directory): "1"})


def clear_deleted(app: str, directories: Iterable[str] | None = None) -> None:
	"""Forget deleted marks (all of ``app``'s, or just ``directories``) so the next scan creates them."""
	names = set(directories) if directories is not None else deleted_dirs(app)
	_write_cache({_deleted_key(app, name): None for name in names})
	forget_folder_scans([app])


def _cache_value(app: str, fingerprint: str | None, declared: Iterable[str]) -> str | None:
	"""What the scan cache stores for ``app``, or None when the result must not be cached.

	The file tree alone does not decide what a scan does: which names the hooks declare (a hook wins
	over its folder) and which folder records exist (an administrator may delete one) matter too,
	so both are part of the key.
	"""
	if fingerprint is None:
		return None
	hooks = hashlib.sha256("\n".join(sorted(set(declared))).encode()).hexdigest()[:16]
	rows = frappe.db.count(
		SKILL_DOCTYPE,
		{
			"source_type": "App Provided",
			"provider_app": app,
			"source_path": ["like", f"{SOURCE_PREFIX}%"],
		},
	)
	return f"{fingerprint}|hooks:{hooks}|rows:{rows}|gone:{len(deleted_dirs(app))}"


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
def _stored_value(key: str, value: Any) -> Any:
	"""What Frappe keeps for ``value`` in field ``key`` (it sanitises ``<``/``>`` in Data and Small Text)."""
	field = frappe.get_meta(SKILL_DOCTYPE).get_field(key)
	if isinstance(value, str) and field and field.fieldtype in ("Data", "Small Text"):
		return stored_form(value)
	return value


def _upsert(app: str, bundle: fsread.Bundle, fields: dict[str, Any]) -> str:
	"""Create or update the record for ``bundle``. Returns 'created', 'updated' or 'unchanged'."""
	name = bundle.name
	existing_name = _find_existing_skill(name)
	existing = frappe.get_doc(SKILL_DOCTYPE, existing_name) if existing_name else None
	if existing is not None:
		# Before anything is written: a skill that is refused must not leave a category behind.
		_check_overwrite_allowed(
			existing,
			{"source_type": "App Provided"},
			lambda other: other.source_type == "App Provided" and other.provider_app == app,
		)
	rows = _file_rows(bundle.files)
	category = _ensure_category(fields.pop("skill_category", None))
	values = {
		**fields,
		"skill_category": category,
		"source_type": "App Provided",
		"source_path": f"{SOURCE_PREFIX}{name}",
		"provider_app": app,
		"files_incomplete": 1 if bundle.skipped else 0,
	}

	if existing is not None:
		doc = existing
		if doc.get("disabled_by_folder_scan"):
			# The scan disabled it when its folder went away; the folder is back.
			values["disabled_by_folder_scan"] = 0
			if doc.status == "Disabled":
				values["status"] = "Active"
		current = [
			{"file_path": r.file_path, "content": r.content or ""} for r in doc.get("skill_files") or []
		]
		wanted = [{"file_path": r["file_path"], "content": r["content"]} for r in rows]
		unchanged = all((doc.get(k) or "") == (_stored_value(k, v) or "") for k, v in values.items())
		if unchanged and current == wanted:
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
		frappe.db.set_value(
			SKILL_DOCTYPE,
			row.name,
			{"status": "Disabled", "disabled_by_folder_scan": 1},
			update_modified=False,
		)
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


def release_to_hook(skill: str, app: str | None = None) -> str | None:
	"""Hand a folder-backed record to the ``huf_skills`` hook of ``app`` that now declares it.

	Only the app that ships the folder may take its record over: a hook of another app finds the
	record still folder-managed and is refused by the usual origin guard. Returns the folder path
	that was cleared (pass it to ``restore_folder_source`` if the hook then fails), or None when
	nothing was released.
	"""
	row = frappe.db.get_value(
		SKILL_DOCTYPE, skill, ["source_type", "source_path", "provider_app"], as_dict=True
	)
	if not (row and row.source_type == "App Provided" and (row.source_path or "").startswith(SOURCE_PREFIX)):
		return None
	if app is not None and row.provider_app != app:
		_logger().info(
			"Skill %s is read from the skills folder of app %s; the huf_skills hook of app %s "
			"does not take it over.",
			skill,
			row.provider_app,
			app,
		)
		return None
	frappe.db.set_value(SKILL_DOCTYPE, skill, "source_path", "", update_modified=False)
	forget_folder_scans([row.provider_app])
	return row.source_path


def restore_folder_source(skill: str, source_path: str | None) -> None:
	"""Undo ``release_to_hook`` after the hook could not create or update the record."""
	if source_path:
		frappe.db.set_value(SKILL_DOCTYPE, skill, "source_path", source_path, update_modified=False)
		_logger().warning("The hook for skill %s failed; it stays read from %s.", skill, source_path)


def _logger():
	return frappe.logger("huf.skills", allow_site=True)


# ---------------------------------------------------------------- one app
def _scan_app(app: str, hook_names: set[str], cache: dict[str, str], use_cache: bool) -> dict[str, Any]:
	report: dict[str, Any] = {
		"app": app,
		"created": 0,
		"updated": 0,
		"unchanged": 0,
		"disabled": 0,
		"skipped": [],
		"hook_wins": [],
		"deleted": [],
		"containers": [],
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
		clear_deleted(app)
		report["cache"] = f"{CACHE_PREFIX}{app}"
		report["cache_value"] = None
		return report

	try:
		tree = fsread.tree_fingerprint(
			root_fd
		)  # taken before reading, so a change mid-scan is seen next time
		state = _cache_value(app, tree, hook_names)
		if use_cache and state is not None and cache.get(f"{CACHE_PREFIX}{app}") == state:
			report["cache_hit"] = True
			return report

		names, notes = fsread.list_skill_dirs(root_fd)
		report["skipped"].extend((name, why) for name, why in (n.split(": ", 1) for n in notes))
		limit = get_skill_files_total_limit()
		deleted = deleted_dirs(app)
		for name in names:
			if name in deleted:
				report["deleted"].append(name)
				_logger().info("App %s: skills/%s was deleted by an administrator and is not recreated.", app, name)
				continue
			bundle = fsread.read_bundle(root_fd, name, limit)
			if bundle.container:
				report["containers"].append(name)
				_logger().info("App %s: skills/%s only holds skills in sub-folders; not imported.", app, name)
				continue
			if bundle.error:
				report["skipped"].append((name, bundle.error))
				continue
			if any(_same_name(name, declared) for declared in hook_names):
				# A huf_skills hook declares it: the hook wins. Not an error, so the app can still be
				# cached (the hook names are part of the cache key), but it is never silent.
				report["hook_wins"].append(name)
				_logger().info(
					"App %s: skills/%s not read, a huf_skills hook declares that skill.", app, name
				)
				continue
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
		gone = {name for name in deleted if name not in names}  # the folder went away: forget the mark
		if gone:
			_write_cache({_deleted_key(app, name): None for name in gone})
		if not report["skipped"]:
			report["cache"] = f"{CACHE_PREFIX}{app}"
			report["cache_value"] = _cache_value(app, tree, hook_names)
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
		"hook_wins": [],
		"deleted_kept": [],
		"containers": [],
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
		summary["hook_wins"].extend({"app": app, "skill": skill} for skill in report["hook_wins"])
		summary["deleted_kept"].extend({"app": app, "skill": skill} for skill in report["deleted"])
		summary["containers"].extend({"app": app, "skill": skill} for skill in report["containers"])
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
