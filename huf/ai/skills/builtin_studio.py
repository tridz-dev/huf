"""App-shipped manifest and prompt sections for the ``huf_studio`` skill (registered via the ``huf_skills`` hook)."""

from __future__ import annotations

import os
import re
from functools import cache

from huf.ai.skills.importer import _parse_skill_manifest

SKILL_NAME = "huf_studio"
_SKILL_DIR = os.path.join(os.path.dirname(__file__), "builtin", "huf_studio")


def get_studio_skill_manifest() -> dict:
	manifest = _parse_skill_manifest(_SKILL_DIR)
	manifest["name"] = SKILL_NAME
	return manifest


@cache
def sections() -> dict[str, str]:
	"""``{heading: body}`` of the shipped SKILL.md; the fast DeskAI turn injects these by intent."""
	with open(os.path.join(_SKILL_DIR, "SKILL.md"), encoding="utf-8") as handle:
		text = handle.read()
	body = text.split("\n---\n", 1)[1]
	parts = re.split(r"^## (\w+)\s*$", body, flags=re.M)
	return {parts[i].lower(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}
