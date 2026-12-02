"""HUF Plugin registry and unified lifecycle (T08-PR9).

Wraps (never replaces) the existing seeding / skill-sync machinery: those still
create the records; this module records *what* a plugin created, enforces the
compat gate and dependencies, and gives install/uninstall/disable/enable one
shape for every plugin type.

Gated by site config ``huf_plugin_registry_enabled`` (default off). When off,
lifecycle entry points only log and change nothing.
"""

from __future__ import annotations

import hashlib
import json
import os
import re

import frappe
from frappe.utils import cint, now_datetime

from huf.ai.plugins import manifest as mf

PLUGIN = "HUF Plugin"
FLAG = "huf_plugin_registry_enabled"
HOOK = "huf_plugins"

# (doctype, provenance field) of records a plugin may have created.
TRACKED = (
	("Agent Tool Function", "source_app"),
	("Skill", "provider_app"),
	("HUF App", "source_app"),
	("Agent", "source_app"),
	("Agent Prompt", "source_app"),
	("Agent Trigger", "source_app"),
)
_RISKY_CAPS = ("network_origins", "doctypes_write", "secrets")
logger = frappe.logger("huf")


class PluginInstallError(frappe.ValidationError):
	"""Install refused (compat / validation)."""


def is_enabled() -> bool:
	return bool(cint(frappe.conf.get(FLAG)))


def _require_admin() -> None:
	frappe.only_for("System Manager")


def running_huf_version() -> str:
	"""Running huf version with the pre-release suffix dropped (1.0.0-beta.10 -> 1.0.0)."""
	import huf

	m = re.match(r"\d+\.\d+\.\d+", huf.__version__ or "")
	return m.group(0) if m else "0.0.0"


def _running_frappe_version() -> str | None:
	m = re.match(r"\d+\.\d+(\.\d+)?", frappe.__version__ or "")
	if not m:
		return None
	v = m.group(0)
	return v + ".0" if v.count(".") == 1 else v


def manifest_hash(manifest: dict) -> str:
	return hashlib.sha256(json.dumps(manifest, sort_keys=True, default=str).encode()).hexdigest()


def check_manifest(manifest: dict) -> list[dict]:
	"""Return validator errors (compat gate included) for a manifest."""
	issues = mf.validate(
		manifest,
		running_huf_version=running_huf_version(),
		running_frappe_version=_running_frappe_version(),
	)
	return [i for i in issues if i["level"] == "error"]


def _missing_dependencies(manifest: dict) -> list[str]:
	missing = []
	deps = manifest.get("depends_on") or {}
	for dep, rng in (deps.get("plugins") or {}).items():
		row = frappe.db.get_value(PLUGIN, dep, ["version", "status"], as_dict=True)
		if not row or row.status in ("Error", "Pending Approval"):
			missing.append(f"{dep} {rng} (not installed)")
		elif mf.satisfies(row.version or "", rng) is False:
			missing.append(f"{dep} {rng} (found {row.version})")
	for app in deps.get("frappe_apps") or []:
		if app not in frappe.get_installed_apps():
			missing.append(f"frappe app {app} (not installed)")
	return missing


def _needs_approval(manifest: dict, source: str) -> bool:
	if source == "app":  # installed Frappe app: the admin chose to bench get-app it
		return False
	req = manifest.get("capabilities_required") or {}
	return any(req.get(k) for k in _RISKY_CAPS)


def _collect_items(source_app: str | None) -> list[dict]:
	if not source_app:
		return []
	items = []
	for doctype, field in TRACKED:
		if not frappe.db.exists("DocType", doctype) or not frappe.db.has_column(doctype, field):
			continue
		for row in frappe.get_all(doctype, filters={field: source_app}, fields=["name", "modified"]):
			items.append(
				{"item_doctype": doctype, "item_name": row.name, "recorded_modified": str(row.modified), "state": "Active"}
			)
	return items


def _upsert(manifest: dict, source: str, source_app: str | None, status: str, message: str = "") -> "frappe.model.document.Document":
	pid = manifest["id"]
	doc = frappe.get_doc(PLUGIN, pid) if frappe.db.exists(PLUGIN, pid) else frappe.new_doc(PLUGIN)
	if doc.is_new():
		doc.plugin_id = pid
		doc.installed_by = frappe.session.user
		doc.installed_at = now_datetime()
	doc.plugin_type = manifest.get("type")
	doc.version = manifest.get("version")
	doc.source = source
	doc.source_app = source_app
	doc.manifest = json.dumps(manifest)
	doc.manifest_hash = manifest_hash(manifest)
	doc.status = status
	doc.status_message = message
	if not doc.granted_capabilities and status == "Installed":
		doc.granted_capabilities = json.dumps(manifest.get("capabilities_required") or {})
	doc.set("items", _collect_items(source_app))
	doc.flags.ignore_permissions = True
	doc.save()
	return doc


