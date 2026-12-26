"""What follows from a brief, always in the same way: the style, the order of the sections, and where the action goes."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from huf.ai.deskai.builder_authoring.style import families
from huf.ai.deskai.builder_authoring.style.rhythm import tones

CHROME = ("nav", "hero", "page_header", "record_header", "not_found", "cta", "footer")
OPENINGS = ("hero", "page_header")
CLOSINGS = ("cta", "form_link", "contact_facts")
ANCHORS = ("image", "points", "figure", "count_label")
# sections that look alike to a reader: ruled rows beside a heading, ruled rows across, equal columns
SHAPES = {
	("features", "index"): "split rows", ("faq", "split"): "split rows", ("pricing", "ledger"): "split rows", ("steps", "stack"): "split rows",
	("contact_facts", "table"): "split rows", ("stats", "ledger"): "split rows", ("collection", "rows"): "split rows",
	("rich_text", "columns"): "split rows", ("features", "ledger"): "wide rows", ("timeline", "ledger"): "wide rows", ("team", "list"): "wide rows",
	("steps", "rail"): "columns", ("stats", "figures"): "figures", ("faq", "open"): "columns",
}  # fmt: skip
# what to use instead when the section above has the same shape
OTHERS = {
	("features", "index"): ("ledger", "bento"), ("features", "ledger"): ("bento", "index"), ("steps", "rail"): ("stack",), ("steps", "stack"): ("rail",),
	("pricing", "ledger"): ("columns",), ("stats", "ledger"): ("figures",), ("stats", "figures"): ("ledger",),
	("contact_facts", "table"): ("large",), ("faq", "split"): ("open",),
}  # fmt: skip
FIRST = {"faq": "split", "collection": "rows", "rich_text": "article", "timeline": "ledger"}
FALLBACK = {"landing": "product", "pricing": "product", "listing": "industrial", "detail": "industrial"}


def brand_of(spec: Mapping[str, Any]) -> str:
	"""The business name, wherever the author wrote it."""
	content = spec.get("content") if isinstance(spec.get("content"), Mapping) else {}
	rows = spec.get("sections") if isinstance(spec.get("sections"), list) else []
	name = content.get("brand") or next((s.get("brand") for s in rows if isinstance(s, Mapping) and s.get("brand")), "")
	return name if isinstance(name, str) else ""


def choose_design(raw: Any, brief: Mapping[str, Any], remembered: Mapping | None, archetype: str | None) -> Any:
	"""The design input with a style in it. A named style wins, then the site's look, then the tone words."""
	given = dict(raw) if isinstance(raw, Mapping) else raw
	if raw is not None and not isinstance(raw, Mapping) or (given or {}).get("style"):
		return given
	style = brief.get("style")
	if not style and not remembered:
		style = families.suggest(f"{brief.get('tone')} {brief.get('for')}") or FALLBACK.get(archetype or "", "corporate")
	return {**({"style": style} if style else {}), **(given or {})} or None


def order(kinds: list[str], required: tuple[str, ...], brief: Mapping[str, Any]) -> list[str]:
	"""Section kinds in the order of the messages. What the page type requires comes first unless a message places it."""
	wanted = list(dict.fromkeys(row["in"].replace("-", "_") for row in brief["know"]))
	body = [kind for kind in kinds if kind not in CHROME]
	named = [kind for kind in wanted if kind in body]
	first = [kind for kind in body if kind in required and kind not in named]
	body = [*first, *named, *[kind for kind in body if kind not in named and kind not in first]]
	made, queue = [], iter(body)
	for kind in kinds:
		made.append(kind if kind in CHROME else next(queue))
	return made


def variant(family: families.Family | None, kind: str, slots: Mapping[str, Any], otherwise: str | None) -> str | None:
	"""The variant a family uses for a section, as long as the content fits it."""
	if family is None:
		return otherwise
	if kind == "hero":
		if any(slots.get(slot) for slot in ANCHORS):
			return "split"
		return "type_led"
	wanted = family.prefer.get(kind) or {"team": otherwise, "footer": "columns"}.get(kind)
	count = len(slots.get("tiers") or slots.get("items") or [])
	if (wanted, kind) == ("columns", "pricing") and not 2 <= count <= 4:
		return "ledger"
	if (wanted, kind) == ("rail", "steps") and count > 4:
		return "stack"
	return wanted or otherwise


