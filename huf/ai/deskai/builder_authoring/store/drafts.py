"""Loads Builder pages and writes drafts. A page that visitors can open only ever gets a new ``draft_blocks``."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

import frappe

from huf.ai.deskai.builder_authoring.availability import (
	PAGE,
	builder_path,
	require_builder,
	require_permission,
)
from huf.ai.deskai.builder_authoring.compile import walk
from huf.ai.deskai.builder_authoring.errors import BuilderError
from huf.ai.deskai.builder_authoring.store import provenance
from huf.ai.deskai.studio_authoring.plan_store import canonical, digest

# Everything a visitor can be affected by. A change to any of these makes an approval stale.
DIGEST_FIELDS = (
	"route", "page_title", "page_data_script", "meta_description", "meta_image", "canonical_url", "language", "favicon",
	"disable_indexing", "authenticated_access", "head_html", "body_html",
)  # fmt: skip


def load(page: Any, ptype: str = "read", *, revision: str | None = None, lock: bool = False) -> Any:
	"""The page document, after the caller's permission and, when given, the revision were checked."""
	require_builder()
	if not isinstance(page, str) or not page or not frappe.db.exists(PAGE, page):
		require_permission("read")
		raise BuilderError("unknown_page", f"Builder page {page!r} does not exist.")
	doc = frappe.get_doc(PAGE, page, for_update=True) if lock else frappe.get_doc(PAGE, page)
	require_permission("read", doc)
	if ptype != "read":
		require_permission(ptype, doc)
		if doc.get("is_template") or doc.get("is_standard"):
			raise BuilderError("locked_page", "Template pages and pages packaged with an app cannot be changed here.")
	if revision is not None and revision != revision_of(doc):
		raise BuilderError(
			"stale_revision", "The page changed since you read it.", "Read it again and use the new revision."
		)
	return doc


def revision_of(doc: Any) -> str:
	"""``modified`` as text, the same before and after a reload."""
	return str(doc.get("modified")).removesuffix(".000000")


def tree_of(doc: Any) -> list[dict[str, Any]]:
	"""The working tree: the draft, or the live blocks when there is no draft."""
	for field in ("draft_blocks", "blocks"):
		value = doc.get(field)
		if isinstance(value, str):
			try:
				value = json.loads(value or "[]")
			except (ValueError, RecursionError) as exc:
				raise BuilderError("broken_page", "The blocks of this page are not valid JSON.") from exc
		if value:
			tree = value if isinstance(value, list) else [value]
			if not _well_formed(tree):
				raise BuilderError("broken_page", "The blocks of this page are damaged.", "Repair it in the Builder editor.")
			return tree
	return []


def _well_formed(tree: list) -> bool:
	"""Every block is an object and every children a list, so that readers need no guards."""
	waiting = list(tree)
	while waiting:
		block = waiting.pop()
		if not isinstance(block, dict) or not isinstance(block.get("children") or [], list):
			return False
		waiting += block.get("children") or []
	return True


def has_draft(doc: Any) -> bool:
	return bool(doc.get("draft_blocks")) and doc.get("draft_blocks") != "[]"


def is_served(doc: Any) -> bool:
	"""Live and staging pages both answer at their route, with the data script as it is stored."""
	return bool(doc.get("published") or doc.get("staging"))


def script_of(doc: Any, record: Mapping[str, Any] | None = None, tree: Any = None) -> str:
	"""The data script that goes with the working tree: what publish() will store."""
	record = record or provenance.recall(doc.name)
	return provenance.working_script(record, doc.get("page_data_script") or "", tree if tree is not None else tree_of(doc))


def digest_of(doc: Any) -> str:
	"""Digest of what the next publish makes live."""
	tree = tree_of(doc)
	return page_digest(content_of(doc, script_of(doc, None, tree)), tree)


def content_of(doc: Any, script: str) -> dict[str, Any]:
	"""The digest fields of a page as they are once ``script`` is its data script."""
	return {**{key: doc.get(key) for key in (*DIGEST_FIELDS, "client_scripts")}, "page_data_script": script}


def page_digest(values: Mapping[str, Any] | Any, tree: list[dict]) -> str:
	"""sha256 over the working tree, every field that goes live with it, and the shared documents it runs."""
	content = {field: values.get(field) or "" for field in DIGEST_FIELDS}
	scripts = [_shared("Builder Client Script", row.get("builder_script")) for row in values.get("client_scripts") or []]
	return digest({"tree": tree, "scripts": scripts, "components": components(tree), **content})