def _audit(plugin_id: str, action: str, detail: str = "") -> None:
	try:
		frappe.get_doc(
			{
				"doctype": "Comment",
				"comment_type": "Info",
				"reference_doctype": PLUGIN,
				"reference_name": plugin_id,
				"content": f"{action} by {frappe.session.user}. {detail}".strip(),
			}
		).insert(ignore_permissions=True)
	except Exception:
		logger.warning("huf plugin audit comment failed", exc_info=True)


def install(manifest: dict, source: str = "app", source_app: str | None = None, force: bool = False) -> dict:
	"""Register a plugin. Raises PluginInstallError when validation/compat fails."""
	if not (force or is_enabled()):
		logger.info("huf plugin registry disabled; skip install of %s", (manifest or {}).get("id"))
		return {"skipped": "registry_disabled"}
	errors = check_manifest(manifest)
	if errors:
		raise PluginInstallError("; ".join(f"{e['path'] or 'manifest'}: {e['message']}" for e in errors))
	missing = _missing_dependencies(manifest)
	if missing:
		doc = _upsert(manifest, source, source_app, "Error", "Missing dependencies: " + ", ".join(missing))
	elif _needs_approval(manifest, source):
		doc = _upsert(manifest, source, source_app, "Pending Approval", "Capability grant requires System Manager approval")
		doc.db_set("granted_capabilities", "{}")
	else:
		doc = _upsert(manifest, source, source_app, "Installed")
	_audit(doc.name, "install", f"status={doc.status}")
	return {"plugin_id": doc.name, "status": doc.status, "items": len(doc.items)}


def _set_enabled(doc, enabled: bool) -> None:
	for it in doc.items:
		if it.state != "Active" or not frappe.db.exists(it.item_doctype, it.item_name):
			continue
		if it.item_doctype == "Skill":
			frappe.db.set_value("Skill", it.item_name, "status", "Active" if enabled else "Disabled")
		elif it.item_doctype == "HUF App":
			frappe.db.set_value("HUF App", it.item_name, "enabled", 1 if enabled else 0)


def _plugin_or_throw(plugin_id: str):
	if not frappe.db.exists(PLUGIN, plugin_id):
		frappe.throw(f"Plugin {plugin_id} is not installed", frappe.DoesNotExistError)
	return frappe.get_doc(PLUGIN, plugin_id)


def disable(plugin_id: str) -> dict:
	"""Turn skills/apps off; data and tool rows are kept."""
	if not is_enabled():
		return {"skipped": "registry_disabled"}
	doc = _plugin_or_throw(plugin_id)
	_set_enabled(doc, False)
	doc.db_set({"status": "Disabled", "status_message": ""})
	_audit(plugin_id, "disable")
	return {"plugin_id": plugin_id, "status": "Disabled"}


def enable(plugin_id: str) -> dict:
	if not is_enabled():
		return {"skipped": "registry_disabled"}
	doc = _plugin_or_throw(plugin_id)
	if doc.status == "Pending Approval":
		frappe.throw("Capabilities must be approved before enabling", frappe.ValidationError)
	if doc.status == "Error":
		frappe.throw("Plugin is in Error state; fix it (dependencies/compat) and re-sync before enabling", frappe.ValidationError)
	if check_manifest(json.loads(doc.manifest or "{}")):
		frappe.throw("Plugin is no longer compatible with this site", frappe.ValidationError)
	_set_enabled(doc, True)
	doc.db_set({"status": "Installed", "status_message": ""})
	_audit(plugin_id, "enable")
	return {"plugin_id": plugin_id, "status": "Installed"}


def approve_capabilities(plugin_id: str) -> dict:
	doc = _plugin_or_throw(plugin_id)
	if doc.status != "Pending Approval":
		return {"plugin_id": plugin_id, "status": doc.status}
	doc.db_set(
		{"granted_capabilities": json.dumps(json.loads(doc.manifest).get("capabilities_required") or {}),
		 "status": "Installed", "status_message": ""}
	)
	_audit(plugin_id, "approve capabilities")
	return {"plugin_id": plugin_id, "status": "Installed"}


