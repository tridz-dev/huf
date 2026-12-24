# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt


"""Studio adapter: the DeskAI authoring engine, called without a DeskAI conversation.

Every function acts as ``frappe.session.user`` (the key's user) and leaves permission checks to the engine and to
Studio. The results have the shape of ``builder_authoring.service`` so that both surfaces read the same.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

import frappe

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.quality.checks import check_compiled_page, check_studio_plan, field_types_for_plan
from huf.ai.deskai.restore import studio_draft, studio_patch
from huf.ai.deskai.studio_authoring import drafts, existing_app, plan_store
from huf.ai.deskai.studio_authoring.blocks._routes import is_record_route
from huf.ai.deskai.studio_authoring.plan import validate_plan
from huf.ai.external.pages.errors import STALE_FIX, PageError, parse, row, translate
from huf.ai.external.pages.studio_spec import is_plan, to_plan, unwrap

PAGE, APP = "Studio Page", "Studio App"
MAX_FINDINGS = 12
OUTLINE_BYTES = 4096


def require_studio() -> None:
	if not frappe.db.exists("DocType", PAGE) or not studio_draft.studio_draft_supported():
		raise PageError("studio_missing", "This site has no supported version of Frappe Studio.")


# --------------------------------------------------------------------------- plan
def _reviewed(spec: Any) -> tuple[dict, dict | None, str | None]:
	"""(validated plan, archetype params, existing app name). The same path for validate and create."""
	require_studio()
	plan, params = to_plan(spec)
	existing = existing_app.find(plan)
	if existing and _asks_new(spec):
		raise PageError(
			"invalid_spec",
			"1 problem(s). Fix all of them and call again.",
			[row("app", "conflict", f"The app {existing!r} exists already.", f"Use app '{existing}' to add pages to it, or another title.")],
		)
	if existing:
		if existing_app.authorize(existing).get("owner") != frappe.session.user:
			raise PageError(
				"permission_denied", f"The app {existing!r} belongs to another user.",
				fix="Its owner can add the page, or use a new app.",
			)
	else:
		_require_new_app()
	if any(isinstance(page, dict) and page.get("guest_access") for page in plan.get("pages") or []):
		raise PageError(
			"unsupported", "Studio pages made here are for signed-in users.",
			fix="Drop guest_access, or use surface 'builder' for a public page.",
		)
	review = validate_plan(plan, existing_app=bool(existing))
	if existing:
		existing_app.check_conflicts(existing, review)
	return review, params, existing


def _asks_new(spec: Any) -> bool:
	inner = spec.get("params", spec) if isinstance(spec, dict) else {}
	app = inner.get("app") if isinstance(inner, dict) else None
	return isinstance(app, str) and app.strip().startswith("new:")


def _require_new_app() -> None:
	"""A new app needs Studio's own create permission and the System Manager role."""
	if "System Manager" not in frappe.get_roles(frappe.session.user):
		raise PageError(
			"permission_denied",
			"Creating a new Studio app needs the System Manager role.",
			fix="Add pages to an app you own, or use a key of a System Manager.",
		)
	for doctype in (APP, PAGE):
		if not frappe.has_permission(doctype, "create"):
			raise PageError("permission_denied", f"You may not create a {doctype} on this site.")


def _outline(review: dict) -> list[str]:
	out = []
	for page in review["pages"]:
		blocks = [
			f"{block['kind']}({block['binding']})" if isinstance(block.get("binding"), str) else block["kind"]
			for block in page.get("layout") or []
		]
		out.append(f"{page['route']} {page['title']}: {', '.join(blocks)}")
	return out


def _exposure(review: dict) -> dict[str, Any]:
	return {
		"guest_visible": False,
		"doctypes": sorted({binding["doctype"] for binding in review.get("bindings", [])}),
		"note": "Signed-in users only; each person sees only records they may read.",
	}