def signature(kind: str, chosen: str | None) -> str:
	"""The shape a reader sees, whatever the content is about."""
	return SHAPES.get((kind, chosen or ""), f"{kind}:{chosen}")


def fill(sections: Any, brief: Mapping[str, Any], family: families.Family | None) -> Any:
	"""Put the one action where people look for it and choose variants. What the author wrote stays as it is."""
	if not isinstance(sections, list):
		return sections
	do, also, out, above = brief.get("do"), brief.get("also"), [], ""
	ends = any(isinstance(s, Mapping) and s.get("kind") in CLOSINGS for s in sections)
	for raw in sections:
		if not isinstance(raw, Mapping):
			out.append(raw)
			continue
		section, kind = dict(raw), str(raw.get("kind"))
		if do and kind in (*OPENINGS, "cta") and not section.get("actions"):
			section["actions"] = [do, also] if also and kind == "hero" else [do]
		elif do and ((kind == "nav" and not section.get("action")) or (kind == "footer" and not ends and not section.get("action"))):
			section["action"] = do
		if do and family and kind == "pricing" and isinstance(section.get("tiers"), list):
			section["tiers"] = [  # the plan you recommend is the one you can take right here
				{**tier, "action": do} if isinstance(tier, Mapping) and tier.get("featured") and not tier.get("action") else tier
				for tier in section["tiers"]
			]
		if family and kind == "hero" and not any(section.get(slot) for slot in ANCHORS):
			points = _borrowed(sections)
			if points:
				section["points"] = points
		if section.get("variant") is None and family:
			chosen = variant(family, kind, section, None)
			if chosen and signature(kind, chosen) == above:
				chosen = next((v for v in OTHERS.get((kind, chosen), ()) if _fits(kind, v, section)), chosen)
			if chosen:
				section["variant"] = chosen
		above = signature(kind, section.get("variant") or FIRST.get(kind))
		out.append(section)
	return out


def _borrowed(sections: list) -> list[dict[str, str]]:
	"""An opening without a picture or a figure shows the first services or steps, never an empty half."""
	for kind in ("features", "steps"):
		found = next((s for s in sections if isinstance(s, Mapping) and s.get("kind") == kind), None)
		items = [i for i in (found or {}).get("items") or [] if isinstance(i, Mapping) and isinstance(i.get("title"), str) and len(i["title"]) <= 44]
		if len(items) >= 3:
			return [{"title": item["title"]} for item in items[:4]]
	return []


def _fits(kind: str, chosen: str, slots: Mapping[str, Any]) -> bool:
	count = len(slots.get("tiers") or slots.get("items") or [])
	return {("pricing", "columns"): 2 <= count <= 4, ("steps", "rail"): count <= 4, ("stats", "figures"): count <= 5}.get((kind, chosen), True)


def set_tones(sections: list[dict[str, Any]], family: families.Family | None) -> None:
	if family:
		for section, tone in zip(sections, tones(family, sections), strict=True):
			section["tone"] = tone


def summary(plan: Mapping[str, Any]) -> str:
	"""One line that tells the author what was decided, so that it can be judged without opening the page."""
	look, sections = plan["design"], plan["sections"]
	middle = " > ".join(s["kind"] for s in sections if s["kind"] not in ("nav", "footer", "not_found"))
	acts = [s["kind"] for s in sections if s.get("action") or s.get("actions")]
	style = look.get("style") or "the site's design"
	colours = look["palette"] if isinstance(look["palette"], str) else f"accent {look['palette']['accent']}"
	line = f"style {style} ({colours}); order {middle}; grounds {' '.join(s.get('tone', 'paper') for s in sections)}"
	return line + (f"; action in {', '.join(acts)}" if acts else "")