def uninstall(plugin_id: str) -> dict:
	"""Remove recorded items that admins have not modified; list the rest as orphaned."""
	if not is_enabled():
		return {"skipped": "registry_disabled"}
	doc = _plugin_or_throw(plugin_id)
	removed, orphaned = [], []
	for it in list(doc.items):
		if not frappe.db.exists(it.item_doctype, it.item_name):
			continue
		current = str(frappe.db.get_value(it.item_doctype, it.item_name, "modified"))
		if current != it.recorded_modified:
			it.state = "Orphaned"
			orphaned.append(f"{it.item_doctype}:{it.item_name}")
		else:
			frappe.delete_doc(it.item_doctype, it.item_name, ignore_permissions=True, force=True)
			removed.append(f"{it.item_doctype}:{it.item_name}")
	if orphaned:
		doc.set("items", [i for i in doc.items if i.state == "Orphaned"])
		doc.status = "Disabled"
		doc.status_message = "Uninstalled; modified records left orphaned: " + ", ".join(orphaned)
		doc.flags.ignore_permissions = True
		doc.save()
	else:
		frappe.delete_doc(PLUGIN, plugin_id, ignore_permissions=True, force=True)
	_audit(plugin_id, "uninstall", f"removed={len(removed)} orphaned={len(orphaned)}")
	return {"plugin_id": plugin_id, "removed": removed, "orphaned": orphaned}


def _app_manifest(app: str) -> tuple[dict, str] | None:
	"""Manifest for an installed app: hook-declared path, else synthesised seed dir."""
	try:
		app_path = frappe.get_app_path(app)
	except Exception:
		return None
	for rel in frappe.get_hooks(HOOK, app_name=app) or []:
		for base in (app_path, os.path.dirname(app_path)):
			cand = os.path.normpath(os.path.join(base, rel))
			if not cand.startswith(os.path.normpath(base) + os.sep):
				continue  # path traversal out of the app
			if os.path.isfile(cand):
				return mf.load(cand), cand
	for base in (app_path, os.path.dirname(app_path)):
		if os.path.isdir(os.path.join(base, "huf")):
			try:
				data = mf.synthesize_manifest(base)
				data["id"] = f"local.{mf._slug(app)}"
				data["name"] = app
				return data, base
			except Exception:
				continue
	return None


def sync_app_plugins(app_name: str | None = None, force: bool = False, **_) -> dict:
	"""Register plugins for installed apps (after_app_install / after_migrate). Idempotent."""
	if not (force or is_enabled()):
		logger.info("huf plugin registry disabled; sync skipped")
		return {"skipped": "registry_disabled"}
	apps = [app_name] if app_name else [a for a in frappe.get_installed_apps() if a != "huf"]
	result = {"installed": [], "errors": []}
	for app in apps:
		try:
			found = _app_manifest(app)
			if not found:
				continue
			manifest, _path = found
			manifest.setdefault("type", "frappe_app")
			try:
				res = install(manifest, "app", app, force=force)
				result["installed"].append(res.get("plugin_id"))
			except PluginInstallError as e:
				frappe.db.rollback()
				_upsert(manifest, "app", app, "Error", str(e)[:500])
				result["errors"].append({"app": app, "error": str(e)})
			frappe.db.commit()
		except Exception as e:
			frappe.db.rollback()
			result["errors"].append({"app": app, "error": str(e)})
			frappe.log_error(title="HUF Plugin Sync", message=f"{app}: {e}")
	return result


def on_app_uninstalled(app_name: str) -> None:
	"""after_app_uninstall: run the unified uninstall for plugins of that app."""
	if not is_enabled():
		return
	try:
		for pid in frappe.get_all(PLUGIN, filters={"source_app": app_name}, pluck="name"):
			uninstall(pid)
		frappe.db.commit()
	except Exception as e:
		frappe.log_error(title="HUF Plugin Sync", message=f"uninstall hook for {app_name}: {e}")


@frappe.whitelist()
def install_app_plugin(app: str) -> dict:
	_require_admin()
	return sync_app_plugins(app)


@frappe.whitelist(methods=["POST"])
def uninstall_plugin(plugin_id: str) -> dict:
	_require_admin()
	return uninstall(plugin_id)


@frappe.whitelist(methods=["POST"])
def disable_plugin(plugin_id: str) -> dict:
	_require_admin()
	return disable(plugin_id)


@frappe.whitelist(methods=["POST"])
def enable_plugin(plugin_id: str) -> dict:
	_require_admin()
	return enable(plugin_id)


@frappe.whitelist(methods=["POST"])
def approve_plugin_capabilities(plugin_id: str) -> dict:
	_require_admin()
	return approve_capabilities(plugin_id)