def _shared(doctype: str, name: Any) -> list[Any]:
	"""[name, *contents] of a document that pages share, so that editing it changes their digest."""
	fields = {"Builder Client Script": ["script_type", "script"], "Builder Component": ["block", "component_data_script"]}[doctype]
	row = frappe.db.get_value(doctype, name, fields, as_dict=True) or {}
	return [name, *[row.get(field) or "" for field in fields]]


def components(tree: list[dict]) -> list[list[Any]]:
	"""[name, block JSON, data script] of every component the tree uses, nested ones included."""
	found: dict[str, list[Any]] = {}
	waiting = [tree]
	while waiting:
		for block in walk(waiting.pop()):
			name = str(block.get("extendedFromComponent") or "")
			if name and name not in found:
				found[name] = _shared("Builder Component", name)
				waiting.append(component_tree(found[name][1]))
	return [found[name] for name in sorted(found)]


def colour_tokens() -> dict[str, str]:
	"""{token handle: colour} of the site, so that a look read from a page can be checked for contrast."""
	if not frappe.db.exists("DocType", "Builder Token"):
		return {}
	rows = frappe.get_all("Builder Token", filters={"type": "Color"}, fields=["name", "value"], limit=500)
	return {row["name"]: row["value"] for row in rows if row.get("value")}


def component_tree(text: Any) -> list[dict]:
	"""The blocks of a component definition; an unreadable one has none."""
	try:
		tree = [json.loads(text or "{}")]
	except (ValueError, RecursionError):
		return []
	return tree if _well_formed(tree) else []


def page_values(plan: Mapping[str, Any], script: str) -> dict[str, Any]:
	"""Field values of a new page; blocks excluded."""
	meta = plan["meta"]
	values: dict[str, Any] = {
		"page_title": plan["title"],
		"route": plan["route"],
		"page_data_script": script,
		"meta_description": meta["description"],
		"disable_indexing": int(meta["noindex"]),
	}
	if meta["image"]:
		values["meta_image"] = meta["image"]
	if meta["language"]:
		values["language"] = meta["language"]
	return values


@contextmanager
def all_or_nothing(name: str) -> Iterator[None]:
	"""A failure inside leaves no row behind, even when the caller catches it and commits."""
	frappe.db.savepoint(name)
	try:
		yield
	except Exception:
		frappe.db.rollback(save_point=name)
		raise


def insert_page(plan: Mapping[str, Any], spec: Any, tree: list[dict], script: str) -> Any:
	"""Insert an unpublished page that holds the tree as a draft only."""
	require_permission("create")
	with all_or_nothing("huf_builder_page"):
		doc = frappe.get_doc(
			{"doctype": PAGE, "published": 0, "draft_blocks": canonical(tree), **page_values(plan, script)}
		)
		doc.insert()
		if doc.get("published") or doc.get("route") != plan["route"]:
			raise BuilderError("not_saved_as_reviewed", "The site changed the page while saving it. Nothing was created.")
		provenance.remember(provenance.make_record(doc.name, plan, spec, tree, script))
	return frappe.get_doc(PAGE, doc.name)


def save_draft(doc: Any, before: list[dict], after: list[dict], script: str, sources: Mapping[str, Any]) -> Any:
	"""Write the draft tree, and the data script unless visitors can open the page: then it waits in Huf's record.

	``save`` rejects a document that changed since it was loaded.
	"""
	stored = doc.get("page_data_script") or ""
	record = provenance.recall(doc.name)
	if record is None and script != stored:
		record = provenance.external_record(doc.name)
	if not is_served(doc) and script != stored:
		doc.page_data_script = stored = script
	live = (doc.get("blocks"), doc.get("page_data_script"), doc.get("published"))
	with all_or_nothing("huf_builder_patch"):
		doc.draft_blocks = canonical(after)
		doc.save()
		if (doc.get("blocks"), doc.get("page_data_script"), doc.get("published")) != live:
			raise BuilderError("not_saved_as_reviewed", "The site changed more than the draft. Nothing was saved.")
		record = provenance.after_patch(record, before, after)
		if record:
			provenance.remember(provenance.with_sources(record, sources, stored, script))
	return frappe.get_doc(PAGE, doc.name)


def preview_url(doc: Any) -> str:
	"""Builder's own preview; Huf's for a page with data, which knows a waiting script and checks who may see it."""
	tree = tree_of(doc)
	data = script_of(doc, None, tree) or any(script for _, _, script in components(tree))
	method = "huf.ai.deskai.builder_authoring.store.preview.page" if data else "builder.api.get_page_preview_html"
	return f"/api/method/{method}?page={doc.name}"


def waits(doc: Any) -> bool:
	"""Whether publishing also replaces the data script."""
	return script_of(doc) != (doc.get("page_data_script") or "")


def editor_url(page: str) -> str:
	return f"/{builder_path()}/page/{page}"
