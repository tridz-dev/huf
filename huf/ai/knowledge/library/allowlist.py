"""Admin allowlist read fresh from the site config files (frappe.conf is cached per worker process)."""

import json
import os

import frappe
from frappe.utils import get_bench_path

KEY = "huf_knowledge_allowed_hosts"
_cache: dict[str, tuple[tuple, list]] = {}


def _read(path: str) -> dict:
	try:
		with open(path) as fh:
			data = json.load(fh)
		return data if isinstance(data, dict) else {}
	except (OSError, ValueError):
		return {}


def fresh_allowed_hosts() -> list:
	"""Allowlist entries from common_site_config.json and site_config.json (site wins); [] when unreadable."""
	try:
		site_file = frappe.get_site_path("site_config.json")
		common_file = os.path.join(get_bench_path(), "sites", "common_site_config.json")
	except Exception:  # noqa: BLE001 -- no bound site
		return []
	try:
		stamp = tuple(os.stat(p).st_mtime_ns if os.path.exists(p) else 0 for p in (common_file, site_file))
	except OSError:
		return []
	hit = _cache.get(site_file)
	if hit and hit[0] == stamp:
		return hit[1]
	merged = {**_read(common_file), **_read(site_file)}
	raw = merged.get(KEY) or []
	if isinstance(raw, str):
		raw = [h for h in raw.replace(",", " ").split() if h]
	value = list(raw) if isinstance(raw, (list, tuple)) else []  # noqa: UP038
	_cache[site_file] = (stamp, value)
	return value
