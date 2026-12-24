"""Spec in, checked plan out. All problems are collected in one pass and nothing is written.

A plan is ``{route, title, archetype, meta, design, source, sections}`` with every part normalized.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai.builder_authoring import schema
from huf.ai.deskai.builder_authoring.availability import PAGE, builder_path
from huf.ai.deskai.builder_authoring.data import normalize_source
from huf.ai.deskai.builder_authoring.data.blocks import view
from huf.ai.deskai.builder_authoring.errors import Collector, SpecError

LIST_KINDS = frozenset({"collection"})
DETAIL_KINDS = frozenset({"record_header", "record_body", "facts", "not_found"})
REQUIRED_KIND = {"listing": "collection", "detail": "record_header"}
LANGUAGE = re.compile(r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")


class ValidateContext(Collector):
	"""What a section module's ``validate`` sees: ``error``, ``source`` and ``path``."""

	def __init__(self, source: dict[str, Any] | None = None):
		super().__init__()
		self.source = source
		self.path = ""


def registry() -> Mapping[str, Any]:
	from huf.ai.deskai.builder_authoring.sections import REGISTRY

	return REGISTRY


def validate_spec(raw: Any) -> dict[str, Any]:
	"""The plan, or SpecError with every problem."""
	plan, errors = check_spec(raw)
	if errors or plan is None:
		raise SpecError(errors)
	return plan


def check_spec(raw: Any) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
	"""(plan or None, errors). Reads the database as the calling user; never raises for a bad spec."""
	from huf.ai.deskai.builder_authoring import archetypes, brief, design
	from huf.ai.deskai.builder_authoring.brief import plan as consequences
	from huf.ai.deskai.builder_authoring.brief import rules
	from huf.ai.deskai.builder_authoring.store import provenance
	from huf.ai.deskai.builder_authoring.style import families

	ctx = ValidateContext()
	if isinstance(raw, str):
		try:
			raw = json.loads(raw)
		except (ValueError, RecursionError):
			raw = None
	if not isinstance(raw, Mapping):
		ctx.error("spec", "wrong_type", "The spec must be a JSON object.", None, schema.SPEC_KEYS)
		return None, ctx.errors
	if not _small_enough(raw, ctx):
		return None, ctx.errors
	schema.scan_text(raw, "", ctx)
	for key in raw:
		if key not in schema.SPEC_KEYS:
			ctx.choice(str(key), key, schema.SPEC_KEYS, "spec key", "unknown_key")

	remembered = provenance.site_memory()
	archetype = raw.get("archetype") or ("simple" if raw.get("sections") else None)
	if archetype is None:
		ctx.error("archetype", "missing", "Choose an archetype.", None, schema.ARCHETYPES)
	elif not ctx.choice("archetype", archetype, schema.ARCHETYPES, "archetype"):
		archetype = None
	detail = archetype == "detail"
	plan: dict[str, Any] = {"archetype": archetype}
	plan["title"] = schema.clean_text(raw.get("title"), "title", ctx, most=schema.MAX_TITLE, required=True)
	plan["route"] = schema.check_route(raw.get("route"), ctx, variables=1 if detail else 0)
	if plan["route"]:
		check_free(plan["route"], ctx)
	plan["meta"] = _meta(raw.get("meta"), ctx)
	why = brief.normalize(raw.get("brief"), ctx, archetype=archetype, rules=rules.RULES)
	wanted = consequences.choose_design(raw.get("design"), why, remembered["design"], archetype) if why else raw.get("design")
	plan["design"] = design.validate_design(
		wanted, ctx.error, remembered["design"], **({"brand": consequences.brand_of(raw)} if why else {})
	)
	family = families.get(plan["design"].get("style")) if isinstance(plan["design"], dict) else None

	needs = archetype in REQUIRED_KIND
	if raw.get("source") is not None:
		plan["source"] = normalize_source(raw["source"], ctx, detail=detail, route=plan["route"] or "")
		ctx.source = view(plan["source"])
	elif needs:
		ctx.error("source", "missing", f"A {archetype} page needs a source.", "Give doctype, fields and public_filter.")
	plan.setdefault("source", None)

	sections, paths = raw.get("sections"), None
	if sections is None and archetype and not (needs and ctx.source is None):
		made = archetypes.default_sections({**raw, "archetype": archetype}, ctx, remembered, brief=why, family=family)
		sections, paths = [section for _, section in made], [path for path, _ in made]
	if sections is not None:
		sections = consequences.fill(sections, why or {}, family) if why or family else sections
		plan["sections"] = check_sections(sections, ctx, paths=paths)
		_check_fit(plan, raw, ctx)
	plan["findings"], plan["decided"] = [], ""
	if plan.get("sections") and not ctx.attempts:
		consequences.set_tones(plan["sections"], family)
		if why:
			names = {s["id"]: paths[i] if paths else f"sections[{i}]" for i, s in enumerate(plan["sections"])}
			plan["findings"] = rules.review(plan, why, ctx, lambda section: names[section["id"]])
			plan["decided"] = consequences.summary(plan)
	set_count_labels(plan["source"], plan.get("sections") or [])
	return (None if ctx.attempts else plan), ctx.errors