def validate(spec: Any) -> dict[str, Any]:
	try:
		review, _, existing = _reviewed(spec)
	except (ContractError, PageError) as exc:
		err = translate(exc)
		errors = getattr(err, "errors", None) or [row("spec", err.code, err.message, getattr(err, "fix", None))]
		return {"ok": False, "errors": errors}
	return {
		"ok": True,
		"mode": "add_pages" if existing else "create_app",
		"app": existing or review["app"]["slug"],
		"outline": _outline(review),
		"findings": _short(check_studio_plan(review), compiled=not is_plan(unwrap(spec))),
		"digest": plan_store.digest(review),
		"exposure": _exposure(review),
	}


def create(spec: Any) -> dict[str, Any]:
	review, params, _ = _reviewed(spec)
	result = drafts.create_draft(review, **({"params": params} if params else {}))
	pages = []
	for made in result["pages"]:
		doc = frappe.get_doc(PAGE, made["name"])
		pages.append(
			{"page": doc.name, "title": doc.page_title, "route": _route(result["app"], doc.route),
				"revision": str(doc.modified), "digest": digest(doc), "preview_url": _preview(doc)}
		)
	first = pages[0]
	return {
		"app": result["app"],
		**{key: first[key] for key in ("page", "route", "revision", "digest", "preview_url")},
		**({"pages": pages} if len(pages) > 1 else {}),
		**({"navigation_updated": result["navigation_updated"]} if result.get("navigation_updated") else {}),
		"editor_url": frappe.utils.get_url(f"/studio/app/{result['app']}"),
		"findings": _short(check_studio_plan(review), compiled=not is_plan(unwrap(spec))),
		"exposure": _exposure(review),
		"published": False,
	}


# --------------------------------------------------------------------------- helpers
def _short(findings: list[dict], *, compiled: bool) -> list[dict]:
	"""Findings the caller can act on, each message once.

	``compiled``: Huf wrote the layout from archetype parameters. Its empty states and per-option counts are the
	compiler's choice, and no parameter changes them, so reporting them would only cost the agent a useless round.
	"""
	keep, out, seen = ("check", "where", "message", "fix"), [], set()
	for item in findings:
		own = item["check"] == "empty_state" or str(item.get("where")).startswith("binding:count_")
		if (compiled and own) or (item["check"], item["message"]) in seen:
			continue
		seen.add((item["check"], item["message"]))
		out.append({k: item[k] for k in keep if item.get(k)})
	return out[:MAX_FINDINGS]


def outline(tree: list[dict], depth: int = 0) -> list[str]:
	"""``compact_tree`` as indented lines: id, component and the words on it. Containers with one child are skipped."""
	lines = []
	for node in tree:
		props = {k: v for k, v in (node.get("p") or {}).items() if k not in ("tag", "fontSize", "variant", "size")}
		children = node.get("c") or []
		show = bool(props) or "more" in node or len(children) != 1
		if show:
			facts = " ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in props.items())
			more = f"(+{node['more']} inside)" if "more" in node else ""
			lines.append(" ".join(p for p in ("  " * depth + node["id"], node["n"], facts, more) if p))
		lines += outline(children, depth + (1 if show else 0))
	return lines


def _outline_text(root: list, depth: int | None) -> tuple[str, bool]:
	for budget in (3 * OUTLINE_BYTES, 2 * OUTLINE_BYTES, OUTLINE_BYTES):
		tree = studio_patch.compact_tree(root, budget=budget, depth=depth)
		text = "\n".join(outline(tree["tree"]))
		if len(text.encode()) <= OUTLINE_BYTES:
			break
	return text, bool(tree["truncated"])


def _route(app_route: str, page_route: str) -> str:
	return f"/{app_route}{page_route if page_route != '/' else ''}"


def _app_route(doc: Any) -> str:
	return frappe.db.get_value(APP, doc.studio_app, "route") or doc.studio_app


def _preview(doc: Any) -> str:
	return frappe.utils.get_url("/dev" + _route(_app_route(doc), _sample_route(doc)))


