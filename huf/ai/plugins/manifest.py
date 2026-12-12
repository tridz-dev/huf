"""HUF plugin manifest: load, validate and synthesise ``huf-plugin.json``.

Pure Python (no Frappe import at module level) so it can run in CI or a
plain interpreter. ``validate`` returns structured issues, never raises on
bad manifests.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

MANIFEST_VERSION = 1
PLUGIN_TYPES = ("skill", "integration_package", "frappe_app")
MANIFEST_FILENAMES = ("huf-plugin.json", "plugin.json", os.path.join("huf", "plugin.json"))

KNOWN_KEYS = {
	"manifest_version", "id", "type", "name", "version", "description", "author", "license",
	"homepage", "huf_compat", "frappe_compat", "depends_on", "capabilities_required",
	"provides", "hooks", "signature",
}
_ID_RE = re.compile(r"^[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*)+$")
_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$", re.ASCII)
_PROVIDES = ("tools", "skills", "prompts", "knowledge", "agents", "apps", "flows")
_CAP_LISTS = ("capabilities", "network_origins", "doctypes_read", "doctypes_write", "secrets")


def _issue(level: str, code: str, path: str, message: str) -> dict:
	return {"level": level, "code": code, "path": path, "message": message}


def parse_semver(value: str) -> tuple | None:
	"""Return a comparable tuple or None. Pre-releases sort before releases."""
	m = _SEMVER_RE.match((value or "").strip()) if isinstance(value, str) else None
	if not m:
		return None
	pre = m.group(4)
	if pre is None:
		pre_key: tuple = (1,)
	else:
		pre_key = (0, *[(0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split(".")])
	return (int(m.group(1)), int(m.group(2)), int(m.group(3)), pre_key)


_OPS = {
	">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b,
	"<": lambda a, b: a < b, "==": lambda a, b: a == b, "=": lambda a, b: a == b,
}


def parse_range(spec: str) -> list[tuple[str, tuple]] | None:
	"""Parse ``">=1.0.0 <2.0.0"`` into [(op, version)]. None when invalid."""
	if not isinstance(spec, str) or not spec.strip():
		return None
	out = []
	for part in re.findall(r"(>=|<=|==|=|>|<)?\s*([^\s<>=]+)", spec.strip().replace(", ", " ").replace(",", " ")):
		op, ver = part[0] or "==", parse_semver(part[1])
		if ver is None:
			return None
		out.append((op, ver))
	return out or None


def satisfies(version: str, spec: str) -> bool | None:
	"""True/False if ``version`` is within ``spec``; None if either is unparsable."""
	v, rng = parse_semver(version), parse_range(spec)
	if v is None or rng is None:
		return None
	return all(_OPS[op](v, bound) for op, bound in rng)


def load(path: str) -> dict:
	"""Load a manifest from a file, or from a plugin directory."""
	if os.path.isdir(path):
		for name in MANIFEST_FILENAMES:
			cand = os.path.join(path, name)
			if os.path.isfile(cand):
				path = cand
				break
		else:
			raise FileNotFoundError(f"No manifest found in {path}")
	with open(path, encoding="utf-8") as f:
		data = json.load(f)
	if not isinstance(data, dict):
		raise ValueError("Manifest must be a JSON object")
	return data


def _known_capabilities() -> set[str] | None:
	try:
		from huf.permissions import CAPABILITIES

		return set(CAPABILITIES)
	except Exception:
		return None


def _check_str_list(value: Any, path: str, issues: list) -> None:
	if not isinstance(value, list) or not all(isinstance(x, str) and x for x in value):
		issues.append(_issue("error", "bad_type", path, "must be a list of non-empty strings"))


def validate(
	manifest: Any,
	*,
	running_huf_version: str | None = None,
	running_frappe_version: str | None = None,
	known_ids: set[str] | None = None,
	capabilities: set[str] | None = None,
) -> list[dict]:
	"""Return structured issues ({level, code, path, message}); empty = clean.

	known_ids: other plugin ids already seen (collision check).
	"""
	issues: list[dict] = []
	if not isinstance(manifest, dict):
		return [_issue("error", "bad_type", "", "manifest must be an object")]
	m = manifest

	for key in m:
		if key not in KNOWN_KEYS:
			issues.append(_issue("warning", "unknown_key", key, f"unknown key '{key}' ignored"))

	if m.get("manifest_version") != MANIFEST_VERSION:
		issues.append(_issue("error", "manifest_version", "manifest_version", f"must be {MANIFEST_VERSION}"))
	for req in ("id", "type", "name", "version"):
		if req not in m:
			issues.append(_issue("error", "missing", req, f"'{req}' is required"))

	pid = m.get("id")
	if pid is not None:
		if not isinstance(pid, str) or not _ID_RE.match(pid):
			issues.append(_issue("error", "bad_id", "id", "must be a reverse-dns slug like 'com.acme.crm'"))
		elif known_ids and pid in known_ids:
			issues.append(_issue("error", "id_collision", "id", f"plugin id '{pid}' already in use"))
	if "type" in m and m["type"] not in PLUGIN_TYPES:
		issues.append(_issue("error", "bad_type_value", "type", f"must be one of {', '.join(PLUGIN_TYPES)}"))
	if "name" in m and (not isinstance(m["name"], str) or not m["name"].strip()):
		issues.append(_issue("error", "bad_name", "name", "must be a non-empty string"))
	if "version" in m and parse_semver(m["version"]) is None:
		issues.append(_issue("error", "bad_version", "version", "must be semver (x.y.z)"))
	for key in ("description", "author", "license", "homepage"):
		if key in m and not isinstance(m[key], str):
			issues.append(_issue("error", "bad_type", key, "must be a string"))

	for key, running in (("huf_compat", running_huf_version), ("frappe_compat", running_frappe_version)):
		if key not in m:
			continue
		if parse_range(m[key]) is None:
			issues.append(_issue("error", "bad_range", key, "invalid version range, e.g. '>=1.0.0 <2.0.0'"))
		elif running and satisfies(running, m[key]) is False:
			issues.append(_issue("error", "incompatible", key, f"running version {running} not in '{m[key]}'"))

	deps = m.get("depends_on")
	if deps is not None:
		if not isinstance(deps, dict):
			issues.append(_issue("error", "bad_type", "depends_on", "must be an object"))
		else:
			plugs = deps.get("plugins", {})
			if not isinstance(plugs, dict):
				issues.append(_issue("error", "bad_type", "depends_on.plugins", "must map plugin id to range"))
			else:
				for dep, rng in plugs.items():
					if dep == pid:
						issues.append(_issue("error", "self_dependency", f"depends_on.plugins.{dep}", "plugin depends on itself"))
					if not isinstance(dep, str) or not _ID_RE.match(dep):
						issues.append(_issue("error", "bad_id", f"depends_on.plugins.{dep}", "invalid plugin id"))
					if parse_range(rng) is None:
						issues.append(_issue("error", "bad_range", f"depends_on.plugins.{dep}", "invalid version range"))
			for k in ("frappe_apps", "python_packages"):
				if k in deps:
					_check_str_list(deps[k], f"depends_on.{k}", issues)

	req = m.get("capabilities_required")
	if req is not None:
		if not isinstance(req, dict):
			issues.append(_issue("error", "bad_type", "capabilities_required", "must be an object"))
		else:
			for k in _CAP_LISTS:
				if k in req:
					_check_str_list(req[k], f"capabilities_required.{k}", issues)
			known = capabilities if capabilities is not None else _known_capabilities()
			caps = req.get("capabilities")
			if known is not None and isinstance(caps, list):
				for c in caps:
					if isinstance(c, str) and c not in known:
						issues.append(_issue("error", "unknown_capability", "capabilities_required.capabilities", f"unknown capability '{c}'"))

	prov = m.get("provides")
	if prov is not None:
		if not isinstance(prov, dict):
			issues.append(_issue("error", "bad_type", "provides", "must be an object"))
		else:
			for k, v in prov.items():
				if k not in _PROVIDES:
					issues.append(_issue("warning", "unknown_key", f"provides.{k}", f"unknown provides kind '{k}'"))
				else:
					_check_str_list(v, f"provides.{k}", issues)
			if m.get("type") == "integration_package" and prov.get("apps"):
				issues.append(_issue("error", "python_not_allowed", "provides.apps", "integration_package must be declarative (no apps)"))

	hooks = m.get("hooks")
	if hooks is not None:
		if not isinstance(hooks, dict):
			issues.append(_issue("error", "bad_type", "hooks", "must be an object"))
		else:
			for k, v in hooks.items():
				if k not in ("on_install", "on_uninstall"):
					issues.append(_issue("warning", "unknown_key", f"hooks.{k}", f"unknown hook '{k}'"))
					continue
				_check_str_list(v, f"hooks.{k}", issues)
				if isinstance(v, list) and m.get("type") != "frappe_app":
					for step in v:
						if isinstance(step, str) and "." in step:
							issues.append(_issue("error", "function_path_not_allowed", f"hooks.{k}", "function paths only allowed for frappe_app; use declarative step ids"))
							break

	if "signature" in m and not isinstance(m["signature"], dict):
		issues.append(_issue("error", "bad_type", "signature", "must be an object"))
	return issues


def has_errors(issues: list[dict]) -> bool:
	return any(i["level"] == "error" for i in issues)


# ---- back-compat synthesis -------------------------------------------------

def _slug(s: str) -> str:
	return re.sub(r"[^a-z0-9-]+", "-", str(s).lower()).strip("-") or "unnamed"


def _read_frontmatter(path: str) -> dict:
	import yaml

	with open(path, encoding="utf-8") as f:
		text = f.read()
	if not text.startswith("---"):
		return {}
	parts = text.split("---", 2)
	if len(parts) < 3:
		return {}
	data = yaml.safe_load(parts[1]) or {}
	return data if isinstance(data, dict) else {}


def synthesize_manifest(path: str) -> dict:
	"""Build a manifest from a legacy SKILL.md dir or a seed dir (huf/{tools,agents,...})."""
	path = os.path.abspath(path)
	skill_md = os.path.join(path, "SKILL.md")
	if os.path.isfile(skill_md):
		fm = _read_frontmatter(skill_md)
		name = str(fm.get("name") or os.path.basename(path))
		return {
			"manifest_version": 1,
			"id": f"local.{_slug(name)}",
			"type": "skill",
			"name": str(fm.get("title") or name),
			"version": str(fm.get("version") or "0.0.0"),
			"description": str(fm.get("description") or "").strip(),
			"provides": {"skills": [name]},
		}
	seed = path if os.path.basename(path) == "huf" else os.path.join(path, "huf")
	if os.path.isdir(seed):
		app = os.path.basename(os.path.dirname(seed)) or "app"
		provides = {}
		for kind in ("tools", "skills", "agents", "flows", "knowledge", "prompts"):
			d = os.path.join(seed, kind)
			if os.path.isdir(d):
				provides[kind] = sorted(os.path.splitext(f)[0] for f in os.listdir(d) if not f.startswith("."))
		return {
			"manifest_version": 1,
			"id": f"local.{_slug(app)}",
			"type": "frappe_app",
			"name": app,
			"version": "0.0.0",
			"provides": {k: v for k, v in provides.items() if v},
		}
	raise FileNotFoundError(f"No manifest, SKILL.md or huf/ seed dir under {path}")


def load_or_synthesize(path: str) -> tuple[dict, bool]:
	"""Return (manifest, synthesised)."""
	try:
		return load(path), False
	except FileNotFoundError:
		if os.path.isfile(path):
			raise
		return synthesize_manifest(path), True
