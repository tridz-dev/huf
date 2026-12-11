"""Decision model catalog (contract 2.3).

``list_catalog()`` merges built-in entries, entries from the ``huf_decision_catalog`` hook of
installed apps and optional seed entries. Entries are data: vendors appear nowhere else in
code. The older ``(provider_brand, model_name)`` view is re-exported for existing consumers.
"""

from __future__ import annotations

from huf.ai.decision.catalog.entry import CatalogEntry, entry_from_dict
from huf.ai.decision.catalog.legacy import (
	_CATALOG,
	LegacyCatalogEntry,
	brand_default_base_url,
	get_entries,
	get_entry,
)

__all__ = ["CatalogEntry", "entry_from_dict", "get_catalog_entry", "list_catalog"]


def _log(message: str) -> None:
	try:
		import frappe

		frappe.log_error(message=message, title="Decision catalog entry skipped")
	except Exception:
		pass


def _hook_dicts() -> list[dict]:
	try:
		import frappe
		from frappe.utils import cstr

		apps = frappe.get_installed_apps()
	except Exception:
		return []
	import importlib

	seen: list[str] = []
	out: list[dict] = []
	for app in apps:
		try:
			paths = frappe.get_hooks("huf_decision_catalog", app_name=app) or []
		except Exception:
			continue
		for path in [paths] if isinstance(paths, str) else paths:
			if not isinstance(path, str) or path in seen:
				continue
			seen.append(path)
			try:
				module_path, attribute = path.rsplit(".", 1)
				out.extend(getattr(importlib.import_module(module_path), attribute)() or [])
			except Exception as exc:
				_log(f"hook {path}: {type(exc).__name__}")
	return out


def _seed_dicts() -> list[dict]:
	try:
		from huf.ai.decision.seeds import seed_catalog_entries
	except ImportError:
		return []
	try:
		return list(seed_catalog_entries() or [])
	except Exception as exc:
		_log(f"seed catalog: {type(exc).__name__}")
		return []


def list_catalog() -> list[CatalogEntry]:
	"""Built-in, then hook, then seed entries. Later sources never override an existing key. Never raises."""
	from huf.ai.decision.catalog.builtin import BUILTIN_ENTRIES

	result: dict[str, CatalogEntry] = {}
	sources = (("builtin", lambda: BUILTIN_ENTRIES), ("hook", _hook_dicts), ("seed", _seed_dicts))
	for source, load in sources:
		try:
			rows = load()
		except Exception as exc:
			_log(f"{source}: {type(exc).__name__}")
			continue
		for row in rows:
			try:
				entry = entry_from_dict(row, source=source)
			except Exception as exc:
				_log(f"{source} entry: {exc}")
				continue
			result.setdefault(entry.key, entry)
	return list(result.values())


def get_catalog_entry(key: str) -> CatalogEntry | None:
	return next((entry for entry in list_catalog() if entry.key == key), None)