def _small_enough(raw: Mapping, ctx: Collector) -> bool:
	try:
		size = len(json.dumps(raw).encode())
	except (TypeError, ValueError, RecursionError):
		ctx.error("spec", "wrong_type", "The spec must contain only JSON values.")
		return False
	if size > schema.MAX_SPEC_BYTES:
		ctx.error("spec", "too_large", f"The spec is {size} bytes; the most is {schema.MAX_SPEC_BYTES}.")
		return False
	return True


def _meta(raw: Any, ctx: Collector) -> dict[str, Any]:
	out: dict[str, Any] = {"description": "", "image": "", "language": "", "noindex": False}
	if raw is None:
		return out
	if not isinstance(raw, Mapping):
		ctx.error("meta", "wrong_type", "meta must be an object.", None, schema.META_KEYS)
		return out
	for key in raw:
		if key not in schema.META_KEYS:
			ctx.choice(f"meta.{key}", key, schema.META_KEYS, "meta key", "unknown_key")
	out["description"] = schema.clean_text(
		raw.get("description"), "meta.description", ctx, most=schema.MAX_DESCRIPTION
	)
	if raw.get("image"):
		problem = schema.url_problem(raw["image"], image=True)
		if problem:
			ctx.error("meta.image", *problem)
		out["image"] = raw["image"]
	if raw.get("language"):
		if not isinstance(raw["language"], str) or not LANGUAGE.fullmatch(raw["language"]):
			ctx.error("meta.language", "wrong_type", "language must be a code like en, ar or pt-BR.")
		out["language"] = raw["language"]
	if type(raw.get("noindex", False)) is not bool:
		ctx.error("meta.noindex", "wrong_type", "noindex must be true or false.")
	out["noindex"] = bool(raw.get("noindex"))
	return out


def check_sections(raw: Any, ctx: ValidateContext, *, paths: list[str] | None = None, path: str = "sections") -> list[dict]:
	"""Normalized sections with unique ids. ``paths`` names them in errors when the author did not write the list."""
	if paths is not None and not raw:
		return []  # the content itself was refused
	if not isinstance(raw, list) or not raw:
		ctx.error(path, "wrong_type", "sections must be a list with at least one section.")
		return []
	if len(raw) > schema.MAX_SECTIONS:
		ctx.error(path, "too_many", f"A page can have up to {schema.MAX_SECTIONS} sections.")
		return []
	used: set[str] = set()
	explicit = [s["id"] for s in raw if isinstance(s, Mapping) and isinstance(s.get("id"), str)]
	out = []
	for i, item in enumerate(raw):
		section = check_section(item, ctx, paths[i] if paths else f"{path}[{i}]", used, explicit)
		if section is not None:
			out.append(section)
	ctx.path = ""
	return out


