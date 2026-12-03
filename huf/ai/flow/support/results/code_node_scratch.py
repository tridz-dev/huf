# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Scratch-folder housekeeping for the ``code.run`` step."""

from __future__ import annotations

import os
import shutil
import time

#: A scratch folder older than this is a leftover (the step removes its own on every outcome).
SCRATCH_MAX_AGE_S = 24 * 3600


def purge_scratch(now_ts: float | None = None, max_age_s: int = SCRATCH_MAX_AGE_S) -> list[str]:
	"""Scheduler entry (daily): delete scratch folders older than a day (leftovers of a killed worker)."""
	from huf.ai.tools.code_execution import SCRATCH_SUBDIR, get_files_path

	base = os.path.join(get_files_path(is_private=True), SCRATCH_SUBDIR)
	if not os.path.isdir(base):
		return []
	cutoff = (now_ts or time.time()) - max_age_s
	removed = []
	for entry in os.scandir(base):
		try:
			if entry.is_dir(follow_symlinks=False) and entry.stat(follow_symlinks=False).st_mtime < cutoff:
				shutil.rmtree(entry.path, ignore_errors=True)
				removed.append(entry.name)
		except OSError:
			continue
	return removed
