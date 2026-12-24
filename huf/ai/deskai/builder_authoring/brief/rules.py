"""Judges a checked plan against its brief. An error is a broken promise of the brief; a finding is advice.

Every rule can be overruled in ``brief.allow`` with a reason, because the user's wish comes before a design rule.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from itertools import pairwise
from typing import Any

from huf.ai.deskai.builder_authoring.brief.plan import ANCHORS, CHROME, CLOSINGS, OPENINGS, signature
from huf.ai.deskai.builder_authoring.style import families
from huf.ai.deskai.builder_authoring.style.rhythm import OPENINGS as TITLES
from huf.ai.deskai.quality.checks import finding

# sections between the opening and the footer; a list in several groups counts once
BUDGET = {"landing": 7, "pricing": 6, "about": 7, "contact": 5, "listing": 4, "detail": 6, "article": 4, "simple": 4}
ERRORS = ("competing_actions", "hero_incomplete", "section_budget", "unbacked_proof")
ADVICE = (
	"text_budget", "no_purpose", "no_next_step", "scattered_opening", "unanchored_opening", "same_shape", "unproven_claim",
	"strong_bands", "style_mismatch", "many_actions",
)  # fmt: skip
RULES = (*ERRORS, *ADVICE)
# characters that still read at a glance; the slots themselves take more
TEXT = {
	"hero.heading": 60, "hero.lead": 170, "page_header.heading": 56, "page_header.lead": 180, "heading": 48, "lead": 170,
	"items.title": 44, "items.body": 150, "faq.items.answer": 320, "tiers.summary": 120, "cta.heading": 64, "cta.body": 150,
	"statement.text": 170, "label": 24,
}  # fmt: skip
CLAIM = re.compile(
	r"\btrusted by\b|\b(?:number one|no\. ?1|#1)\b|\baward[- ]winning\b|\b(?:the best|the leading|market leader|top[- ]rated|world[- ]class)\b"
	r"|\b\d[\d,.]*\s?(?:\+|k|m)?\+?\s+(?:happy |satisfied )?(?:customers|clients|users|companies|families|patients|guests|teams)\b|\b\d{2,3}(?:\.\d+)?\s?% (?:satisf|of (?:customers|clients|users))",
	re.I,
)


def review(plan: Mapping[str, Any], brief: Mapping[str, Any], ctx: Any, where: Any) -> list[dict[str, str]]:
	"""Findings of the plan; errors go to ``ctx``. ``where(section)`` names a section as the author wrote it."""
	sections, allowed, out = plan["sections"], brief["allow"], []
	for rule, section, message, fix in (*_errors(plan, brief), *_advice(plan, brief)):
		if rule in allowed:
			continue
		path = where(section) if section else "sections"
		if rule in ERRORS:
			ctx.error(path, rule, message, f'{fix} If the user wants it so: brief.allow {{"{rule}": "why"}}.')
		else:
			out.append(finding(rule, path, message, fix))
	_check_messages(sections, brief, ctx)
	return out


def _check_messages(sections: list[dict], brief: Mapping[str, Any], ctx: Any) -> None:
	names = {s["id"] for s in sections} | {s["kind"] for s in sections}
	for i, row in enumerate(brief["know"]):
		if row["in"] and row["in"] not in names and row["in"].replace("-", "_") not in names:
			ctx.error(
				f"brief.know[{i}].in", "message_without_section", f"No {row['in']!r} section carries this message.",
				"Add that section, point to another one, or drop the message.", sorted(names - {"nav", "footer"}),
			)  # fmt: skip


def body_of(sections: list[dict]) -> list[dict]:
	return [s for s in sections if s["kind"] not in ("nav", "footer", "not_found", *TITLES)]


def _primary(section: Mapping[str, Any]) -> dict | None:
	if section["kind"] in ("nav", "footer"):
		return section.get("action")
	return (section.get("actions") or [None])[0] if section["kind"] in (*OPENINGS, "record_header", "cta") else None


Row = tuple[str, dict | None, str, str]


def _errors(plan: Mapping[str, Any], brief: Mapping[str, Any]) -> Iterator[Row]:
	sections, kind = plan["sections"], plan["archetype"]
	do = brief.get("do") or next((link for s in sections if (link := _primary(s))), None)
	for section in sections:
		link = _primary(section)
		if link and do and link["href"] != do["href"]:
			yield (
				"competing_actions", section,
				f"The main action here is {link['label']!r}, but the page is about {do['label']!r}. Two main actions halve both.",
				"Leave the action out and Huf adds the main one, or make this the second link.",
			)  # fmt: skip
	opening = next((s for s in sections if s["kind"] in OPENINGS), None)
	if opening and opening["kind"] == "hero" and not opening.get("lead"):
		yield (
			"hero_incomplete", opening, "The first screen says what this is but not for whom or why.",
			"Add lead: one sentence that supports the heading.",
		)  # fmt: skip
	body = body_of(sections)
	groups = [s for i, s in enumerate(body) if not i or body[i - 1]["kind"] != s["kind"]]
	most = BUDGET.get(kind or "", 7)
	if len(groups) > most:
		yield (
			"section_budget", None, f"{len(groups)} sections; a {kind} page holds {most} before people stop reading.",
			"Merge what answers the same question, or move the rest to its own page.",
		)  # fmt: skip
	if not brief["proof"]:
		for section in sections:
			if section["kind"] in ("stats", "quotes"):
				yield (
					"unbacked_proof", section, f"This {section['kind']} section shows proof, but brief.proof lists none.",
					"List what the user gave you in brief.proof, or leave the section out.",
				)  # fmt: skip


def _advice(plan: Mapping[str, Any], brief: Mapping[str, Any]) -> Iterator[Row]:
	yield from _opening(plan)
	yield from _structure(plan, brief)
	proof = " ".join(brief["proof"]).lower()
	for section in plan["sections"]:
		yield from _long(section)
		for text in _texts(section):
			claim = CLAIM.search(text)
			if claim and claim.group(0).lower() not in proof:
				yield (
					"unproven_claim", section, f"{claim.group(0)!r} is a claim without proof in the brief.",
					"Replace it with a fact the user gave you.",
				)  # fmt: skip


def _opening(plan: Mapping[str, Any]) -> Iterator[Row]:
	sections = plan["sections"]
	at = next((i for i, s in enumerate(sections) if s["kind"] == "hero"), None)
	if at is None:
		return
	hero, after = sections[at], (sections[at + 1 : at + 2] or [None])[0]
	if any(hero.get(slot) for slot in ANCHORS):
		return
	if after and after["kind"] in ("stats", "contact_facts", "facts"):
		yield (
			"scattered_opening", after, "The facts that belong to the first screen sit in a section of their own.",
			"Move the strongest one into hero.figure, hero.count_label or hero.points.",
		)  # fmt: skip
	elif len(hero["heading"]) > 48:
		yield (
			"unanchored_opening", hero, "The first screen is only text, and the heading is too long to be the picture itself.",
			"Add image, figure, count_label or points, or cut the heading to 48 characters.",
		)  # fmt: skip


def _structure(plan: Mapping[str, Any], brief: Mapping[str, Any]) -> Iterator[Row]:
	sections, look = plan["sections"], families.get(plan["design"].get("style"))
	body = body_of(sections)
	named = {row["in"].replace("-", "_") for row in brief["know"]} | {row["in"] for row in brief["know"]}
	if named - {""}:
		own = {"listing": "collection", "pricing": "pricing", "article": "rich_text", "simple": "rich_text"}.get(plan["archetype"])
		for section in body:
			if section["kind"] not in (*CHROME, own, "facts", "record_body", *CLOSINGS) and not {section["kind"], section["id"]} & named:
				yield (
					"no_purpose", section, "No message of the brief is proved here.",
					"Name it in brief.know, or leave it out: a shorter page is stronger.",
				)  # fmt: skip
	last = body[-1] if body else None
	footer = next((s for s in sections if s["kind"] == "footer"), {})
	if plan["archetype"] in ("landing", "about", "pricing") and last and last["kind"] not in CLOSINGS and not footer.get("action"):
		yield "no_next_step", last, "The page ends without a next step.", "Add cta with one line and the main action."
	for before, after in pairwise(body):
		same = signature(before["kind"], before["variant"])
		if before["kind"] != after["kind"] and same == signature(after["kind"], after["variant"]):
			yield (
				"same_shape", after, f"This section has the same shape as the one above ({same.split(':')[0]}), so neither stands out.",
				"Leave variant out and Huf picks another shape.",
			)  # fmt: skip
	strong = [s for s in body if s.get("tone") in ("ink", "accent")]
	if len(strong) > 2 or any(a in strong and b in strong for a, b in pairwise(body)):
		yield "strong_bands", strong[-1], "Too many strong colour bands; none is the loud one.", "Keep ink or accent for one or two sections."
	hero = next((s for s in sections if s["kind"] == "hero"), None)
	if look and hero and hero["variant"] not in look.heroes:
		yield (
			"style_mismatch", hero, f"The {plan['design']['style']} style does not use a {hero['variant']} opening.",
			f"Use {look.heroes[0]}.",
		)  # fmt: skip
	for section in body:
		links = [item for item in section.get("items") or [] if isinstance(item, Mapping) and item.get("link")]
		if len(links) > 4:
			yield "many_actions", section, f"{len(links)} links in one section compete with the main action.", "Link only where a page exists for it."


def _long(section: Mapping[str, Any]) -> Iterator[Row]:
	kind, over = section["kind"], []
	for slot in ("heading", "lead", "body", "text"):
		_measure(section.get(slot), TEXT.get(f"{kind}.{slot}", TEXT.get(slot)), slot, over)
	for group in ("items", "tiers", "points"):
		for i, item in enumerate(section.get(group) or []):
			for slot in ("title", "body", "answer", "summary"):
				_measure(item.get(slot), TEXT.get(f"{kind}.{group}.{slot}", TEXT.get(f"{group}.{slot}")), f"{group}[{i}].{slot}", over)
	for link in [section.get("action"), *(section.get("actions") or [])]:
		_measure((link or {}).get("label"), TEXT["label"], "action label", over)
	if over and kind not in ("nav", "footer"):
		yield "text_budget", dict(section), f"Too long to read at a glance: {', '.join(over[:4])}.", "Say it in fewer words, or move the detail to faq or rich_text."


def _measure(value: Any, most: int | None, name: str, over: list[str]) -> None:
	if most and isinstance(value, str) and len(value) > most:
		over.append(f"{name} {len(value)}/{most}")


def _texts(value: Any, key: str = "") -> Iterator[str]:
	if isinstance(value, str):
		if key not in ("href", "src", "id", "kind", "variant", "tone"):
			yield value
	elif isinstance(value, Mapping):
		for name, item in value.items():
			yield from _texts(item, name)
	elif isinstance(value, list):
		for item in value:
			yield from _texts(item, key)
