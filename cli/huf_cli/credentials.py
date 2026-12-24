"""Saved Huf sign-ins: one JSON file, readable only by the user, keyed by site."""

from __future__ import annotations

import json
from pathlib import Path

from huf_cli.files import write_private_json


def config_path() -> Path:
	return Path.home() / ".config" / "huf" / "credentials.json"


def load_all() -> dict:
	path = config_path()
	try:
		if path.stat().st_mode & 0o077:
			path.chmod(0o600)
		sites = json.loads(path.read_text())["sites"]
	except (FileNotFoundError, ValueError, KeyError, TypeError):
		return {}
	return sites if isinstance(sites, dict) else {}


def _write(sites: dict) -> None:
	write_private_json(config_path(), {"sites": sites})


def save(site: str, credential: dict) -> None:
	_write({**load_all(), site: credential})


def forget(site: str) -> bool:
	sites = load_all()
	if site not in sites:
		return False
	del sites[site]
	_write(sites)
	return True