def _sample_route(doc: Any) -> str:
	"""The page's route; a record page opens on the caller's latest record, since its route is only a pattern."""
	if not is_record_route(doc.route):
		return doc.route
	source = next((r for r in doc.get("resources") or [] if r.get("document_type") and (_loads(r.get("filters")) or {}).get("name")), None)
	try:
		found = frappe.get_list(source.get("document_type"), pluck="name", limit=1, order_by="modified desc") if source else []
	except frappe.PermissionError:
		found = []
	return doc.route.rsplit(":", 1)[0] + quote(str(found[0]), safe="") if found else doc.route


def blocks_of(doc: Any) -> list:
	return studio_draft._decode_blocks(doc.draft_blocks or doc.blocks)


def _loads(value: Any) -> Any:
	try:
		return json.loads(value) if isinstance(value, str) and value else (value or None)
	except ValueError:
		return value


def digest(doc: Any) -> str:
	"""Everything a visitor would get from this draft: blocks, data sources, script, variables, route, access."""
	resources = [
		{key: _loads(r.get(key)) for key in ("resource_name", "resource_type", "document_type", "fields", "filters", "limit", "sort_field", "sort_order", "url", "method", "params", "transform")}
		for r in doc.get("resources") or []
	]
	variables = [[v.get("variable_name"), v.get("variable_type"), v.get("initial_value")] for v in doc.get("variables") or []]
	return plan_store.digest(
		{
			"blocks": blocks_of(doc), "resources": resources, "variables": variables, "script": doc.get("script") or "",
			"title": doc.page_title, "route": doc.route, "allow_guest": int(doc.get("allow_guest") or 0),
		}
	)


def load(page: Any, *, write: bool = False) -> Any:
	"""The page by name or by ``<app>/<route>``. Unknown and unreadable look the same."""
	require_studio()
	name = str(page or "").strip()
	if not frappe.db.exists(PAGE, name) and "/" in name:
		app, _, route = name.strip("/").partition("/")
		name = frappe.db.get_value(PAGE, {"studio_app": app, "route": f"/{route}"}, "name") or name
	missing = PageError("not_found", f"Studio page {name[:80]!r} was not found.", fix="huf_page_inspect lists the pages.")
	if not name or not frappe.db.exists(PAGE, name):
		raise missing
	doc = frappe.get_doc(PAGE, name)
	app = frappe.get_doc(APP, doc.studio_app)
	if not (doc.has_permission("read") and app.has_permission("read")):
		raise missing
	if write:
		if not (doc.has_permission("write") and app.has_permission("write")):
			raise PageError("permission_denied", "You may read this page but not change it.")
		if doc.is_standard or app.is_standard:
			raise PageError("unsupported", "This page belongs to a file-backed app. Change it in the app's source files.")
	return doc


# --------------------------------------------------------------------------- read, patch, check
def read(page: Any, block: str | None = None, depth: int | None = None) -> dict[str, Any]:
	doc = load(page)
	blocks = blocks_of(doc)
	root = [studio_patch.find_block(blocks, block)[0]] if block else blocks
	text, truncated = _outline_text(root, depth)
	return {
		"page": doc.name,
		"app": doc.studio_app,
		"title": doc.page_title,
		"route": _route(_app_route(doc), doc.route),
		"published": bool(doc.published),
		"has_draft": bool(doc.draft_blocks),
		"revision": str(doc.modified),
		"digest": digest(doc),
		"provenance": plan_store.load_for_studio_page(doc.name)[1],
		"resources": [
			{"name": r.get("resource_name"), "doctype": r.get("document_type"), "filters": _loads(r.get("filters"))}
			for r in doc.get("resources") or [] if r.get("document_type")
		],
		"outline": text,
		**({"truncated": "read one block to see inside it"} if truncated else {}),
	}


