"""The one entry point to Builder authoring, for the Desk assistant and for external agents alike.

Needs no conversation and no model. Runs as the calling user; never switches user and never ignores Builder Page
permissions. Every write function finishes all checks before its first write.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai.builder_authoring import patch as patching
from huf.ai.deskai.builder_authoring import read as reading
from huf.ai.deskai.builder_authoring import schema, validator
from huf.ai.deskai.builder_authoring.availability import (
	PAGE,
	lint_available,
	require_builder,
	require_permission,
)
from huf.ai.deskai.builder_authoring.compile import compile_page
from huf.ai.deskai.builder_authoring.data import (
	blocks,
	exposure,
	page_script,
	readable_doctypes,
	safe_fields,
	source_findings,
)
from huf.ai.deskai.builder_authoring.data.fields import doctype_refusal, publish_hints
from huf.ai.deskai.builder_authoring.errors import BuilderError, SpecError
from huf.ai.deskai.builder_authoring.store import drafts, preview, provenance
from huf.ai.deskai.builder_authoring.store import publish as publishing
from huf.ai.deskai.quality.checks import finding

MAX_INSPECT = 4


def catalog() -> dict[str, Any]:
	"""Archetypes, section kinds with variants and slots, and design presets. Pure."""
	from huf.ai.deskai.builder_authoring import archetypes, design

	return {
		"spec": schema.spec_schema(),
		"archetypes": archetypes.catalog(),
		"sections": {
			kind: {"variants": list(module.VARIANTS), "slots": dict(module.SLOTS)}
			for kind, module in sorted(validator.registry().items())
		},
		"design": design.catalog(),
		"patch_ops": {op: sorted(needed) + [f"{key}?" for key in sorted(more)] for op, (needed, more) in patching.OPS.items()},
	}


def example(name: str) -> dict[str, Any]:
	"""{name, when, spec} of one complete example. The names are in catalog()["archetypes"]["examples"]."""
	from huf.ai.deskai.builder_authoring import examples

	found = examples.get(name) if isinstance(name, str) else None
	if found is None:
		raise BuilderError("unknown_example", f"There is no example {name!r}.", f"Use one of: {', '.join(examples.names())}.")
	return found


def inspect(query: str | None = None, doctypes: list[str] | None = None) -> dict[str, Any]:
	"""What this user can build from: DocTypes and fields that may be public, existing pages, and the site design."""
	require_builder()
	require_permission("read")
	out: dict[str, Any] = {}
	if doctypes:
		names = [doctypes] if isinstance(doctypes, str) else list(doctypes)[:MAX_INSPECT]
		out["doctypes"] = [_describe(name) for name in names]
	else:
		out["doctypes"] = readable_doctypes(query if isinstance(query, str) else None)
	rows = frappe.get_list(
		PAGE,
		filters={"is_template": 0},
		fields=["name", "page_title", "route", "published"],
		order_by="modified desc",
		limit=30,
	)
	out["pages"] = [
		{"page": row["name"], "title": row["page_title"], "route": row["route"], "published": bool(row["published"])}
		for row in rows
	]
	out["home_page"] = publishing.home_route() or None
	out["design"] = provenance.site_design()
	return out


def _describe(name: Any) -> dict[str, Any]:
	refusal = doctype_refusal(name)
	if refusal:
		return {"doctype": name, "error": {"code": refusal[0], "message": refusal[1]}}
	return {"doctype": name, "fields": safe_fields(name), "publish_fields": publish_hints(name)}


def _prepare(plan: dict[str, Any]) -> dict[str, Any]:
	"""Everything create() would store, computed without writing."""
	tree, script = compile_page(plan), page_script(plan["source"])
	exposed = exposure(plan["source"])
	findings = [*plan.get("findings", []), *source_findings(plan["source"], exposed), *_route_findings(plan), *_quality(tree, plan["route"], {**plan["meta"], "title": plan["title"]}, plan["design"])]
	digest = drafts.page_digest(drafts.page_values(plan, script), tree)
	return {"tree": tree, "script": script, "exposure": exposed, "findings": findings, "digest": digest}


def _route_findings(plan: Mapping[str, Any]) -> list[dict[str, str]]:
	route = (plan["source"] or {}).get("detail_route")
	if not route:
		return []
	pattern = schema.route_pattern(route)
	rows = frappe.get_all(PAGE, filters={"dynamic_route": 1, "is_template": 0}, fields=["route"], limit_page_length=0)
	if any(schema.route_pattern(row["route"] or "") == pattern for row in rows):
		return []
	return [
		finding(
			"no_detail_page",
			"source.detail_route",
			f"No page answers /{route} yet, so the record links end in 404.",
			"Create a detail page with that route.",
		)
	]


def _quality(tree: list[dict], route: str, meta: Mapping[str, Any], look: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
	from huf.ai.deskai.quality import builder_checks

	styled = {"styled": True} if (look or {}).get("style") else {}
	return list(builder_checks.check_page(tree, route=route, meta=meta, **styled))


def _look(page: str) -> Mapping[str, Any]:
	return ((provenance.recall(page) or {}).get("plan") or {}).get("design") or {}


def _doc_meta(doc: Any) -> dict[str, Any]:
	return {"title": doc.page_title, "description": doc.get("meta_description") or "", "image": doc.get("meta_image") or ""}


def validate(spec: Any) -> dict[str, Any]:
	"""Dry run of create(). Never raises for a bad spec and writes nothing. Its answers tell which routes exist."""
	require_builder()
	require_permission("read")
	plan, errors = validator.check_spec(spec)
	if errors or plan is None:
		return {"ok": False, "errors": errors, "findings": [], "outline": None, "digest": None, "exposure": None}
	made = _prepare(plan)
	return {
		"ok": True,
		"errors": [],
		"findings": made["findings"],
		"outline": reading.outline(made["tree"]),
		"digest": made["digest"],
		"exposure": made["exposure"],
		**({"decided": plan["decided"]} if plan.get("decided") else {}),
	}


def create(spec: Any) -> dict[str, Any]:
	"""Create one unpublished page. Raises SpecError with every problem."""
	require_builder()
	require_permission("create")
	plan = validator.validate_spec(spec)
	made = _prepare(plan)
	doc = drafts.insert_page(plan, frappe.parse_json(spec), made["tree"], made["script"])
	return {
		"page": doc.name,
		"title": doc.page_title,
		"route": doc.route,
		"revision": drafts.revision_of(doc),
		"digest": drafts.digest_of(doc),
		"preview_url": drafts.preview_url(doc),
		"editor_url": drafts.editor_url(doc.name),
		"findings": made["findings"],
		"exposure": made["exposure"],
		"published": False,
		**({"decided": plan["decided"]} if plan.get("decided") else {}),
	}


def read(page: str, block: str | None = None) -> dict[str, Any]:
	"""Compact outline of the working tree, or one block in detail."""
	doc = drafts.load(page)
	tree = drafts.tree_of(doc)
	out = {
		"page": doc.name,
		"title": doc.page_title,
		"route": doc.route,
		"published": bool(doc.get("published")),
		"has_draft": drafts.has_draft(doc),
		"preview_url": drafts.preview_url(doc),
		"revision": drafts.revision_of(doc),
		"digest": drafts.digest_of(doc),
		"provenance": provenance.state(provenance.recall(doc.name), tree),
	}
	if block:
		found, several = reading.find(tree, block)
		if found is None:
			raise BuilderError(
				"ambiguous_block" if several else "unknown_block",
				f"{block!r} matches {len(several)} blocks." if several else f"No block {block!r} on this page.",
				"Read the page without block for current ids.",
			)
		out["block"] = reading.block_detail(tree, found)
	else:
		out["outline"] = reading.outline(tree)
	return out


def patch(page: str, revision: str, ops: list[dict], dry_run: bool = False) -> dict[str, Any]:
	"""Apply up to 20 edits to the draft, all or none. A live page keeps serving its published content.

	A section may bring its own ``source`` of records. On a page visitors can open, its query waits for publish().
	"""
	from huf.ai.deskai.builder_authoring import design

	if not isinstance(revision, str) or not revision:
		raise BuilderError("stale_revision", "A revision is required.", "Read the page first.")
	doc = drafts.load(page, "write", revision=revision, lock=not dry_run)
	record = provenance.recall(doc.name)
	before = drafts.tree_of(doc)
	script = drafts.script_of(doc, record, before)
	own, texts = blocks.split(script)
	own_source, added = provenance.trusted_source(record, script), provenance.added_sources(record, script)

	def apply(look: Any) -> tuple:
		return patching.apply(
			before,
			ops,
			page_key=(record or {}).get("page_key") or doc.name,
			look=look,
			source=own_source,
			named=added,
			page={"title": doc.page_title, "route": doc.route},
		)

	stored_look = design.resolve((record or {"plan": {}})["plan"].get("design") or provenance.site_design())
	if provenance.state(record, before) == provenance.HUF:
		after, diff, sources = apply(stored_look)
	else:
		try:  # somebody else gave this page its look: new sections follow what is on it now
			after, diff, sources = apply(design.from_tree(before, drafts.colour_tokens()))
		except BuilderError as exc:
			if exc.code != "compile_failed":
				raise
			after, diff, sources = apply(stored_look)  # the page has styles a compiled section may not carry
	fresh = {name: source for name, source in sources.items() if name not in added}
	wanted = {name: text for name, text in texts.items() if name in sources or name not in added}
	for name, source in fresh.items():
		text = blocks.block_text(source, name)
		if texts.get(name, text) != text:
			raise BuilderError(
				"edited_source",
				"The page already reads this source, and somebody changed that part of its data script by hand.",
				"Keep it, or remove that block from the page's data script in Builder first.",
			)
		wanted[name] = text
	if fresh:
		blocks.require_extendable(own, wanted)
	new_script = script if wanted == texts else blocks.join(own, wanted)
	findings = _quality(after, doc.route, _doc_meta(doc), _look(doc.name))
	for source in fresh.values():
		findings += source_findings(source, exposure(source))
	if not dry_run and (after != before or new_script != script):
		doc = drafts.save_draft(doc, before, after, new_script, sources)
	out = {
		"page": doc.name,
		"revision": drafts.revision_of(doc),
		"digest": drafts.page_digest(drafts.content_of(doc, new_script), after),
		"diff": diff,
		"findings": findings,
		"dry_run": bool(dry_run),
		"published": bool(doc.get("published")),
	}
	if fresh:
		out["exposure"] = publishing.describe(own, own_source, sources)
		out["data_waits_for_publish"] = drafts.is_served(doc)
	return out


def check(page: str) -> dict[str, Any]:
	"""Findings on the stored working tree, Builder's own lint when it has one, and a real server-side render."""
	doc = drafts.load(page)
	tree = drafts.tree_of(doc)
	out: dict[str, Any] = {
		"page": doc.name,
		"route": doc.route,
		"published": bool(doc.get("published")),
		"revision": drafts.revision_of(doc),
		"findings": _quality(tree, doc.route, _doc_meta(doc), _look(doc.name)),
		"rendered": _render(doc, tree),
	}
	if lint_available():
		try:
			out["lint"] = frappe.get_attr("builder.lint.lint_page")(doc.name)
		except Exception as exc:  # noqa: BLE001 - advice only; its rules differ between versions
			out["lint"] = {"unavailable": type(exc).__name__}
	return out