def check_section(raw: Any, ctx: ValidateContext, path: str, used: set[str], explicit: list[str] | None = None) -> dict | None:
	if not isinstance(raw, Mapping):
		ctx.error(path, "wrong_type", "A section must be an object with a kind.")
		return None
	kinds = registry()
	kind = raw.get("kind")
	if not kind:
		ctx.error(f"{path}.kind", "missing", "Every section needs a kind.", None, sorted(kinds))
		return None
	if not ctx.choice(f"{path}.kind", kind, sorted(kinds), "section kind"):
		return None
	raw = dict(raw)
	if raw.get("id") is None:
		raw["id"] = _fresh_id(kind.replace("_", "-"), used | set(explicit or ()))
	elif not isinstance(raw["id"], str) or not schema.SECTION_ID.fullmatch(raw["id"]):
		ctx.error(f"{path}.id", "bad_id", "id must be lower case letters, digits and '-', starting with a letter.")
		return None
	elif raw["id"] in used:
		ctx.error(f"{path}.id", "duplicate_id", f"Two sections have the id {raw['id']!r}.")
		return None
	used.add(raw["id"])
	before = ctx.attempts
	ctx.path = path
	if kind == "form_link":
		_fill_web_form(raw, ctx, path)
	section = kinds[kind].validate(raw, ctx)
	mode = (ctx.source or {}).get("mode")
	if ctx.attempts == before:
		if kind in LIST_KINDS and mode != "list":
			ctx.error(path, "needs_source", f"A {kind} section needs a source that lists records.")
		elif kind in DETAIL_KINDS and mode != "detail":
			ctx.error(path, "needs_source", f"A {kind} section only works on a detail page with a source.")
		elif section.get("count_label") and not ctx.source:
			ctx.error(f"{path}.count_label", "needs_source", "A count needs a source of records.")
	return {**section, "kind": kind, "id": raw["id"]}


def set_count_labels(source: dict[str, Any] | None, sections: list[dict]) -> None:
	"""The script writes the count together with its label, so it has to know the labels the sections ask for."""
	labels = list(dict.fromkeys(section["count_label"] for section in sections if section.get("count_label")))
	if source and labels:
		source["count_labels"] = labels


def _fill_web_form(raw: dict, ctx: ValidateContext, path: str) -> None:
	"""A form section links to a Web Form that exists and is published; its address comes from there."""
	forms = frappe.get_list("Web Form", filters={"published": 1}, fields=["name", "route"], limit=200)
	routes = {row["name"]: row["route"] for row in forms if row.get("route")}
	raw.pop("route", None)
	if raw.get("web_form") is not None and ctx.choice(f"{path}.web_form", raw["web_form"], routes, "published Web Form"):
		raw["route"] = "/" + routes[raw["web_form"]].strip("/")


def _fresh_id(base: str, used: set[str]) -> str:
	name, count = base, 2
	while name in used:
		name, count = f"{base}-{count}", count + 1
	return name


def _check_fit(plan: dict[str, Any], raw: Mapping, ctx: ValidateContext) -> None:
	kinds = {section["kind"] for section in plan["sections"]}
	required = REQUIRED_KIND.get(plan["archetype"])
	given = raw.get("sections") if isinstance(raw.get("sections"), list) else []
	asked = {str(s.get("kind")) for s in given if isinstance(s, Mapping)}
	if required and required not in kinds | asked:
		ctx.error("sections", "missing_section", f"A {plan['archetype']} page needs a {required} section.")
	elif (
		ctx.source
		and not (kinds | asked) & (LIST_KINDS | DETAIL_KINDS)
		and not any(section.get("count_label") for section in plan["sections"])
	):
		ctx.error("source", "unused_source", "No section shows these records.", "Add a collection section or remove source.")


def check_free(route: str, ctx: Collector, page: str | None = None) -> None:
	"""The route is not in use by the editor, an installed app, a Web Page or another Builder Page."""
	first = route.split("/")[0].lower()
	taken = {builder_path().split("/")[0].lower()}
	for rule in frappe.get_hooks("website_route_rules") or []:
		start = str((rule or {}).get("from_route") or "").strip("/").split("/")[0].lower()
		if start and start[0] not in "<:":
			taken.add(start)
	if first in taken:
		ctx.error("route", "reserved_route", f"/{first} belongs to an installed app.", "Choose another first part.")
		return
	pattern = schema.route_pattern(route)
	rows = frappe.get_all(PAGE, filters={"is_template": 0}, fields=["name", "route"], limit_page_length=0)
	for row in rows:
		if row["name"] != page and row.get("route") and schema.route_pattern(row["route"]) == pattern:
			ctx.error(
				"route", "route_taken", f"Another Builder page already uses /{row['route']}.", "Choose another route or edit that page."
			)
			return
	for doctype in ("Web Page", "Web Form"):
		if frappe.db.exists(doctype, {"route": route}):
			ctx.error("route", "route_taken", f"A {doctype} already uses /{route}.", "Choose another route.")
			return
