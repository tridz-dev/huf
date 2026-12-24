"""Saved Huf sign-ins: one JSON file, readable only by the user, keyed by site."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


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
	path = config_path()
	path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
	path.parent.chmod(0o700)
	handle, name = tempfile.mkstemp(dir=path.parent, prefix=".credentials-")  # created with mode 0600
	try:
		with os.fdopen(handle, "w") as stream:
			json.dump({"sites": sites}, stream, indent=2)
		os.replace(name, path)
	except BaseException:
		os.unlink(name)
		raise


def save(site: str, credential: dict) -> None:
	_write({**load_all(), site: credential})


def forget(site: str) -> bool:
	sites = load_all()
	if site not in sites:
		return False
	del sites[site]
	_write(sites)
	return True
