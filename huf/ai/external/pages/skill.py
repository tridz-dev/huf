# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""App-shipped manifest for the ``huf_page_authoring`` skill (registered via the ``huf_skills`` hook).

The skill and the ``huf_page_guide`` MCP tool carry the same text: the hand-written cards come from the shipped
SKILL.md and the archetype, section and block lists are generated from the engine's registries.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

from huf.ai.skills.importer import _parse_skill_manifest

SKILL_NAME = "huf_page_authoring"
_SKILL_DIR = Path(__file__).resolve().parents[2] / "skills" / "builtin" / SKILL_NAME


@cache
def sections() -> dict[str, str]:
	"""``{heading: body}`` of the shipped SKILL.md, headings in lower case."""
	body = (_SKILL_DIR / "SKILL.md").read_text(encoding="utf-8").split("\n---\n", 1)[1]
	parts = re.split(r"^## (.+?)\s*$", body, flags=re.M)
	return {parts[i].lower(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


def get_page_authoring_skill_manifest() -> dict:
	from huf.ai.external.pages import guide

	manifest = _parse_skill_manifest(str(_SKILL_DIR))
	manifest["name"] = SKILL_NAME
	manifest["instructions"] = manifest["instructions"].rstrip() + "\n\n" + guide.reference()
	return manifest
