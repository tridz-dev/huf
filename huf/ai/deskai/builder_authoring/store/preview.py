"""Renders the working state of a page: draft blocks together with the data script that will go live with them."""

from __future__ import annotations

import inspect
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai.builder_authoring.availability import PAGE
from huf.ai.deskai.builder_authoring.data.source import filter_rows
from huf.ai.deskai.builder_authoring.errors import BuilderError
from huf.ai.deskai.builder_authoring.store import drafts, provenance
from huf.ai.deskai.builder_authoring.store.source_access import CODE, require_readable_sources
from huf.ai.deskai.contracts import user_message


@frappe.whitelist(methods=["GET"])
def page(page: str) -> Any:
	"""The draft as HTML for somebody who may read it. Builder's own preview cannot show a waiting data script."""
	if not frappe.has_permission(PAGE, "read", doc=page):
		frappe.throw("You cannot preview this page", frappe.PermissionError)
	try:
		html = render(drafts.load(page))
	except BuilderError as exc:
		frappe.throw(user_message(exc), frappe.PermissionError if exc.code == CODE else frappe.ValidationError)
	from werkzeug.wrappers import Response

	return Response(html, content_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})


def render(doc: Any) -> str:
	"""HTML of the draft; a record page shows its first public record. Leaves request and form values as they were."""
	require_readable_sources(doc)
	variables, script = route_values(doc), drafts.script_of(doc)
	request, form = getattr(frappe.local, "request", None), getattr(frappe.local, "form_dict", None)
	try:
		if script != (doc.get("page_data_script") or ""):
			return _render_with(doc, script, variables)
		if "route_variables" in inspect.signature(doc.get_preview_html).parameters:
			return doc.get_preview_html(route_variables=variables)
		frappe.local.form_dict = frappe._dict({**(form or {}), **variables})
		return doc.get_preview_html()
	finally:
		frappe.local.request, frappe.local.form_dict = request, form


def route_values(doc: Any) -> dict[str, Any]:
	"""{route variable: key of the first public record} for a record page."""
	record, script = provenance.recall(doc.name), drafts.script_of(doc)
	own = provenance.trusted_source(record, script)
	for source in [*([own] if own else []), *provenance.added_sources(record, script).values()]:
		if source["mode"] == "detail" and source.get("param"):
			rows = frappe.get_list(source["doctype"], filters=filter_rows(source), fields=[source["key"]], limit=1)
			if rows:
				return {source["param"]: rows[0][source["key"]]}
	return {}


def _render_with(doc: Any, script: str, variables: Mapping[str, Any]) -> str:
	"""Builder's own renderer on a copy of the document that is never saved and never cached."""
	from builder.builder.doctype.builder_page.builder_page import BuilderPageRenderer
	from frappe.utils import set_request

	copied = frappe.get_doc(PAGE, doc.name)
	copied.page_data_script = script

	class Renderer(BuilderPageRenderer):
		def get_html(self):
			self.doc = copied
			self.init_context()
			self.update_context()
			self.post_process_context()
			return frappe.get_template(self.template_path).render(self.context)

	form = dict(getattr(frappe.local, "form_dict", None) or {})
	set_request(method="GET", path=f"/{doc.route or ''}")
	frappe.local.request.for_preview = True
	frappe.local.no_cache = 1
	frappe.local.form_dict = frappe._dict({**form, **variables})
	renderer = Renderer(path="")
	renderer.doctype, renderer.docname = PAGE, doc.name
	return str(renderer.render().data, "utf-8")
