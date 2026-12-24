"""Small private files in the user's home folder."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

_SAFE_NAME_RE = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}")


def safe_name(value: str) -> str:
	"""A single path component that is unique to ``value``."""
	if _SAFE_NAME_RE.fullmatch(value):
		return value
	cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", value)[:60]
	return f"{cleaned}-{hashlib.sha256(value.encode(errors='surrogatepass')).hexdigest()[:12]}"


def private_folder(path: Path) -> None:
	path.mkdir(parents=True, exist_ok=True, mode=0o700)
	path.chmod(0o700)


def write_private_json(path: Path, value: dict) -> None:
	"""Replace the file in one step, readable only by the user."""
	private_folder(path.parent)
	handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem[:40]}-")  # created with mode 0600
	try:
		with os.fdopen(handle, "w") as stream:
			json.dump(value, stream, indent=2)
		os.replace(name, path)
	except BaseException:
		os.unlink(name)
		raise
