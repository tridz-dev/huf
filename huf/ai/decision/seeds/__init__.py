"""Idempotent seed fixtures for the Decision Runtime.

Fixtures are data only. Catalog presets are disabled and carry no keys. The
demo policy and demo eval set are Draft rows. Loading is a no-op when the rows
already exist, so running migrate twice creates no duplicates.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SEED_DIR = Path(__file__).resolve().parent


def load_seed_json(name: str) -> dict[str, Any]:
	"""Read one fixture file from this package. `name` is a bare file name."""
	if "/" in name or name.startswith("."):
		raise ValueError("seed fixture names must be bare file names")
	with (SEED_DIR / name).open(encoding="utf-8") as handle:
		return json.load(handle)


def seed_catalog_entries() -> list[dict[str, Any]]:
	"""Return the seed CatalogEntry dicts (source='seed', enabled=False).

	Consumed by `huf.ai.decision.catalog.list_catalog()`. Returning dicts keeps
	this module free of a circular import on the catalog package.
	"""
	entries = load_seed_json("catalog_presets.json")["entries"]
	return [dict(entry, source="seed", enabled=False) for entry in entries]
