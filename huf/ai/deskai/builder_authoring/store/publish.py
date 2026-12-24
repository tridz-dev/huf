"""Publishing: what a person has to know before saying yes, and the publish itself bound to what they saw."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai.builder_authoring.availability import PAGE
from huf.ai.deskai.builder_authoring.compile import has_custom_code
from huf.ai.deskai.builder_authoring.data import blocks, merge_exposures
from huf.ai.deskai.builder_authoring.data.source import route_variables
from huf.ai.deskai.builder_authoring.errors import BuilderError, Collector, SpecError
from huf.ai.deskai.builder_authoring.store import drafts, provenance
from huf.ai.deskai.builder_authoring.store.source_access import require_readable_sources

UNKNOWN = "This page has a hand-written data script. Huf cannot tell which records it shows; read it first."


def review(page: str, revision: str) -> dict[str, Any]:
	"""Everything the approval shows. Reads only."""
	return _review(_ready(page, revision, lock=False))


def _ready(page: str, revision: str, *, lock: bool) -> Any:
	if not isinstance(revision, str) or not revision:
		raise BuilderError("stale_revision", "A revision is required.", "Read the page first.")
	doc = drafts.load(page, "write", revision=revision, lock=lock)
	if not drafts.tree_of(doc):
		raise BuilderError("empty_page", "This page has no content to publish.")
	if doc.get("published") and not drafts.has_draft(doc) and not drafts.waits(doc):
		raise BuilderError("nothing_to_publish", "This page is live and has no unpublished changes.")
	require_readable_sources(doc)
	from huf.ai.deskai.builder_authoring.validator import check_free

	problems = Collector()
	check_free(doc.route, problems, page=doc.name)
	if problems.errors:
		raise SpecError(problems.errors)
	return doc


def _review(doc: Any) -> dict[str, Any]:
	tree = drafts.tree_of(doc)
	return {
		"page": doc.name,
		"title": doc.page_title,
		"route": doc.route,
		"digest": drafts.digest_of(doc),
		"revision": drafts.revision_of(doc),
		"exposure": page_exposure(doc),
		"custom_code": _custom_code(doc, tree),
		"guest_visible": not doc.get("authenticated_access"),
		"replaces_live": bool(doc.get("published")),
		"provenance": provenance.state(provenance.recall(doc.name), tree),
		"preview_url": drafts.preview_url(doc),
		"becomes_home": becomes_home(doc),
	}


def _custom_code(doc: Any, tree: list[dict]) -> bool:
	"""Scripts anywhere: page head and body, linked client scripts, blocks, and the components the page uses."""
	if doc.get("head_html") or doc.get("body_html") or doc.get("client_scripts") or has_custom_code(tree):
		return True
	return any(script or has_custom_code(drafts.component_tree(block)) for _, block, script in drafts.components(tree))


def page_exposure(doc: Any) -> dict[str, Any] | None:
	"""Public records of the page after its next publish."""
	record = provenance.recall(doc.name)
	script = drafts.script_of(doc, record)
	own, texts = blocks.split(script)
	added = provenance.added_sources(record, script)
	changed = "".join(text for name, text in texts.items() if name not in added)  # a block somebody edited
	return describe(own + changed, None if changed else provenance.trusted_source(record, script), added)


def describe(own: str, own_source: Any, added: Mapping[str, Any]) -> dict[str, Any] | None:
	"""A script Huf did not generate is reported as unknown, never as safe."""
	unknown = bool(own.strip()) and not own_source
	return merge_exposures([*([own_source] if own_source else []), *added.values()], unknown=UNKNOWN if unknown else None)


def becomes_home(doc: Any) -> bool:
	"""Whether publishing makes this the site's home page: Builder does that for the only live page of a site."""
	if not callable(getattr(doc, "claim_site_root", None)):
		return False
	if doc.get("is_template") or doc.get("authenticated_access") or route_variables(doc.route):
		return False
	if frappe.db.exists(PAGE, {"published": 1, "is_template": 0, "name": ["!=", doc.name]}):
		return False
	try:
		return not frappe.get_attr(
			"builder.builder.doctype.builder_settings.builder_settings.site_has_home_page"
		)()
	except Exception:  # noqa: BLE001 - other Builder version: say it may happen
		return True


def publish(page: str, revision: str, digest: str) -> dict[str, Any]:
	"""Publish exactly the reviewed content, or refuse. The row stays locked from the check to the write."""
	doc = _ready(page, revision, lock=True)
	if drafts.digest_of(doc) != digest:
		raise BuilderError("stale_digest", "The page is not the one that was reviewed.", "Review it again.")
	with drafts.all_or_nothing("huf_builder_publish"):
		stored, script = doc.get("page_data_script") or "", drafts.script_of(doc)
		if script != stored:
			doc.page_data_script = script  # publish() saves it together with the blocks
		doc.publish()
		if script != stored:
			provenance.settle(doc.name, script)
	live = frappe.get_doc(PAGE, doc.name)
	if not live.get("published"):
		raise BuilderError("not_published", "Builder did not publish the page.")
	return {
		"page": live.name,
		"published": True,
		"route": live.route,
		"url": frappe.utils.get_url("/" + live.route),
		"revision": drafts.revision_of(live),
		"digest": drafts.digest_of(live),
	}
