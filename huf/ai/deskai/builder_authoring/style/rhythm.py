"""Which ground every section stands on: a masthead, a calm alternation, one loud middle, a dark closing."""

from __future__ import annotations

from typing import Any

from .families import Family

OPENINGS = ("hero", "page_header", "record_header")
STILL = ("collection", "rich_text", "record_body")  # long reading stays on paper
MAX_SAME = 2  # sections in a row on one ground


def tones(family: Family, sections: list[dict[str, Any]]) -> list[str]:
	"""A tone per section. A tone the author set is kept, and the sections around it adapt."""
	out: list[str] = []
	opening = next((s for s in sections if s["kind"] in OPENINGS), None) or {}
	first = opening.get("tone") or ("paper" if opening.get("kind") == "record_header" else family.opening)
	turn, loud = 0, first == "ink" and any(s["kind"] == "cta" for s in sections)
	for i, section in enumerate(sections):
		kind, before = section["kind"], sections[i - 1] if i else {}
		above = out[-1] if out else ""
		if section.get("tone"):
			tone = section["tone"]
		elif kind == "nav":
			tone = "paper" if opening.get("variant") == "full_bleed" else first
		elif kind in OPENINGS:
			tone = first
		elif kind == "cta":
			tone = "ink" if above != "ink" else "accent"
		elif kind == "footer":
			tone = "ink" if above != "ink" else "surface"
		elif before.get("kind") == kind or kind == "not_found":
			tone = above or "paper"
		elif kind == family.loud and not loud and above != "ink" and sections[i + 1 : i + 2] and sections[i + 1]["kind"] not in ("cta", "footer"):
			tone, loud = "ink", True
		else:
			tone = _calm(family, above, turn)
			if kind in STILL and out[-MAX_SAME:] != ["paper"] * MAX_SAME:
				tone = "paper"
			turn += 1
		out.append(tone)
	return out


def _calm(family: Family, above: str, turn: int) -> str:
	if len(family.grounds) == 2:  # strict alternation: always the other calm ground
		return "surface" if above == "paper" else "paper"
	tone = family.grounds[turn % len(family.grounds)]
	return "paper" if tone == above == "surface" else tone
