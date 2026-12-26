"""Shape of ``spec.brief``: seven short answers that come before any layout."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from huf.ai.deskai.builder_authoring.style import FAMILIES

KEYS = ("for", "do", "also", "know", "proof", "tone", "style", "allow")
MAX_KNOW, MAX_PROOF, MAX_ANSWER, MIN_REASON = 6, 5, 160, 10
# Page types whose layout depends on these answers. The others get by with fewer.
NEEDED: dict[str, tuple[str, ...]] = {
	"landing": ("for", "do", "know"), "pricing": ("for", "do", "know"), "about": ("for", "know"), "contact": ("for", "do"),
	"listing": ("for",), "detail": ("for",), "article": ("for",), "simple": ("for",),
}  # fmt: skip
REQUIRED_FOR = ("landing", "pricing", "about", "contact", "listing")
ABOUT = {
	"for": "who reads this and what they want",
	"do": "{label, href}: the ONE thing they should do; Huf puts it in the header, the opening and the end",
	"also": "{label, href}: one quieter alternative",
	"know": "up to 6 {say, in}: what they must believe or know first, most important first; `in` = the section that proves it. Sets the order",
	"proof": "facts the user really gave you (figures, names, dates, guarantees); [] when there are none",
	"tone": "two or three words",
	"style": "|".join(FAMILIES),
	"allow": "{rule: reason} to overrule a design rule because the user wants it",
}
EXAMPLE = (
	'{"for":"Clinic managers who plan shifts","do":{"label":"Start a trial","href":"/trial"},'
	'"know":[{"say":"Swaps no longer land on your desk","in":"features"}],"proof":[],"tone":"modern","style":"product"}'
)


def schema_text() -> dict[str, str]:
	return dict(ABOUT)


def missing(spec: Any) -> dict[str, Any] | None:
	"""The refusal for a page that is laid out before anyone said what it is for, or None."""
	if not isinstance(spec, Mapping) or spec.get("brief") or spec.get("archetype") not in REQUIRED_FOR:
		return None
	return {
		"path": "brief",
		"code": "brief_missing",
		"message": "Say first who the page is for, the one thing they should do and what they must know. Layout and style follow from it.",
		"fix": f"Send the same spec with brief, for example {EXAMPLE}",
	}


def normalize(raw: Any, ctx: Any, *, archetype: str | None, rules: Iterable[str]) -> dict[str, Any] | None:
	"""The checked brief, or None when the page has none. Problems go to ``ctx``."""
	if raw is None:
		return None
	if not isinstance(raw, Mapping):
		ctx.error("brief", "wrong_type", "brief must be an object.", f"Example: {EXAMPLE}", KEYS)
		return None
	for key in raw:
		if key not in KEYS:
			ctx.choice(f"brief.{key}", key, KEYS, "brief key", "unknown_key")
	out: dict[str, Any] = {"for": _text(raw.get("for"), "brief.for", ctx), "tone": _text(raw.get("tone"), "brief.tone", ctx)}
	for key in ("do", "also"):
		out[key] = _link(raw.get(key), f"brief.{key}", ctx)
	out["know"] = _know(raw.get("know"), ctx)
	out["proof"] = _proof(raw.get("proof"), ctx)
	out["style"] = None
	if raw.get("style") is not None and ctx.choice("brief.style", raw["style"], FAMILIES, "style"):
		out["style"] = raw["style"]
	out["allow"] = _allow(raw.get("allow"), ctx, tuple(rules))
	for key in NEEDED.get(archetype or "", ("for",)):
		if not raw.get(key):
			ctx.error(f"brief.{key}", "missing", f"A {archetype or 'page'} brief needs {key!r}: {ABOUT[key]}.")
	return out


def _text(value: Any, path: str, ctx: Any) -> str:
	if value is None:
		return ""
	if not isinstance(value, str):
		ctx.error(path, "wrong_type", "This must be text.")
		return ""
	text = " ".join(value.split())
	if len(text) > MAX_ANSWER:
		ctx.error(path, "too_long", f"This has {len(text)} characters; the most is {MAX_ANSWER}.", "One plain sentence.")
	return text


def _link(value: Any, path: str, ctx: Any) -> dict[str, str] | None:
	if value is None:
		return None
	from huf.ai.deskai.builder_authoring.sections._slots import link

	made = link().parse(value, path, ctx.error)
	return made if made.get("label") and made.get("href") else None


def _know(raw: Any, ctx: Any) -> list[dict[str, str]]:
	rows = [] if raw is None else raw if isinstance(raw, list) else [raw]
	if len(rows) > MAX_KNOW:
		ctx.error("brief.know", "too_many", f"{len(rows)} messages are too many to remember; the most is {MAX_KNOW}.", "Merge or drop the weakest.")
	out = []
	for i, row in enumerate(rows[:MAX_KNOW]):
		path = f"brief.know[{i}]"
		if isinstance(row, str):
			row = {"say": row}
		if not isinstance(row, Mapping) or not row.get("say"):
			ctx.error(path, "wrong_type", "Each message is {say, in}.")
			continue
		for key in row:
			if key not in ("say", "in"):
				ctx.choice(f"{path}.{key}", key, ("say", "in"), "key of a message", "unknown_key")
		where = _text(row.get("in"), f"{path}.in", ctx).lstrip("#")
		out.append({"say": _text(row["say"], f"{path}.say", ctx), "in": where})
	return out


def _proof(raw: Any, ctx: Any) -> list[str]:
	rows = [] if raw is None else [raw] if isinstance(raw, str) else raw
	if not isinstance(rows, list) or len(rows) > MAX_PROOF:
		ctx.error("brief.proof", "wrong_type", f"proof is a list of up to {MAX_PROOF} facts the user gave you.")
		return []
	return [text for i, row in enumerate(rows) if (text := _text(row, f"brief.proof[{i}]", ctx))]


def _allow(raw: Any, ctx: Any, rules: tuple[str, ...]) -> dict[str, str]:
	if raw is None:
		return {}
	if not isinstance(raw, Mapping):
		ctx.error("brief.allow", "wrong_type", "allow is {rule: reason}.", None, rules)
		return {}
	out = {}
	for rule, reason in raw.items():
		if not ctx.choice(f"brief.allow.{rule}", rule, rules, "design rule", "unknown_key"):
			continue
		text = _text(reason, f"brief.allow.{rule}", ctx)
		if len(text) < MIN_REASON or not re.search(r"\w+\s+\w+", text):
			ctx.error(f"brief.allow.{rule}", "no_reason", "Say in a few words why the user wants this.")
		out[rule] = text
	return out
