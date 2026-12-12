"""Integration Package type (T08-PR10): ship an integration as data, no Python.

A package is a directory (an app's ``huf/integrations/<id>/`` or an unzipped ``.hufpkg``)::

	huf-plugin.json   manifest, ``type: integration_package``
	integration.json  descriptor (object or list of objects), see ``DESCRIPTOR_KEYS``
	spec.json         the OpenAPI document the descriptor points at

Installing runs the OpenAPI import pipeline non-interactively: parse and classify, then create
``HTTP Operation`` tools. Only ``read`` operations are created without confirmation; writes and
destructive operations get ``requires_confirmation=1``. The POST read allowlist is never applied
here, and a ``risk_overrides`` entry can only tighten unless the installing admin passes it in
``approved_overrides``. An ``HTTP Auth Profile`` stub is created **without a secret** (admin adds
it; the tools then report the profile has no secret) and an ``Integration Service`` row
(``is_builtin=0``) lists the integration in the credentials UI.

Security gate (until T08-PR11): everything is behind ``huf_plugin_registry_enabled`` AND
``huf_openapi_import_enabled`` and only a ``Trusted App`` source (an installed Frappe app) is
accepted. Upload / catalogue / git sources are refused.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.utils import cint

from huf.ai.plugins import boundary
from huf.ai.plugins import lifecycle as lc
from huf.ai.plugins import manifest as mf

DESCRIPTOR_FILE = "integration.json"
SOURCE_TAG_PREFIX = "plugin:"
SERVICE_PREFIX = "pkg_"
TRUSTED_SOURCES = ("app",)
DESCRIPTOR_KEYS = {
	"service", "title", "category", "description", "documentation_url",
	"openapi", "base_url", "auth_template", "include_operations", "risk_overrides",
}
AUTH_TEMPLATE_KEYS = {"scheme", "header_name", "query_param_name", "username"}
_SECRET_KEY_RE = re.compile(r"secret|password|passwd|token|api[_-]?key|credential|bearer", re.I)
_SERVICE_CATEGORIES = (
	"Communication", "Project Management", "Search", "Data Sources", "Finance", "Google",
	"Developer", "Cloud", "Media", "Other",
)


class IntegrationPackageError(frappe.ValidationError):
	"""The package is invalid or the install is refused."""


# --------------------------------------------------------------------------- gate


def tag_for(plugin_id: str) -> str:
	return f"{SOURCE_TAG_PREFIX}{plugin_id}"


def is_enabled() -> bool:
	from huf.ai.openapi_import.api import FLAG as OPENAPI_FLAG

	return bool(cint(frappe.conf.get(lc.FLAG))) and bool(cint(frappe.conf.get(OPENAPI_FLAG)))


def require_trusted_source(source: str) -> None:
	"""PR10 gate: refuse any source that is not an installed Frappe app until PR11 lands."""
	if source not in TRUSTED_SOURCES:
		frappe.throw(
			_("Installing integration packages from '{0}' is not enabled: only packages shipped in an installed app are accepted."
			).format(source),
			frappe.PermissionError,
		)


def _require_admin() -> None:
	frappe.only_for("System Manager")


# --------------------------------------------------------------------------- reading


def _inside(root: Path, rel: str) -> Path:
	root = root.resolve()
	path = (root / rel).resolve()
	if path != root and root not in path.parents:
		raise IntegrationPackageError(_("Package file '{0}' points outside the package").format(rel))
	return path


def _read_descriptors(package_dir: Path) -> list[dict]:
	path = _inside(package_dir, DESCRIPTOR_FILE)
	if not path.is_file():
		raise IntegrationPackageError(_("The package has no {0}").format(DESCRIPTOR_FILE))
	try:
		data = json.loads(path.read_text(encoding="utf-8"))
	except ValueError as e:
		raise IntegrationPackageError(_("{0} is not valid JSON").format(DESCRIPTOR_FILE)) from e
	items = data if isinstance(data, list) else [data]
	if not items or not all(isinstance(i, dict) for i in items):
		raise IntegrationPackageError(_("{0} must be an object or a list of objects").format(DESCRIPTOR_FILE))
	return items


def _find_secret_keys(value, path="") -> list[str]:
	"""Dotted paths of any key that looks like it carries a credential."""
	found = []
	if isinstance(value, dict):
		for k, v in value.items():
			here = f"{path}.{k}" if path else str(k)
			if _SECRET_KEY_RE.search(str(k)):
				found.append(here)
			found.extend(_find_secret_keys(v, here))
	elif isinstance(value, list):
		for i, v in enumerate(value):
			found.extend(_find_secret_keys(v, f"{path}[{i}]"))
	return found


def validate_descriptor(desc: dict) -> dict:
	"""Return a cleaned descriptor or raise IntegrationPackageError. Never accepts secrets."""
	if unknown := sorted(set(desc) - DESCRIPTOR_KEYS):
		raise IntegrationPackageError(_("Unknown descriptor key(s): {0}").format(", ".join(unknown)))
	auth = desc.get("auth_template") or {}
	if not isinstance(auth, dict):
		raise IntegrationPackageError(_("auth_template must be an object"))
	if extra := sorted(set(auth) - AUTH_TEMPLATE_KEYS):
		raise IntegrationPackageError(
			_("auth_template may only contain {0}; packages must not carry secrets (found {1})").format(
				", ".join(sorted(AUTH_TEMPLATE_KEYS)), ", ".join(extra)
			)
		)
	if hits := _find_secret_keys(desc):
		raise IntegrationPackageError(_("Packages must not contain secrets: {0}").format(", ".join(hits)))
	for key in ("service", "openapi", "base_url"):
		if not isinstance(desc.get(key), str) or not desc[key].strip():
			raise IntegrationPackageError(_("Descriptor field '{0}' is required").format(key))
	include = desc.get("include_operations")
	if include is not None and not (isinstance(include, list) and all(isinstance(i, str) for i in include)):
		raise IntegrationPackageError(_("include_operations must be a list of operation ids"))
	overrides = desc.get("risk_overrides") or {}
	if not isinstance(overrides, dict):
		raise IntegrationPackageError(_("risk_overrides must be an object"))
	return desc


def _slug(text: str) -> str:
	return re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_") or "api"


def _origin(base_url: str) -> str:
	p = urlparse(base_url)
	return f"{p.scheme}://{p.hostname}" + (f":{p.port}" if p.port else "")


# --------------------------------------------------------------------------- records


def _ensure_auth_profile(service: str, base_url: str, template: dict) -> str | None:
	"""Create a secret-less profile stub. An existing profile (possibly admin-edited) is left alone."""
	if not template:
		return None
	name = f"{service}-auth"
	if frappe.db.exists("HTTP Auth Profile", name):
		return name
	scheme = template.get("scheme") or "Bearer"
	doc = frappe.get_doc(
		{
			"doctype": "HTTP Auth Profile",
			"profile_name": name,
			"scheme": scheme,
			"base_url_origin": _origin(base_url),
			"header_name": template.get("header_name"),
			"query_param_name": template.get("query_param_name"),
			"username": template.get("username"),
		}
	)
	# Validation demands a secret; the stub deliberately has none (admin fills it in, then
	# normal validation applies on every later save).
	doc.flags.ignore_validate = True
	doc.insert(ignore_permissions=True)
	return doc.name


def _ensure_service(service: str, desc: dict, profile: str | None, auth: dict) -> str:
	if frappe.db.exists("Integration Service", service):
		return service
	category = desc.get("category") if desc.get("category") in _SERVICE_CATEGORIES else "Other"
	creds = []
	if profile:
		creds.append({"key": profile, "label": f"HTTP Auth Profile {profile} ({auth.get('scheme') or 'Bearer'})", "required": True, "secret": True})
	doc = frappe.get_doc(
		{
			"doctype": "Integration Service",
			"service_name": service,
			"category": category,
			"surface": "Integration",
			"description": (desc.get("description") or desc.get("title") or service)[:500],
			"documentation_url": desc.get("documentation_url"),
			"required_credentials": json.dumps(creds),
			"is_builtin": 0,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def _build_tools(desc: dict, package_dir: Path, plugin_id: str, service: str, profile, approved: dict, trust: str | None = None) -> tuple[list, list]:
	from huf.ai.app_seeding.loaders import _apply_seed_preserving_edits
	from huf.ai.openapi_import import api
	from huf.ai.openapi_import.classify import KINDS, classify
	from huf.ai.openapi_import.parser import MAX_SPEC_BYTES

	spec_path = _inside(package_dir, desc["openapi"])
	if not spec_path.is_file() or spec_path.stat().st_size > MAX_SPEC_BYTES:
		raise IntegrationPackageError(_("OpenAPI spec '{0}' is missing or too large").format(desc["openapi"]))
	_doc, ops = api._parse(spec_path.read_bytes())
	by_id = {op.operation_id: op for op in ops}
	include = desc.get("include_operations")
	selected = list(dict.fromkeys(include)) if include else list(by_id)
	if unknown := [s for s in selected if s not in by_id]:
		raise IntegrationPackageError(_("Unknown operation(s): {0}").format(", ".join(unknown[:10])))

	base_url = api._check_base_url(desc["base_url"])
	overrides = {k: v for k, v in (desc.get("risk_overrides") or {}).items() if v in KINDS}
	tag, prefix = tag_for(plugin_id), f"{service}__"
	results, skipped = [], []
	for op_id in selected:
		op = by_id[op_id]
		if reasons := api._unsupported_reasons(op):
			skipped.append({"operation_id": op_id, "reason": "; ".join(reasons)})
			continue
		name = f"{prefix}{op_id}"[:128]
		exists = frappe.db.exists("Agent Tool Function", name)
		if exists and frappe.db.get_value("Agent Tool Function", name, "source_app") != tag:
			raise IntegrationPackageError(_("A tool named {0} already exists and is not managed by this package").format(name))
		override = overrides.get(op_id)
		# Only an override the installing admin approved may loosen; the POST allowlist is
		# otherwise never applied non-interactively.
		kind = classify(op.to_dict(), risk_override=override, interactive=bool(override) and approved.get(op_id) == override)["kind"]
		data = api._tool_data(op, kind, tool_name=name, base_url=base_url, auth_profile=profile, import_name="")
		data["source_app"], data["service"] = tag, service
		data = boundary.harden_tool_data(data, trust)
		tool = frappe.get_doc("Agent Tool Function", name) if exists else frappe.new_doc("Agent Tool Function")
		_apply_seed_preserving_edits(tool, data)
		tool.tool_name = name
		tool.save(ignore_permissions=True) if exists else tool.insert(ignore_permissions=True)
		results.append({"operation_id": op_id, "tool": tool.name, "kind": kind})
	return results, skipped


def _record_extra_items(plugin_id: str, extras: list[tuple[str, str]]) -> None:
	"""Track the profile/service stubs so uninstall removes them (when unmodified)."""
	doc = frappe.get_doc(lc.PLUGIN, plugin_id)
	have = {(i.item_doctype, i.item_name) for i in doc.items}
	for dt, name in extras:
		if name and (dt, name) not in have and frappe.db.exists(dt, name):
			doc.append("items", {
				"item_doctype": dt, "item_name": name, "state": "Active",
				"recorded_modified": str(frappe.db.get_value(dt, name, "modified")),
			})
	doc.flags.ignore_permissions = True
	doc.save()


# --------------------------------------------------------------------------- public API


def install_package(package_dir, source: str = "app", approved_overrides: dict | None = None, *, _catalogue_verified: bool = False) -> dict:
	"""Install an integration package directory. Idempotent.

	``source="catalogue"`` is accepted only from ``plugins.catalogue`` after it verified hash,
	signature and boundary (``_catalogue_verified``); it installs as a Declarative plugin.
	"""
	if not (source == "catalogue" and _catalogue_verified):
		require_trusted_source(source)
	if not is_enabled():
		return {"skipped": "integration_packages_disabled"}
	package_dir = Path(package_dir)
	manifest = mf.load(str(package_dir))
	if manifest.get("type") != "integration_package":
		raise IntegrationPackageError(_("Manifest type must be integration_package"))
	if errors := lc.check_manifest(manifest):
		raise IntegrationPackageError("; ".join(f"{e['path'] or 'manifest'}: {e['message']}" for e in errors))
	descriptors = [validate_descriptor(d) for d in _read_descriptors(package_dir)]

	plugin_id = manifest["id"]
	trust = boundary.enforce_manifest(manifest, source, tag_for(plugin_id))
	tools, skipped, extras = [], [], []
	for desc in descriptors:
		service = SERVICE_PREFIX + _slug(desc["service"])
		auth = desc.get("auth_template") or {}
		profile = _ensure_auth_profile(service, desc["base_url"].rstrip("/"), auth)
		built, skip = _build_tools(desc, package_dir, plugin_id, service, profile, approved_overrides or {}, trust)
		tools += built
		skipped += skip
		extras += [("HTTP Auth Profile", profile), ("Integration Service", _ensure_service(service, desc, profile, auth))]
	res = lc.install(manifest, "catalogue" if source == "catalogue" else "app", tag_for(plugin_id), force=True)
	if "plugin_id" in res:
		_record_extra_items(plugin_id, extras)
	return {**res, "tools": tools, "skipped_ops": skipped}


def uninstall_package(plugin_id: str) -> dict:
	"""Unified uninstall: tools first, then the auth profile / service stubs (if unmodified)."""
	if not is_enabled():
		return {"skipped": "integration_packages_disabled"}
	doc = lc._plugin_or_throw(plugin_id)
	if doc.plugin_type != "integration_package":
		frappe.throw(_("{0} is not an integration package").format(plugin_id))
	doc.items.sort(key=lambda i: 1 if i.item_doctype in ("HTTP Auth Profile", "Integration Service") else 0)
	doc.flags.ignore_permissions = True
	doc.save()
	return lc.uninstall(plugin_id)


def install_from_app_dir(app: str, package_dir: Path) -> dict:
	"""Seed entry point: the package belongs to an installed Frappe app (Trusted App)."""
	return install_package(package_dir, source="app")


# --------------------------------------------------------------------------- endpoints


@frappe.whitelist()
def install_integration_package(file_url: str | None = None) -> dict:
	"""Install an uploaded ``.hufpkg``. Refused until the restricted trust boundary (PR11) ships."""
	_require_admin()
	if not is_enabled():
		frappe.throw(_("Integration packages are disabled on this site."), frappe.PermissionError)
	require_trusted_source("upload")
	raise NotImplementedError  # pragma: no cover - unreachable until PR11 lifts the gate


@frappe.whitelist(methods=["POST"])
def uninstall_integration_package(plugin_id: str) -> dict:
	_require_admin()
	return uninstall_package(plugin_id)


def package_dirs(huf_dir: Path) -> list[Path]:
	"""Package directories under ``<huf_dir>/integrations`` (one level, each with a manifest)."""
	root = Path(huf_dir) / "integrations"
	if not root.is_dir():
		return []
	return sorted(p for p in root.iterdir() if p.is_dir() and any((p / n).is_file() for n in mf.MANIFEST_FILENAMES if os.sep not in n))
