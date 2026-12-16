"""Permission-checked, draft-only adapter for a narrow Studio section edit."""

# ruff: noqa: TRY003

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

import frappe
from frappe import _

from huf.ai.deskai.contracts import ContractError

VERSION = 1
FORBIDDEN_CONTENT = re.compile(
	r"<\s*/?\s*[a-zA-Z][^>]*>|javascript\s*:|<script|\bon\w+\s*=|\{\{.*?\}\}", re.I
)


def studio_draft_supported() -> bool:
	"""Return whether this installed Studio exposes the required v16 draft contract."""
	try:
		from frappe.studio.doctype.studio_page.studio_page import StudioPage
	except (ImportError, AttributeError):
		return False
	return callable(getattr(StudioPage, "save_draft", None)) and callable(
		getattr(StudioPage, "reject_if_stale", None)
	)


def read_page_preview(*, app_name: str, page_name: str) -> dict[str, Any]:
	"""Read the current draft tree for an explicitly identified page after permission checks."""
	page, app = _load_target(app_name, page_name)
	app.check_permission("read")
	page.check_permission("read")
	blocks = _decode_blocks(page.draft_blocks or page.blocks)
	return {
		"version": VERSION,
		"app_name": app.name,
		"page_name": page.name,
		"known_modified": str(page.modified),
		"blocks": blocks,
		"preview_supported": _preview_supported(),
	}


def preview_section_text(payload: Any) -> str:
	"""Return the current literal text after validating the entire proposed draft edit."""
	_, _, _, _, props = _prepare_edit(payload, for_update=False)
	return props["text"]


def update_section_text(payload: Any) -> dict[str, Any]:
	"""Update allowlisted text props on one existing section and save as an unpublished draft."""
	data, page, app, blocks, props = _prepare_edit(payload, for_update=True)
	props["text"] = data["text"]
	serialized = json.dumps(blocks, ensure_ascii=False, separators=(",", ":"))
	new_modified = page.save_draft(serialized, known_modified=data["known_modified"])
	return {
		"version": VERSION,
		"app_name": app.name,
		"page_name": page.name,
		"section_id": data["section_id"],
		"known_modified": str(new_modified),
		"draft_only": True,
		"published": bool(page.published),
	}


def _prepare_edit(payload: Any, *, for_update: bool):
	data = _validate_edit(payload)
	if not studio_draft_supported():
		raise ContractError("installed Studio does not support the native draft API")
	page, app = _load_target(data["app_name"], data["page_name"], for_update=for_update)
	app.check_permission("read")
	app.check_permission("write")
	page.check_permission("read")
	page.check_permission("write")
	# Native saves can export standard pages to disk outside the database transaction.
	if app.is_standard or page.is_standard:
		raise ContractError("Studio draft editing requires a database-backed app and page")
	page.reject_if_stale(data["known_modified"])
	blocks = _decode_blocks(page.draft_blocks or page.blocks)
	matches = [block for block in _walk(blocks) if block.get("componentId") == data["section_id"]]
	if len(matches) != 1:
		raise ContractError("section_id must identify exactly one existing block")
	section = matches[0]
	if section.get("componentName") not in {"container", "div"} or section.get("originalElement") != "div":
		raise ContractError("target block is not a supported HTML container")
	text_blocks = [
		block
		for block in _walk(section.get("children") or [])
		if block.get("componentId") == data["text_block_id"]
	]
	if len(text_blocks) != 1 or text_blocks[0].get("componentName") != "TextBlock":
		raise ContractError("text_block_id must identify one rendered TextBlock in the target section")
	text_block = text_blocks[0]
	props = text_block.get("componentProps")
	if not isinstance(props, dict) or not isinstance(props.get("text"), str):
		raise ContractError("target TextBlock must have a literal text value")
	if FORBIDDEN_CONTENT.search(props["text"]):
		raise ContractError("dynamic or active content cannot be edited")
	return data, page, app, blocks, props


def _load_target(app_name: str, page_name: str, *, for_update: bool = False):
	for name, value in (("app_name", app_name), ("page_name", page_name)):
		if not isinstance(value, str) or not value.strip():
			raise ContractError(f"{name} must be a non-empty string")
	if frappe.session.user == "Guest":
		frappe.throw(_("Authentication is required."), frappe.PermissionError)
	from frappe.studio.doctype.studio_page.studio_page import get_app_page

	if for_update:
		page = frappe.get_doc("Studio Page", page_name, for_update=True)
	else:
		page = get_app_page(app_name, page_name, cached=False)
	if page.studio_app != app_name:
		frappe.throw(_("Page does not belong to the requested app."), frappe.PermissionError)
	app = frappe.get_doc("Studio App", app_name)
	return page, app


def _preview_supported() -> bool:
	try:
		frappe.get_attr("frappe.studio.doctype.studio_page.studio_page.get_page")
	except (ImportError, AttributeError):
		return False
	return True


