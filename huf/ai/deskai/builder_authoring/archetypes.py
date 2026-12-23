"""Default section lists: a few facts in ``content`` become a complete, well ordered page.

``content`` holds shared facts (brand, links, action, legal) and, per section kind, that section's slots. A list is
short for the section's only list slot and a text for its main text. The archetype decides order, variant and what
follows from the title, the description and the record source, so the author writes copy, not layout.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai.builder_authoring import examples
from huf.ai.deskai.builder_authoring.availability import PAGE

SHARED = ("brand", "links", "action", "legal", "lead", "count_label")
LIST_SLOT = {
	"features": "items", "steps": "items", "stats": "items", "quotes": "items", "showcase": "items", "faq": "items",
	"team": "items", "timeline": "items", "facts": "items", "pricing": "tiers",
}  # fmt: skip
TEXT_SLOT = {
	"statement": "text", "rich_text": "body", "hero": "lead", "page_header": "lead", "cta": "heading",
	"form_link": "web_form",
}  # fmt: skip
HEADINGS = {"faq": "Questions and answers"}

# always: sections the page always has. order: every section in page order; others appear when content has them.
LAYOUTS: dict[str, dict[str, Any]] = {
	"landing": {
		"about": "One offer, one main action.",
		"always": ("nav", "hero", "footer"),
		"order": ("nav", "hero", "statement", "features", "showcase", "steps", "stats", "quotes", "pricing", "faq", "cta", "footer"),
		"needs": ("features", "steps", "showcase", "statement", "pricing"),
	},
	"listing": {
		"about": "Public list of records, optionally linking to a detail page.",
		"always": ("nav", "page_header", "collection", "footer"),
		"order": ("nav", "page_header", "collection", "statement", "faq", "cta", "footer"),
	},
	"detail": {
		"about": "One record per address, like courses/:course. Uses the same public_filter as its listing.",
		"always": ("nav", "record_header", "not_found", "footer"),
		"order": ("nav", "record_header", "record_body", "facts", "not_found", "cta", "footer"),
	},
	"about": {
		"about": "Who is behind the site.",
		"always": ("nav", "page_header", "footer"),
		"order": ("nav", "page_header", "media", "rich_text", "statement", "timeline", "stats", "team", "quotes", "cta", "footer"),
		"needs": ("rich_text", "statement", "timeline", "team"),
	},
	"pricing": {
		"about": "Plans or rates with the questions people ask before buying.",
		"always": ("nav", "page_header", "pricing", "footer"),
		"order": ("nav", "page_header", "pricing", "features", "steps", "quotes", "faq", "cta", "footer"),
	},
	"contact": {
		"about": "Ways to reach you, and a link to an existing Web Form.",
		"always": ("nav", "page_header", "footer"),
		"order": ("nav", "page_header", "contact_facts", "form_link", "team", "faq", "footer"),
		"needs": ("contact_facts", "form_link"),
	},
	"article": {
		"about": "One written piece in a reading column.",
		"always": ("nav", "page_header", "rich_text", "footer"),
		"order": ("nav", "page_header", "media", "rich_text", "quotes", "cta", "footer"),
	},
	"simple": {
		"about": "Plain page for terms, policies and notices.",
		"always": ("nav", "page_header", "rich_text", "footer"),
		"order": ("nav", "page_header", "rich_text", "contact_facts", "footer"),
	},
}  # fmt: skip


def catalog() -> dict[str, Any]:
	out = {}
	for name, layout in LAYOUTS.items():
		row = {
			"about": layout["about"],
			"always": list(layout["always"]),
			"when_given": [kind for kind in layout["order"] if kind not in layout["always"]],
		}
		if layout.get("needs"):
			row["needs_one_of"] = list(layout["needs"])
		out[name] = row
	return {
		"content": "brand, links [{label, href}], action {label, href}, legal, lead, count_label (the title then shows the live number of public records, like '12 courses open now'); plus any section kind with its slots "
		"(a list or a text is enough when the section has one main slot). brand, links and legal default to the last page.",
		"list": out,
		"examples": examples.index(),
	}


def default_sections(
	spec: Mapping[str, Any], ctx: Any, remembered: Mapping[str, Any] | None = None, *, brief: Mapping | None = None, family: Any = None
) -> list[tuple[str, dict]]:
	"""[(error path, raw section)] in page order. Problems of ``content`` itself go to ctx."""
	from huf.ai.deskai.builder_authoring.brief import plan as consequences
	from huf.ai.deskai.builder_authoring.validator import registry

	content = spec.get("content")
	if content is None:
		content = {}
	if not isinstance(content, Mapping):
		ctx.error("content", "wrong_type", "content must be an object.")
		return []
	kinds = registry()
	for key in content:
		if key not in SHARED and key not in kinds:
			ctx.choice(f"content.{key}", key, [*SHARED, *sorted(kinds)], "content key", "unknown_key")
	shared = {key: (remembered or {}).get(key) for key in ("brand", "links", "legal")}
	shared.update({key: content[key] for key in SHARED if content.get(key) is not None})
	if brief and brief.get("do"):
		shared.setdefault("action", brief["do"])
		if shared["action"] == brief["do"] and brief.get("also"):
			shared["also"] = brief["also"]
	if not shared.get("brand"):
		ctx.error("content.brand", "missing", "The site or business name is needed for the header and footer.")
		shared["brand"] = "-"

	layout = LAYOUTS[spec["archetype"]]
	source = ctx.source or {}
	wanted = set(layout["always"]) | {kind for kind in content if kind in kinds}
	if spec["archetype"] == "detail":
		fields = source.get("fields") or {}
		wanted |= {kind for kind, field in (("record_body", "body"), ("facts", "facts")) if fields.get(field)}
	if layout.get("needs") and not wanted & set(layout["needs"]):
		ctx.error("content", "thin_page", f"A {spec['archetype']} page needs more content.", "Give at least one of these.", layout["needs"])

	order = list(layout["order"])
	extra = [kind for kind in content if kind in kinds and kind not in order]
	tail = next((i for i, kind in enumerate(order) if kind in ("cta", "footer", "not_found")), len(order))
	order[tail:tail] = extra
	order = [kind for kind in order if kind in wanted]
	if brief:
		order = consequences.order(order, layout["always"], brief)
	out = []
	for kind in order:
		given = _slots(kind, content.get(kind), ctx)
		if given is None:
			continue
		slots = {**_from_facts(kind, spec, shared, source), **given}
		slots = {key: value for key, value in slots.items() if value not in (None, "", [])}
		if kind == "nav" and slots.get("links") and len(slots["links"]) > 6:
			ctx.error("content.links", "too_many", "The header takes up to 6 links.")
			continue
		usual = _variant(kind, slots, source, spec["archetype"])
		# a style picks its own variants later, when the neighbours of a section are known
		slots.setdefault("variant", usual if consequences.variant(family, kind, slots, usual) == usual else None)
		if slots["variant"] is None or (family and "variant" not in given and kind != "collection"):
			del slots["variant"]
		path = f"content.{kind}" if kind in content or kind not in ("nav", "footer") else "content"
		out.append((path, {"kind": kind, **slots}))
	return out


def _slots(kind: str, value: Any, ctx: Any) -> dict[str, Any] | None:
	"""content[kind] as slots; a list or a text stands for the main slot."""
	if value is None or value is True:
		return {}
	if isinstance(value, list) and kind in LIST_SLOT:
		ctx.aliases[f"content.{kind}.{LIST_SLOT[kind]}"] = f"content.{kind}"
		return {LIST_SLOT[kind]: value}
	if isinstance(value, str) and kind in TEXT_SLOT:
		ctx.aliases[f"content.{kind}.{TEXT_SLOT[kind]}"] = f"content.{kind}"
		return {TEXT_SLOT[kind]: value}
	if isinstance(value, Mapping):
		return {key: item for key, item in value.items() if key != "kind"}
	ctx.error(f"content.{kind}", "wrong_type", f"{kind} must be an object with its slots.")
	return None


def _from_facts(kind: str, spec: Mapping[str, Any], shared: Mapping[str, Any], source: Mapping[str, Any]) -> dict[str, Any]:
	"""Slots that follow from the rest of the spec."""
	title, action = spec.get("title"), shared.get("action")
	meta = spec.get("meta") if isinstance(spec.get("meta"), Mapping) else {}
	about = meta.get("description")
	lead = shared.get("lead") or (about if isinstance(about, str) and len(about) <= 260 else None)
	counted = shared.get("count_label")
	if kind == "nav":
		return {"brand": shared["brand"], "links": shared.get("links"), "action": action}
	if kind == "footer":
		return {"brand": shared["brand"], "links": shared.get("links"), "legal": shared.get("legal")}
	if kind == "hero":
		return {"heading": title, "lead": lead, "actions": [a for a in (action, shared.get("also")) if a], "count_label": counted}
	if kind == "page_header":
		return {"heading": title, "lead": lead, "count_label": counted}
	if kind == "cta" and action:
		return {"actions": [action]}
	if kind == "record_header":
		back = _parent(spec.get("route"))
		return {"back": back} if back else {}
	if kind == "not_found":
		back = _parent(spec.get("route"))
		return {"actions": [back]} if back else {}
	if kind in HEADINGS:
		return {"heading": HEADINGS[kind]}
	return {}


def _parent(route: Any) -> dict[str, str] | None:
	"""Link to the page above a detail route, when there is one."""
	if not isinstance(route, str) or "/" not in route.strip("/"):
		return None
	parent = route.strip("/").rsplit("/", 1)[0]
	title = frappe.db.get_value(PAGE, {"route": parent}, "page_title")
	return {"label": str(title)[:40], "href": f"/{parent}"} if title else None


def _variant(kind: str, slots: Mapping[str, Any], source: Mapping[str, Any], archetype: str) -> str | None:
	"""The variant that suits how much content there is. None keeps the section's own default."""
	items = slots.get(LIST_SLOT.get(kind, "")) or []
	count = len(items) if isinstance(items, list) else 0
	image = bool((source.get("fields") or {}).get("image"))
	if kind == "hero":
		return "split" if slots.get("image") or slots.get("points") else "type_led"
	if kind == "page_header":
		return "offset" if slots.get("lead") or slots.get("actions") or slots.get("count_label") else "stacked"
	if kind == "collection":
		return "grid" if image else "rows"
	if kind == "record_header":
		return "split" if image else "plain"
	if kind == "features":
		return "index" if count > 4 else "ledger"
	if kind == "steps":
		return "rail" if count <= 4 else "stack"
	if kind == "stats":
		return "figures" if count <= 5 else "ledger"
	if kind == "quotes":
		return "single" if count == 1 else "pair"
	if kind == "pricing":
		return "columns" if 2 <= count <= 4 else "ledger"
	if kind == "showcase":
		return "strip" if count <= 3 else "offset"
	if kind == "team":
		return "portraits" if count and all(isinstance(p, Mapping) and p.get("image") for p in items) else "list"
	if kind == "statement":
		return "margin" if slots.get("label") else "large"
	if kind == "footer":
		if slots.get("columns"):
			return "columns"
		return "wordmark" if archetype == "landing" else "line"
	return None
