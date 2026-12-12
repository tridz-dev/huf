# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""The size limits a served skill must meet, shared by the publish rules and the MCP catalog.

``MAX_SERVED_FILES`` counts every file the endpoint lists for a skill, SKILL.md included, so a skill
with 512 supporting files (the most the form allows) is one over and can never be served. The save-time
rule and the serving code both call ``served_limit_problem``, so a skill cannot be published that the
endpoint would refuse.
"""

from __future__ import annotations

MAX_SERVED_FILES = 512  # SKILL.md included
MAX_SERVED_BYTES = 16 * 1024 * 1024


def served_limit_problem(file_count: int, total_bytes: int) -> str | None:
	"""Why a skill with ``file_count`` files (SKILL.md included) totalling ``total_bytes`` cannot be
	served, or None."""
	if file_count > MAX_SERVED_FILES:
		return (
			f"it has {file_count} files including SKILL.md; the most that can be served is "
			f"{MAX_SERVED_FILES}, so a skill may have at most {MAX_SERVED_FILES - 1} supporting files"
		)
	if total_bytes > MAX_SERVED_BYTES:
		return f"its files total {total_bytes} bytes; the most that can be served is {MAX_SERVED_BYTES}"
	return None