def _render(doc: Any, tree: list[dict]) -> dict[str, Any]:
	"""Render the draft as Builder does, with the data script that goes live with it."""
	try:
		text = preview.render(doc)
	except BuilderError as exc:
		return {"ok": False, "error": exc.code, "message": str(exc), "h1": 0, "sections": 0, "bytes": 0}
	except Exception as exc:  # noqa: BLE001 - a page that does not render is the finding
		return {"ok": False, "error": type(exc).__name__, "h1": 0, "sections": 0, "bytes": 0}
	h1 = len(re.findall(r"<h1[\s>]", text))
	sections = len(re.findall(r'\sdata-section="', text))
	always = sum(
		1
		for section in (tree[0].get("children") or [] if tree else [])
		if (section.get("customAttributes") or {}).get("data-section") and not section.get("visibilityCondition")
	)
	return {"ok": sections >= always and "<body" in text, "h1": h1, "sections": sections, "bytes": len(text.encode())}


def publish_review(page: str, revision: str, home: bool = False) -> dict[str, Any]:
	"""What the approval must show. Nothing is written."""
	return publishing.review(page, revision, home)


def publish(page: str, revision: str, digest: str, home: bool = False) -> dict[str, Any]:
	"""Publish the reviewed content. The caller must already hold a person's approval of this digest and of ``home``."""
	return publishing.publish(page, revision, digest, home)


__all__ = [
	"BuilderError",
	"SpecError",
	"catalog",
	"check",
	"create",
	"example",
	"inspect",
	"patch",
	"publish",
	"publish_review",
	"read",
	"validate",
]
