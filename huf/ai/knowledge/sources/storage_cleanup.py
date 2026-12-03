"""Helpers that fully remove a knowledge source's on-disk index (chunk text included)."""

import os
import shutil


def remove_path(path: str | None) -> bool:
	"""Delete a file or directory tree. Returns True when something was removed."""
	if not path or not os.path.lexists(path):
		return False
	if os.path.isdir(path) and not os.path.islink(path):
		shutil.rmtree(path)
	else:
		os.remove(path)
	return True


def remove_sqlite_files(db_path: str | None) -> bool:
	"""Delete a SQLite database plus its WAL/SHM/journal side files."""
	removed = False
	for suffix in ("", "-wal", "-shm", "-journal"):
		removed = remove_path(f"{db_path}{suffix}" if db_path else None) or removed
	return removed


def destroy_paths(backend, *paths: str | None) -> None:
	"""Remove a local backend's paths and reset its handle so it cannot be reused."""
	for path in paths:
		remove_path(path)
	backend.collection = None
	backend._initialized = False