def _validate_edit(payload: Any) -> dict[str, Any]:
	if not isinstance(payload, Mapping):
		raise ContractError("studio edit must be an object")
	required = {"version", "app_name", "page_name", "section_id", "text_block_id", "text", "known_modified"}
	if set(payload) != required:
		raise ContractError("studio edit has missing or unrecognized fields")
	if type(payload["version"]) is not int or payload["version"] != VERSION:
		raise ContractError("unsupported contract version")
	for field in ("app_name", "page_name", "section_id", "text_block_id", "known_modified"):
		if not isinstance(payload[field], str) or not payload[field].strip():
			raise ContractError(f"{field} must be a non-empty string")
	text = payload["text"]
	if not isinstance(text, str) or not text.strip() or len(text) > 2000 or FORBIDDEN_CONTENT.search(text):
		raise ContractError("text must be bounded plain text without HTML or expressions")
	return dict(payload)


def _decode_blocks(value: Any) -> list[dict[str, Any]]:
	try:
		blocks = json.loads(value or "[]") if isinstance(value, str) else value
	except (TypeError, ValueError) as exc:
		raise ContractError("Studio page blocks are invalid JSON") from exc
	if not _valid_tree(blocks):
		raise ContractError("Studio page blocks must be a tree of objects")
	return blocks


def _valid_tree(blocks: Any) -> bool:
	return isinstance(blocks, list) and all(
		isinstance(block, dict) and ("children" not in block or _valid_tree(block["children"]))
		for block in blocks
	)


def _walk(blocks):
	for block in blocks:
		yield block
		children = block.get("children") or []
		if isinstance(children, list):
			yield from _walk(children)


# --------------------------------------------------------------------------- allowlisted patch
def _resource_rows(page) -> list[dict[str, Any]]:
	return [
		{
			"resource_name": row.get("resource_name"),
			"resource_type": row.get("resource_type"),
			"document_type": row.get("document_type"),
			"filters": row.get("filters"),
		}
		for row in page.get("resources") or []
	]


def _field_readable(doctype: str, fieldname: str) -> bool:
	from frappe.model import get_permitted_fields

	if not doctype or not frappe.db.exists("DocType", doctype):
		return False
	return fieldname == "name" or fieldname in set(get_permitted_fields(doctype))


def _prepare_patch(payload: Any, *, for_update: bool):
	from huf.ai.deskai.restore import studio_patch

	required = {"version", "app_name", "page_name", "ops", "known_modified"}
	if not isinstance(payload, Mapping) or set(payload) != required:
		raise ContractError("studio patch has missing or unrecognized fields")
	if type(payload["version"]) is not int or payload["version"] != VERSION:
		raise ContractError("unsupported contract version")
	for field in ("app_name", "page_name", "known_modified"):
		if not isinstance(payload[field], str) or not payload[field].strip():
			raise ContractError(f"{field} must be a non-empty string")
	ops = studio_patch.validate_ops(payload["ops"])
	if not studio_draft_supported():
		raise ContractError("installed Studio does not support the native draft API")
	page, app = _load_target(payload["app_name"], payload["page_name"], for_update=for_update)
	for permission in ("read", "write"):
		app.check_permission(permission)
		page.check_permission(permission)
	if app.is_standard or page.is_standard:
		raise ContractError("Studio draft editing requires a database-backed app and page")
	page.reject_if_stale(payload["known_modified"])
	blocks = _decode_blocks(page.draft_blocks or page.blocks)
	new_blocks, new_rows, diff = studio_patch.apply_patch(blocks, _resource_rows(page), ops, field_ok=_field_readable)
	return payload, page, app, new_blocks, new_rows, diff


def preview_patch(payload: Any) -> list[dict[str, Any]]:
	"""Validate the whole patch against the current draft and return the diff; writes nothing."""
	return _prepare_patch(payload, for_update=False)[5]


def apply_patch_to_draft(payload: Any) -> dict[str, Any]:
	"""Apply a validated patch and save it as an unpublished draft under the optimistic lock."""
	data, page, app, blocks, rows, diff = _prepare_patch(payload, for_update=True)
	by_name = {r["resource_name"]: r for r in rows}
	for child in page.get("resources") or []:
		new = by_name.get(child.get("resource_name"))
		if new is not None and new["filters"] != child.get("filters"):
			child.filters = new["filters"]
	serialized = json.dumps(blocks, ensure_ascii=False, separators=(",", ":"))
	new_modified = page.save_draft(serialized, known_modified=data["known_modified"])
	return {
		"version": VERSION,
		"app_name": app.name,
		"page_name": page.name,
		"known_modified": str(new_modified),
		"changes": len(diff),
		"draft_only": True,
		"published": bool(page.published),
	}
