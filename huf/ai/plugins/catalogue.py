"""Curated plugin catalogue index and install-from-catalogue (T08-PR13).

A catalogue is a static ``_index.json`` (v2) listing signed, declarative
packages. This is a curated list, not a marketplace: no payments, ratings or
publisher onboarding.

Install pipeline: fetch index (SSRF-safe, host allowlisted, cached) -> revocation
check -> download archive (size cap) -> sha256 -> safe extract -> manifest/entry
match -> signature (PR12) -> declarative boundary (PR11) -> install (PR10).

Gated by the same flags as the plugin registry and integration packages; when
they are off, ``list_catalogue`` still works (read only) and installs are refused.

Site config (all optional):
  huf_plugin_catalogue_url            default index URL
  huf_plugin_catalogue_hosts          extra allowed hosts (list)
  huf_plugin_install_mode             require_signed | warn_unsigned (default) | allow_unsigned
  huf_plugin_trusted_publishers       {publisher_id: base64 Ed25519 public key}
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.utils import cint

from huf.ai.plugins import boundary
from huf.ai.plugins import integration_package as ip
from huf.ai.plugins import lifecycle as lc
from huf.ai.plugins import manifest as mf
from huf.ai.plugins import signing

INDEX_VERSION = 2
MAX_INDEX_BYTES = 1024 * 1024
MAX_ARCHIVE_BYTES = 20 * 1024 * 1024
CACHE_TTL = 3600
CACHE_PREFIX = "huf_plugin_catalogue:"
DEFAULT_HOSTS = ("github.com", "gitlab.com", "bitbucket.org", "raw.githubusercontent.com")
INSTALLABLE_TYPES = ("integration_package",)
ENTRY_REQUIRED = ("id", "type", "version", "archive_url", "sha256")
CONF_URL, CONF_HOSTS, CONF_MODE, CONF_PUBLISHERS = (
	"huf_plugin_catalogue_url",
	"huf_plugin_catalogue_hosts",
	"huf_plugin_install_mode",
	"huf_plugin_trusted_publishers",
)


class CatalogueError(frappe.ValidationError):
	"""The catalogue, an entry or a package is invalid or refused."""


# --------------------------------------------------------------------------- policy


def allowed_hosts() -> set[str]:
	extra = frappe.conf.get(CONF_HOSTS) or []
	if isinstance(extra, str):
		extra = [extra]
	return {h.lower() for h in (*DEFAULT_HOSTS, *extra) if isinstance(h, str) and h}


def check_url(url: str) -> str:
	"""https only, host on the allowlist, no credentials in the URL."""
	p = urlparse(url or "")
	if p.scheme != "https" or not p.hostname or p.username or p.password:
		raise CatalogueError(_("Catalogue URLs must be plain https URLs."))
	if p.hostname.lower() not in allowed_hosts():
		raise CatalogueError(_("Host {0} is not on the catalogue allowlist.").format(p.hostname))
	return url


def install_mode() -> str:
	mode = frappe.conf.get(CONF_MODE) or signing.DEFAULT_INSTALL_MODE
	return mode if mode in signing.INSTALL_MODES else signing.DEFAULT_INSTALL_MODE


def default_index_url() -> str | None:
	return frappe.conf.get(CONF_URL) or None


# --------------------------------------------------------------------------- fetching


def _get(url: str, max_bytes: int) -> bytes:
	"""GET through the SSRF-safe helper, no redirects, hard size cap."""
	from huf.ai.http_handler import _http_request

	check_url(url)
	try:
		resp = _http_request("GET", url, timeout=30, stream=True, allow_redirects=False)
	except ValueError as e:
		raise CatalogueError(str(e)) from e
	except Exception as e:
		raise CatalogueError(_("Could not fetch {0}: {1}").format(url, e)) from e
	try:
		if resp.status_code != 200:
			raise CatalogueError(_("Could not fetch {0}: HTTP {1}").format(url, resp.status_code))
		body = b""
		for chunk in resp.iter_content(65536):
			body += chunk
			if len(body) > max_bytes:
				raise CatalogueError(_("{0} is larger than the allowed size.").format(url))
		return body
	finally:
		from huf.ai.outbound.ssrf import _close_response

		_close_response(resp)


def _clean_list(value) -> list[str]:
	return [v for v in (value or []) if isinstance(v, str)] if isinstance(value, list) else []


def parse_index(raw: bytes | str | dict) -> dict:
	"""Validate a v2 index; invalid entries are dropped with a reason, never trusted."""
	try:
		data = raw if isinstance(raw, dict) else json.loads(raw)
	except ValueError as e:
		raise CatalogueError(_("The catalogue is not valid JSON.")) from e
	if not isinstance(data, dict) or data.get("index_version") != INDEX_VERSION:
		raise CatalogueError(_("Unsupported catalogue index (expected index_version {0}).").format(INDEX_VERSION))
	entries, rejected = [], []
	for item in data.get("plugins") or []:
		if not isinstance(item, dict):
			continue
		missing = [k for k in ENTRY_REQUIRED if not isinstance(item.get(k), str) or not item.get(k)]
		reason = None
		if missing:
			reason = "missing " + ", ".join(missing)
		elif item["type"] not in mf.PLUGIN_TYPES:
			reason = "unknown type"
		elif mf.parse_semver(item["version"]) is None:
			reason = "invalid version"
		elif len(item["sha256"]) != 64 or any(c not in "0123456789abcdef" for c in item["sha256"].lower()):
			reason = "invalid sha256"
		else:
			try:
				check_url(item["archive_url"])
			except CatalogueError as e:
				reason = str(e)
		if reason:
			rejected.append({"id": item.get("id"), "reason": reason})
			continue
		entries.append({
			**{k: item.get(k) for k in ("id", "type", "version", "huf_compat", "archive_url", "signature", "publisher", "summary")},
			"sha256": item["sha256"].lower(),
			"capabilities_required": item.get("capabilities_required") if isinstance(item.get("capabilities_required"), dict) else {},
		})
	rev = data.get("revoked") if isinstance(data.get("revoked"), dict) else {}
	return {
		"name": data.get("name") if isinstance(data.get("name"), str) else "",
		"plugins": entries,
		"rejected": rejected,
		"revoked": {k: _clean_list(rev.get(k)) for k in ("ids", "publishers", "sha256")},
	}


def fetch_index(url: str | None = None, force: bool = False) -> dict:
	url = check_url(url or default_index_url() or "")
	key = CACHE_PREFIX + hashlib.sha256(url.encode()).hexdigest()
	if not force and (cached := frappe.cache.get_value(key)):
		return cached
	index = parse_index(_get(url, MAX_INDEX_BYTES))
	index["url"] = url
	frappe.cache.set_value(key, index, expires_in_sec=CACHE_TTL)
	return index


def is_revoked(entry: dict, index: dict, publisher: str | None = None) -> bool:
	rev = index.get("revoked") or {}
	pubs = {p for p in (entry.get("publisher"), publisher) if p}
	return (
		entry["id"] in rev.get("ids", [])
		or entry["sha256"] in [s.lower() for s in rev.get("sha256", [])]
		or bool(pubs & set(rev.get("publishers", [])))
	)


# --------------------------------------------------------------------------- verification


def _key_lookup(index: dict):
	revoked = set((index.get("revoked") or {}).get("publishers", []))
	site = frappe.conf.get(CONF_PUBLISHERS) or {}

	def lookup(publisher_id: str) -> str | None:
		if publisher_id in revoked:
			return None
		return signing.core_key_lookup(publisher_id) or (site.get(publisher_id) if isinstance(site, dict) else None)

	return lookup


def _check_descriptors(package_dir: str, manifest: dict) -> None:
	"""Every descriptor base_url must sit inside the origins the package declares."""
	origins = (manifest.get("capabilities_required") or {}).get("network_origins") or []
	from pathlib import Path

	for desc in ip._read_descriptors(Path(package_dir)):
		if not boundary.origin_allowed(str(desc.get("base_url") or ""), origins):
			raise CatalogueError(
				_("base_url {0} is outside the package's declared network_origins.").format(desc.get("base_url"))
			)


def verify_package(package_dir: str, entry: dict, index: dict) -> dict:
	"""Checks on an extracted package; returns ``{manifest, verdict, decision}`` or raises."""
	manifest = mf.load(package_dir)
	if manifest.get("id") != entry["id"] or manifest.get("version") != entry["version"] or manifest.get("type") != entry["type"]:
		raise CatalogueError(_("The archive manifest does not match the catalogue entry."))
	block = manifest.get("signature")
	publisher = block.get("publisher") if isinstance(block, dict) else None
	if is_revoked(entry, index, publisher):
		raise CatalogueError(_("{0} has been revoked in the catalogue.").format(entry["id"]))
	files = signing.read_package_files(package_dir)
	result = signing.verify_manifest(files, manifest, _key_lookup(index))
	decision = signing.install_decision(result["verdict"], install_mode())
	if decision == signing.DECISION_REJECT:
		raise CatalogueError(_("Signature check failed: {0}").format(result["reason"]))
	violations = boundary.manifest_violations(manifest)
	for name, body in files.items():
		if name.endswith(".json") and name != signing.MANIFEST_NAME:
			try:
				violations += boundary.tool_data_violations(json.loads(body), name)
			except ValueError:
				pass
	if violations:
		raise CatalogueError("; ".join(violations))
	_check_descriptors(package_dir, manifest)
	return {"manifest": manifest, "verdict": result["verdict"], "decision": decision, "publisher": result["publisher"]}


# --------------------------------------------------------------------------- install


def install_entry(entry: dict, index: dict, approve_unsigned: bool = False) -> dict:
	if entry["type"] not in INSTALLABLE_TYPES:
		raise CatalogueError(_("Only integration packages can be installed from the catalogue."))
	if is_revoked(entry, index):
		raise CatalogueError(_("{0} has been revoked in the catalogue.").format(entry["id"]))
	if not lc.is_enabled() or not ip.is_enabled():
		raise CatalogueError(_("Plugin installs are disabled on this site."))
	if entry.get("huf_compat") and mf.satisfies(lc.running_huf_version(), entry["huf_compat"]) is False:
		raise CatalogueError(_("{0} is not compatible with this version of Huf.").format(entry["id"]))
	body = _get(entry["archive_url"], MAX_ARCHIVE_BYTES)
	if hashlib.sha256(body).hexdigest() != entry["sha256"]:
		raise CatalogueError(_("The downloaded archive does not match the catalogue hash."))
	from huf.ai.skills.importer import SkillImportError, safe_extract_zip

	tmp = tempfile.mkdtemp(prefix="huf-catalogue-")
	try:
		archive = os.path.join(tmp, "pkg.zip")
		with open(archive, "wb") as fh:
			fh.write(body)
		pkg = os.path.join(tmp, "pkg")
		os.mkdir(pkg)
		try:
			safe_extract_zip(archive, pkg)
		except SkillImportError as e:
			raise CatalogueError(str(e)) from e
		checked = verify_package(pkg, entry, index)
		if checked["decision"] == signing.DECISION_WARN and not cint(approve_unsigned):
			raise CatalogueError(_("This package is unsigned; confirm to install it anyway."))
		res = ip.install_package(pkg, source="catalogue", _catalogue_verified=True)
	finally:
		shutil.rmtree(tmp, ignore_errors=True)
	return {**res, "signature": checked["verdict"]}


# --------------------------------------------------------------------------- listing


def annotate(index: dict) -> list[dict]:
	"""Index entries plus per-site status: installed version, compat and revocation."""
	running = lc.running_huf_version()
	out = []
	for e in index["plugins"]:
		installed = frappe.db.get_value(lc.PLUGIN, e["id"], ["version", "status"], as_dict=True)
		compat = mf.satisfies(running, e["huf_compat"]) if e.get("huf_compat") else True
		out.append({
			**e,
			"revoked": is_revoked(e, index),
			"compatible": compat is not False,
			"installable": e["type"] in INSTALLABLE_TYPES,
			"installed_version": installed.version if installed else None,
			"installed_status": installed.status if installed else None,
		})
	return out


def legacy_skill_registry(repo_url: str, ref: str = "main", path: str = "_index.json") -> dict:
	"""Backward-compatible skill registry fetch, now through the SSRF-safe helper."""
	from huf.ai.skills.importer import (
		SkillImportError,
		_parse_repo_url,
		_validate_git_url,
	)

	_validate_git_url(repo_url, require_allowlist=True)
	owner, repo = _parse_repo_url(repo_url)
	raw_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{path.lstrip('/')}"
	try:
		return json.loads(_get(raw_url, MAX_INDEX_BYTES))
	except CatalogueError as e:
		raise SkillImportError(_("Could not fetch skill registry: {0}").format(str(e))) from e
	except ValueError as e:
		raise SkillImportError(_("Invalid registry JSON: {0}").format(str(e))) from e


# --------------------------------------------------------------------------- endpoints


def _require_admin() -> None:
	frappe.only_for("System Manager")


@frappe.whitelist(methods=["POST"])
def get_catalogue(url: str | None = None, refresh: int | str = 0) -> dict:
	_require_admin()
	if not (url or default_index_url()):
		return {"configured": False, "plugins": [], "install_mode": install_mode(), "installs_enabled": False}
	index = fetch_index(url, force=bool(cint(refresh)))
	return {
		"configured": True,
		"name": index["name"],
		"url": index["url"],
		"plugins": annotate(index),
		"rejected": index["rejected"],
		"install_mode": install_mode(),
		"installs_enabled": lc.is_enabled() and ip.is_enabled(),
	}


@frappe.whitelist(methods=["POST"])
def install_from_catalogue(plugin_id: str, url: str | None = None, approve_unsigned: int | str = 0) -> dict:
	_require_admin()
	index = fetch_index(url)
	entry = next((e for e in index["plugins"] if e["id"] == plugin_id), None)
	if not entry:
		raise CatalogueError(_("{0} is not in the catalogue.").format(plugin_id))
	return install_entry(entry, index, approve_unsigned=bool(cint(approve_unsigned)))