def patch(page: Any, revision: str, ops: list, dry_run: bool = False) -> dict[str, Any]:
	doc = load(page, write=True)
	ops = [_same_names(op) for op in ops]
	if doc.published:
		live = [
			row(f"ops[{i}]", "unsupported", "On a published page a filter change is live at once, without review.",
				"Unpublish in Studio first, or leave the filter.")
			for i, op in enumerate(ops) if isinstance(op, dict) and op.get("op") == "set_filter"
		]
		if live:
			raise PageError("unsupported", "set_filter is refused on a published page.", live)
	if str(revision) != str(doc.modified):
		raise PageError("stale_revision", "The page changed since that revision.", fix=STALE_FIX)
	payload = {
		"version": studio_draft.VERSION, "app_name": doc.studio_app, "page_name": doc.name,
		"ops": ops, "known_modified": str(revision),
	}
	try:
		diff = studio_draft.preview_patch(payload)
	except ContractError as exc:
		raise _every_op_error(doc, ops, exc) from exc
	result: dict[str, Any] = {"page": doc.name, "diff": diff}
	if dry_run:
		return {**result, "dry_run": True, "revision": str(doc.modified)}
	saved = studio_draft.apply_patch_to_draft(payload)
	doc = frappe.get_doc(PAGE, doc.name)
	return {
		**result, "revision": saved["known_modified"], "digest": digest(doc),
		"findings": _findings(doc), "published": bool(doc.published), "draft_only": True,
	}


def _same_names(op: Any) -> Any:
	"""``block`` is the shared name of the target; the Studio engine calls it ``target``."""
	if isinstance(op, dict) and "block" in op and "target" not in op:
		return {("target" if key == "block" else key): value for key, value in op.items()}
	return op


def _every_op_error(doc: Any, ops: list, first: ContractError) -> PageError:
	"""The engine stops at the first bad op; try each one so that all problems come back together."""
	errors, tree, rows_ = [], blocks_of(doc), studio_draft._resource_rows(doc)
	for index, op in enumerate(ops):
		try:
			tree, rows_, _ = studio_patch.apply_patch(tree, rows_, [op], field_ok=studio_draft._field_readable)
		except ContractError as exc:
			text = str(exc).removeprefix("ops[0]").removeprefix(".op").strip(" :")
			errors.append({**parse(text), "path": f"ops[{index}]"})
	errors = errors or [parse(str(first))]
	return PageError("invalid_ops", f"{len(errors)} of {len(ops)} op(s) refused; nothing was changed.", errors)


def _findings(doc: Any) -> list[dict]:
	bindings = [
		{"doctype": r.get("document_type"), "fields": [f for f in _loads(r.get("fields")) or [] if isinstance(f, str)]}
		for r in doc.get("resources") or [] if r.get("document_type")
	]
	types = field_types_for_plan({"bindings": bindings})
	compiled = plan_store.load_for_studio_page(doc.name)[1] == plan_store.HUF_PLAN
	return _short(check_compiled_page(blocks_of(doc), route=doc.route, field_types=types), compiled=compiled)


def check(page: Any) -> dict[str, Any]:
	from huf.ai.external.pages.studio_publish import build_state

	doc = load(page)
	return {
		"page": doc.name,
		"route": _route(_app_route(doc), doc.route),
		"published": bool(doc.published),
		"has_draft": bool(doc.draft_blocks),
		"revision": str(doc.modified),
		"findings": _findings(doc),
		"sources": [_probe(r) for r in doc.get("resources") or [] if r.get("resource_type") == "Document List"],
		"build": build_state(doc.studio_app),
		"preview_url": _preview(doc),
		"rendered": {"ok": None, "note": "Not rendered here; open preview_url signed in."},
	}


def _probe(resource: Any) -> dict[str, Any]:
	"""Run one data source as the caller, so a wrong filter or missing permission shows before anyone opens the page."""
	out = {"name": resource.get("resource_name"), "doctype": resource.get("document_type")}
	filters = _loads(resource.get("filters")) or {}
	if "{{" in json.dumps(filters, default=str):
		return {**out, "ok": None, "note": "filtered by a control on the page"}
	try:
		found = frappe.get_list(out["doctype"], filters=filters, fields=["name"], limit_page_length=resource.get("limit") or 20)
	except Exception as exc:  # noqa: BLE001 - the answer is the finding
		return {**out, "ok": False, "error": translate(exc).message}
	return {**out, "ok": True, "rows": len(found)}
