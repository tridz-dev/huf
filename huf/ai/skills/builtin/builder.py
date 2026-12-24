"""App-shipped manifest and prompt sections for the ``huf_builder`` skill (registered via the ``huf_skills`` hook)."""

from __future__ import annotations

import os
import re
from functools import cache

from huf.ai.skills.importer import _parse_skill_manifest

SKILL_NAME = "huf_builder"
_SKILL_DIR = os.path.join(os.path.dirname(__file__), SKILL_NAME)


def get_builder_skill_manifest() -> dict:
	manifest = _parse_skill_manifest(_SKILL_DIR)
	manifest["name"] = SKILL_NAME
	return manifest


@cache
def sections() -> dict[str, str]:
	"""``{heading: body}`` of the shipped SKILL.md. A heading must be one word, or it stays in the section above."""
	with open(os.path.join(_SKILL_DIR, "SKILL.md"), encoding="utf-8") as handle:
		body = handle.read().split("\n---\n", 1)[1]
	parts = re.split(r"^## (\w+)\s*$", body, flags=re.M)
	return {parts[i].lower(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}
